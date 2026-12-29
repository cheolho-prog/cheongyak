"""청약 공고 수집 → docs/data/notices.json 저장 → 새 공고·마감 임박 푸시.

사용법:
  python collector/collect.py            수집, 저장, 푸시 (GitHub Actions에서 실행)
  python collector/collect.py --probe    각 API의 실제 응답 첫 항목을 출력 (키 확인·필드 점검용)
  python collector/collect.py --no-push  수집과 저장만

환경 변수:
  DATA_GO_KR_KEY       공공데이터포털 일반 인증키 (필수)
  VAPID_PRIVATE_KEY    푸시 서명 키 (tools/gen_vapid.py로 생성)
  VAPID_SUBJECT        푸시 발신자 식별 (예: https://아이디.github.io)
  PUSH_SUBSCRIPTIONS   앱 '알림' 탭에서 복사한 구독 정보 (JSON 배열)
  PROFILE_JSON         앱 '알림' 탭에서 복사한 내 조건 (선택, 있으면 소득 초과 공고는 알리지 않음)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rules import judge, load_rules  # noqa: E402
from net import PartialFailure, safe_error, scrub  # noqa: E402
from pdf_rent import PARSER_VERSION, permanent_rental_supply  # noqa: E402
from sh import fetch_sh  # noqa: E402
from sources import SOURCES as API_SOURCES, fetch_lh_schedule, fetch_lh_supply  # noqa: E402

SOURCES = {**API_SOURCES, "SH": fetch_sh}

ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = ROOT / "docs" / "data" / "notices.json"
KST = dt.timezone(dt.timedelta(hours=9))


def app_url() -> str:
    return os.environ.get("APP_URL", "").rstrip("/") + "/" if os.environ.get("APP_URL") else "./"


def keep(notice: dict, today: dt.date) -> bool:
    """접수가 끝나지 않았거나, 마감일을 모르면 공고 후 45일 이내인 것만 남긴다."""
    end = notice.get("applyEnd")
    if end:
        return dt.date.fromisoformat(end) >= today
    nd = notice.get("noticeDate")
    return bool(nd) and dt.date.fromisoformat(nd) >= today - dt.timedelta(days=45)


OTHER_REGIONS = ("부산", "대구", "광주", "대전", "울산", "세종", "강원", "충북", "충남", "충청", "전북", "전남", "전라",
                 "경북", "경남", "경상", "제주", "인천")
NON_HOUSING = ("어린이집", "운영예정자", "상가", "점포", "사무실")


def relevant_notice(n: dict) -> bool:
    """서울·경기 임대주택 공고만. '전국'으로 표시돼도 제목에 다른 지역이 있으면 뺀다."""
    if n.get("kind") != "임대":
        return False
    if any(w in n["title"] for w in NON_HOUSING):
        return False
    if n["region"] == "전국":
        return not any(r in n["title"] for r in OTHER_REGIONS)
    return True


def base_title(title: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"\[?정정\s*공고\]?", "", title))


def lh_codes_from_url(url: str) -> dict | None:
    """마이홈에만 있는 LH 공고는 공고 주소에서 LH API 코드를 꺼낸다 (공급정보구분코드는 영구임대 기본값 062)."""
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    if "apply.lh.or.kr" not in url or "panId" not in q:
        return None
    return {"PAN_ID": q["panId"][0], "CCR_CNNT_SYS_DS_CD": q.get("ccrCnntSysDsCd", ["03"])[0],
            "UPP_AIS_TP_CD": q.get("uppAisTpCd", [""])[0], "AIS_TP_CD": q.get("aisTpCd", [""])[0],
            "SPL_INF_TP_CD": "062"}


def collect(key: str, today: dt.date, previous: dict | None = None) -> tuple[list[dict], dict]:
    notices: dict[str, dict] = {}
    report: dict[str, str] = {}
    prev = {p["id"]: p for p in (previous or {}).get("notices", [])}
    kept: set[str] = set()  # 이번에 못 읽어 지난번 내용을 그대로 쓰는 공고
    for name, fetch in SOURCES.items():
        try:
            items = fetch(key, today)
            report[name] = f"ok {len(items)}건"
        except Exception as exc:  # 한 출처가 실패해도 나머지는 계속
            report[name] = f"실패: {safe_error(exc)}"
            print(f"[{name}] {report[name]}")
            # 못 읽은 출처는 지난번에 모은 공고를 유지한다 (사라졌다가 '새 공고'로 다시 알리는 것도 막는다)
            items = exc.items if isinstance(exc, PartialFailure) else []
            got = {n["id"] for n in items}
            old = [dict(p) for p in prev.values() if p["source"] == name and p["id"] not in got]
            kept |= {p["id"] for p in old}
            items = items + old
            if name == "마이홈":  # 마이홈에서 가져오던 LH 공고의 일정·주소·임대료도 지난번 값으로 채운다
                for n in notices.values():
                    for field in ("applyStart", "winnerDate", "rents"):
                        if not n.get(field) and prev.get(n["id"], {}).get(field):
                            n[field] = prev[n["id"]][field]
                    if len(prev.get(n["id"], {}).get("address", "")) > len(n.get("address", "")):
                        n["address"] = prev[n["id"]]["address"]
        for n in items:
            if n["source"] == "SH":  # 상세 페이지만 실패했으면 지난번 일정으로 채운다
                for field in ("applyStart", "applyEnd", "winnerDate", "units"):
                    n[field] = n.get(field) or prev.get(n["id"], {}).get(field)
            # 마이홈에는 LH 공고도 들어 있다. 같은 LH 공고면 합치고, 마이홈의 접수 일정으로 채운다.
            pan = re.search(r"panId=(\w+)", n.get("url", ""))
            lh = notices.get(f"LH-{pan.group(1)}") if pan and n["source"] == "마이홈" else None
            if lh:
                for field in ("applyStart", "applyEnd", "winnerDate"):
                    lh[field] = n.get(field) or lh.get(field)
                if len(n.get("address", "")) > len(lh.get("address", "")):
                    lh["address"] = n["address"]
                if n.get("rents"):
                    lh["rents"] = n["rents"]
                continue
            if not keep(n, today):
                continue
            notices.setdefault(n["id"], n)
    notices = {k: n for k, n in notices.items() if keep(n, today) and relevant_notice(n)}
    # 같은 공고의 원본·정정본이 여러 개면 가장 최근 정정본 하나만 남긴다
    best: dict[tuple, dict] = {}
    for n in notices.values():
        k = (n["source"], base_title(n["title"]))
        rank = ("정정" in n["title"], n.get("noticeDate") or "", n["id"])
        if k not in best or rank > best[k][0]:
            best[k] = (rank, n)
    notices = {n["id"]: n for _, n in best.values()}
    # LH 공고는 단지·주택형별 공급 정보를 붙인다 (실패해도 공고는 그대로 둔다)
    prev_supply = {p["id"]: p.get("supply") for p in (previous or {}).get("notices", [])}
    for n in notices.values():
        if n["id"] in kept:
            continue
        codes = n.pop("lhCodes", None) or lh_codes_from_url(n.get("url", ""))
        if not codes:
            continue
        try:
            if "영구임대" in n.get("type", ""):
                # 마이홈·LH API 금액은 수급자 기준이라 쓰지 않고, 공고문 PDF에서 수급자 외 금액을 읽는다
                rents = n.pop("rents", None) or []
                old = prev_supply.get(n["id"])
                supply = old if old and old.get("parser") == PARSER_VERSION else permanent_rental_supply(
                    key, codes, rents[0]["complex"] if len(rents) == 1 else "")
            else:
                supply = fetch_lh_supply(key, codes)
            if supply:
                n["supply"] = supply
        except Exception as exc:
            print(f"[LH 공급정보] {n['title'][:30]} 실패: {safe_error(exc)}")
            if prev_supply.get(n["id"]):
                n["supply"] = prev_supply[n["id"]]
        # 접수 시작일이나 당첨자 발표일이 비어 있으면 LH 상세정보 일정으로 채운다
        if not n.get("winnerDate") or not n.get("applyStart"):
            try:
                for field, value in fetch_lh_schedule(key, codes).items():
                    if value and not n.get(field):
                        n[field] = value
            except Exception as exc:
                print(f"[LH 일정] {n['title'][:30]} 실패: {safe_error(exc)}")
    for n in notices.values():
        # LH 영구임대의 마이홈 금액은 수급자 기준이라 쓰지 않는다
        if not n.get("rents") or (n["source"] == "LH" and "영구임대" in n.get("type", "")):
            n.pop("rents", None)
    ordered = sorted(notices.values(), key=lambda n: n.get("applyEnd") or "9999")  # 일정을 모르는 공고는 맨 뒤
    return ordered, report


def load_previous() -> dict:
    if DATA_PATH.exists():
        try:
            return json.loads(DATA_PATH.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {}


def notify(notices: list[dict], previous: dict, now: dt.datetime) -> None:
    from push import send_all

    rules = load_rules()
    profile = None
    if os.environ.get("PROFILE_JSON", "").strip():
        try:
            profile = json.loads(os.environ["PROFILE_JSON"])
        except ValueError:
            print("PROFILE_JSON 형식 오류 - 프로필 없이 진행")
    # 공고는 이미 서울·경기, 임대·분양만 모았으므로 자격 판정 결과만으로 알릴 공고를 고른다
    allowed = {"ok"} if (profile or {}).get("onlyEligible") else {"ok", "check"}
    status = {n["id"]: judge(n, profile, rules) for n in notices}

    def relevant(n):
        return status[n["id"]] in allowed

    label = {"ok": "신청가능", "check": "확인필요"}
    url = app_url()

    # 1) 새 공고
    if previous.get("notices") is not None:  # 첫 실행에는 전부 '새 공고'라 알리지 않는다
        old_ids = {n["id"] for n in previous["notices"]}
        new = [n for n in notices if n["id"] not in old_ids and relevant(n)]
        if new:
            lines = [f"[{label[status[n['id']]]}] {n['region']} {n['title']}" for n in new[:4]]
            if len(new) > 4:
                lines.append(f"외 {len(new) - 4}건")
            send_all(f"새 청약 공고 {len(new)}건", "\n".join(lines), url, "new-" + now.strftime("%Y%m%d%H"))
            print(f"새 공고 알림: {len(new)}건")

    # 2) 일정 알림 (오전 실행에서만): 오늘 접수 시작, 내일 마감
    if now.hour < 12:
        today = now.date()
        tomorrow = today + dt.timedelta(days=1)
        starts = [n for n in notices if n.get("applyStart") == today.isoformat() and relevant(n)]
        ends = [n for n in notices if n.get("applyEnd") == tomorrow.isoformat() and relevant(n)]
        if starts or ends:
            lines = [f"오늘 접수 시작: {n['title']}" for n in starts[:3]]
            lines += [f"내일 접수 마감: {n['title']}" for n in ends[:3]]
            send_all("청약 일정 알림", "\n".join(lines), url, "due-" + today.isoformat())
            print(f"일정 알림: 시작 {len(starts)}건, 마감 {len(ends)}건")


def probe(key: str, today: dt.date) -> None:
    for name, fetch in SOURCES.items():
        log: list = []
        items: list[dict] = []
        print(f"\n===== {name} =====")
        try:
            items = fetch(key, today, raw_log=log)
            print(f"서울·경기 공고 {len(items)}건")
        except Exception as exc:
            print(f"실패: {safe_error(exc)}")
        for label, sample in log:
            text = json.dumps(sample, ensure_ascii=False, indent=1)
            print(f"--- {label} 응답 첫 항목 ---\n{text[:1500]}")
        if items:
            print("--- 변환 결과 예시 ---")
            print(json.dumps(items[0], ensure_ascii=False, indent=1))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--no-push", action="store_true")
    args = parser.parse_args()

    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not key:
        print("DATA_GO_KR_KEY 환경 변수가 없습니다. 공공데이터포털 인증키를 넣어 주세요.")
        return 1
    now = dt.datetime.now(KST)
    if args.probe:
        probe(key, now.date())
        return 0

    previous = load_previous()
    notices, report = collect(key, now.date(), previous)
    if not notices and previous.get("notices"):
        print("수집 결과가 0건이라 기존 데이터를 유지합니다.", report)
        return 1
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(scrub(json.dumps({
        "updatedAt": now.isoformat(timespec="minutes"),
        "sources": report,
        "notices": notices,
    }, ensure_ascii=False, indent=1)), encoding="utf-8")  # 공개되는 파일이라 마지막에 한 번 더 키를 지운다
    print(f"저장: {len(notices)}건 {report}")
    if not args.no_push:
        if os.environ.get("TEST_PUSH", "").lower() == "true":
            from push import send_all
            sent = send_all("청약 알리미 테스트", f"서버 알림이 잘 도착했습니다. 현재 공고 {len(notices)}건",
                            app_url(), "test")
            print(f"테스트 알림 발송: {sent}개 기기")
        notify(notices, previous, now)
    return 0


if __name__ == "__main__":
    sys.exit(main())
