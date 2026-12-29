"""SH(서울주택도시개발공사) 인터넷청약 '주택임대' 게시판 수집.

SH 공고는 마이홈 API에 나오지 않고 공식 API도 없어서 게시판을 읽는다.
게시판에는 당첨자 발표·경쟁률·계약 안내 글이 섞여 있으므로 제목으로 모집 공고만 고르고,
본문의 '■ 접수일', '■ 당첨자 발표' 항목에서 일정을 읽는다. 일정을 못 읽어도 공고는 버리지 않는다.
"""
from __future__ import annotations

import datetime as dt
import html
import re
import time

import requests

from net import safe_error

BOARD = "https://www.i-sh.co.kr/app/lay2/program/S48T1581C563/www/brd/m_247/"
HEADERS = {"User-Agent": "cheongyak-alert/1.0"}
TIMEOUT = 25
DELAY = 0.4  # 서버에 부담을 주지 않도록 요청 사이 간격(초)
MAX_PAGES = 15
LOOKBACK_DAYS = 60

# 모집 공고가 아닌 글: 결과·계약 안내, 채용
EXCLUDE = re.compile(r"발표|경쟁률|결과|당첨|계약|안내|게시|변경|연기|돌보미|사무지원|채용|근로자")
APPLY_HEAD = re.compile(r"접수\s*(일|기간|일정)|(청약|신청)\s*(신청|접수|일정|기간)|청약\s*일정")
APPLY_NOT = re.compile(r"서류|발표|자격|문의|결과|방법")
WINNER_HEAD = re.compile(r"(당첨자|예비\s*입주자)\s*(및\s*예비(입주)?자\s*)?발표")
BULLET = re.compile(r"^[○◦Ο\-·•]\s*([^:：]{2,25})[:：]")
DATE = re.compile(r"(?:(20\d\d)\s*[.년]\s*)?(\d{1,2})\s*[.월]\s*(\d{1,2})\s*[.일]?\s*(\([월화수목금토일]\))?")


def is_recruiting(title: str) -> bool:
    return "모집" in title and not EXCLUDE.search(title)


def _lines(fragment: str) -> list[str]:
    text = re.sub(r"<(script|style)\b.*?</\1>|<!--.*?-->", " ", fragment, flags=re.S | re.I)
    text = re.sub(r"<br\s*/?>|</(p|div|li|tr|h\d)>", "\n", text, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text)).replace("\xa0", " ")
    text = re.sub(r"\(\s*([월화수목금토일])\s*\)", r"(\1)", text)  # '( 월 )' → '(월)'
    return [s for s in (re.sub(r"\s+", " ", ln).strip() for ln in text.split("\n")) if s]


def _dates(line: str, year: int) -> list[dt.date]:
    """한 줄의 날짜들. 연도가 생략되면('~ 1. 6.(수)') 앞 날짜의 연도를 이어받는다."""
    out = []
    for y, m, d, weekday in DATE.findall(line):
        if not y and not weekday:  # 연도도 요일도 없으면 날짜로 보지 않는다 (예: '1.5배')
            continue
        year = int(y) if y else year
        try:
            day = dt.date(year, int(m), int(d))
            # 기간의 끝이 시작보다 앞서면 연도 오타이거나 해를 넘긴 것 (예: 2026. 11. 30. ~ 2025. 12. 4.)
            if out and day < out[-1]:
                day = day.replace(year=out[-1].year)
                if day < out[-1]:
                    day = day.replace(year=day.year + 1)
        except ValueError:
            continue
        year = day.year
        out.append(day)
    return out


def _section(head: str) -> str:
    if WINNER_HEAD.search(head) and "서류" not in head:
        return "winner"
    if APPLY_HEAD.search(head) and not APPLY_NOT.search(head):
        return "apply"
    if re.search(r"(공급|모집)\s*(호수|세대|규모)", head):
        return "units"
    return ""


def parse_schedule(lines: list[str], notice_date: dt.date) -> dict:
    """본문 줄 목록 → {applyStart, applyEnd, winnerDate, units}. 못 읽은 항목은 None."""
    apply_dates: list[dt.date] = []
    winner = units = None
    section = ""
    for line in lines:
        if line.startswith("다음, 이전글"):
            break
        if line[0] in "■□":  # 큰 제목: '■ 접수일' 아래 줄들도 같은 항목
            section = _section(re.split(r"[:：]", line, maxsplit=1)[0])
            kind = section
        else:  # '○ 신청기간 : …'처럼 한 줄에 항목이 있는 경우는 그 줄만
            label = BULLET.match(line)
            kind = (_section(label[1]) if label else "") or section
        if kind == "units" and units is None:
            m = re.search(r"([\d,]+)\s*(?:세대|호|실)(?!수)", line)
            units = int(m[1].replace(",", "")) if m else None
        elif kind == "apply":
            if line.startswith("※") or re.search(r"결과|발표|게시|서류", line):
                continue
            apply_dates += [d for d in _dates(line, notice_date.year) if d >= notice_date]
        elif kind == "winner" and winner is None:
            winner = next((d for d in _dates(line, notice_date.year) if d >= notice_date), None)
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    return {"applyStart": iso(min(apply_dates, default=None)), "applyEnd": iso(max(apply_dates, default=None)),
            "winnerDate": iso(winner), "units": units}


def parse_list(page: str) -> list[dict]:
    rows = []
    for tr in re.findall(r"<tr>.*?</tr>", page, re.S):
        link = re.search(r"getDetailView\('(\d+)'\)[^>]*>(.*?)</a>", tr, re.S)
        date = re.search(r"20\d\d-\d\d-\d\d", tr)
        if link and date:
            title = " ".join(_lines(re.sub(r'<span class="icoNew">.*?</span>', "", link[2], flags=re.S)))
            rows.append({"seq": link[1], "title": title, "date": date[0]})
    return rows


def _get(session: requests.Session, path: str, **params) -> str:
    for wait in (DELAY, 5, 15):  # 끊기면 두 번 더 시도
        time.sleep(wait)
        try:
            resp = session.get(BOARD + path, params={**params, "multi_itm_seq": 2}, timeout=TIMEOUT)
            break
        except requests.RequestException:
            if wait == 15:
                raise
    resp.raise_for_status()
    resp.encoding = "utf-8"
    return resp.text


def fetch_sh(key: str, today: dt.date, raw_log: list | None = None) -> list[dict]:
    session = requests.Session()
    session.headers.update(HEADERS)
    since = (today - dt.timedelta(days=LOOKBACK_DAYS)).isoformat()
    rows: dict[str, dict] = {}
    for page in range(1, MAX_PAGES + 1):
        found = parse_list(_get(session, "list.do", page=page))
        if not found and page == 1:
            raise RuntimeError("SH 게시판에서 글을 찾지 못했습니다 (페이지 구조가 바뀌었을 수 있음)")
        rows.update({r["seq"]: r for r in found if r["date"] >= since})
        if not found or found[-1]["date"] < since:
            break
    out = []
    for r in rows.values():
        if not is_recruiting(r["title"]):
            continue
        info: dict = {}
        try:
            page = _get(session, "view.do", seq=r["seq"])
            body = page[max(page.find('class="detailTable'), 0):]
            info = parse_schedule(_lines(body), dt.date.fromisoformat(r["date"]))
        except (requests.RequestException, ValueError) as exc:
            print(f"[SH] {r['title'][:30]} 상세 실패: {safe_error(exc)}")
        if raw_log is not None and not out:
            raw_log.append(("SH", {**r, **info}))
        out.append({
            "id": f"SH-{r['seq']}",
            "source": "SH",
            "agency": "SH",
            "title": r["title"],
            "kind": "임대",
            "type": "SH 임대주택",
            "region": "서울",
            "address": "서울특별시",
            "noticeDate": r["date"],
            "applyStart": info.get("applyStart"),
            "applyEnd": info.get("applyEnd"),
            "winnerDate": info.get("winnerDate"),
            "units": info.get("units"),
            "status": "",
            "url": f"{BOARD}view.do?seq={r['seq']}&multi_itm_seq=2",
        })
    return out
