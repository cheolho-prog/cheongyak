"""공고 수집기: LH, 청약홈(한국부동산원), 마이홈포털(국토교통부).

각 함수는 공통 형식의 공고 dict 목록을 돌려줍니다.
API 응답 구조가 문서와 다를 수 있어서, 항목 목록은 응답 전체에서 찾아내는 방식으로 파싱합니다.
"""
from __future__ import annotations

import datetime as dt
import re
import urllib.parse

import requests

TIMEOUT = 30
REGIONS = ("서울", "경기")
HEADERS = {"User-Agent": "cheongyak-alert/1.0"}


# ---------- 공통 도우미 ----------

def _norm_key(key: str) -> str:
    """공공데이터포털 '일반 인증키'는 Encoding/Decoding 두 가지가 있다. 어느 쪽을 넣어도 동작하게 Decoding 형태로 맞춘다."""
    key = key.strip()
    return urllib.parse.unquote(key) if "%" in key else key


def _find_items(obj, required_key: str) -> list[dict]:
    """응답 JSON 어디에 있든 required_key를 가진 dict들의 목록을 찾는다."""
    found: list[dict] = []

    def walk(o):
        if isinstance(o, list):
            if o and all(isinstance(x, dict) for x in o) and any(required_key in x for x in o):
                found.extend(x for x in o if required_key in x)
                return
            for x in o:
                walk(x)
        elif isinstance(o, dict):
            if required_key in o and not any(isinstance(v, (list, dict)) for v in o.values()):
                found.append(o)
                return
            for v in o.values():
                walk(v)

    walk(obj)
    return found


def _date(value) -> str | None:
    """'2026.11.28', '20261128', '2026-11-28' 등을 'YYYY-MM-DD'로 바꾼다."""
    if not value:
        return None
    digits = re.sub(r"\D", "", str(value))
    if len(digits) < 8:
        return None
    y, m, d = digits[:4], digits[4:6], digits[6:8]
    try:
        dt.date(int(y), int(m), int(d))
    except ValueError:
        return None
    return f"{y}-{m}-{d}"


def _region(*texts) -> str | None:
    joined = " ".join(t for t in texts if t)
    for r in REGIONS:
        if r in joined:
            return r
    if "전국" in joined:
        return "전국"
    return None


def _get_json(url: str, params: dict) -> object:
    resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()
    try:
        return resp.json()
    except ValueError as exc:
        snippet = resp.text[:300].replace("\n", " ")
        raise RuntimeError(f"JSON이 아닌 응답: {snippet}") from exc


def _kind(text: str) -> str:
    if any(w in text for w in ("임대", "전세", "행복주택", "든든")):
        return "임대"
    if "분양" in text or "민영" in text or "국민" in text or "무순위" in text or "잔여" in text:
        return "분양"
    return "기타"


# ---------- LH 분양임대공고문 조회 (data.go.kr/data/15058530) ----------

LH_URL = "https://apis.data.go.kr/B552555/lhLeaseNoticeInfo1/lhLeaseNoticeInfo1"
LH_TYPES = {"05": "분양주택", "06": "임대주택", "13": "주거복지", "39": "신혼희망타운"}


def fetch_lh(key: str, today: dt.date, raw_log: list | None = None) -> list[dict]:
    out: list[dict] = []
    for code, type_name in LH_TYPES.items():
        page = 1
        while page <= 10:
            params = {
                "serviceKey": _norm_key(key),
                "PG_SZ": 100,
                "PAGE": page,
                "UPP_AIS_TP_CD": code,
                "PAN_NT_ST_DT": (today - dt.timedelta(days=60)).strftime("%Y.%m.%d"),
                "CLSG_DT": (today + dt.timedelta(days=365)).strftime("%Y.%m.%d"),
            }
            data = _get_json(LH_URL, params)
            items = _find_items(data, "PAN_NM")
            if raw_log is not None and page == 1:
                raw_log.append(("LH " + type_name, data if not items else items[:1]))
            for it in items:
                region = _region(it.get("CNP_CD_NM"), it.get("PAN_NM"))
                if region is None:
                    continue
                url = it.get("DTL_URL") or ""
                pan_id = it.get("PAN_ID") or (re.search(r"panId=([^&]+)", url, re.I) or [None, None])[1]
                detail_type = it.get("AIS_TP_CD_NM") or ""
                upper = it.get("UPP_AIS_TP_NM") or type_name
                out.append({
                    "id": f"LH-{pan_id or it.get('PAN_NM')}",
                    "source": "LH",
                    "agency": "LH",
                    "title": it.get("PAN_NM", "").strip(),
                    "kind": _kind(upper + detail_type) if upper != "주거복지" else "임대",
                    "type": upper if detail_type in ("", upper) else f"{upper} {detail_type}",
                    "region": region,
                    "address": it.get("CNP_CD_NM") or "",
                    "noticeDate": _date(it.get("PAN_NT_ST_DT") or it.get("PAN_DT")),
                    "applyStart": None,
                    "applyEnd": _date(it.get("CLSG_DT")),
                    "winnerDate": None,
                    "status": it.get("PAN_SS") or "",
                    "url": url or "https://apply.lh.or.kr",
                })
            if len(items) < 100:
                break
            page += 1
    return out


# ---------- 청약홈 분양정보 조회 (data.go.kr/data/15098547) ----------

APPLYHOME_BASE = "https://api.odcloud.kr/api/ApplyhomeInfoDetailSvc/v1/"
APPLYHOME_OPS = {
    "getAPTLttotPblancDetail": "APT",
    "getUrbtyOfctlLttotPblancDetail": "오피스텔/도시형/민간임대",
    "getRemndrLttotPblancDetail": "무순위/잔여세대",
}
URBTY_SECD = {"0201": "도시형생활주택", "0202": "오피스텔", "0203": "민간임대", "0303": "공공지원민간임대"}
REMNDR_SECD = {"04": "무순위/잔여세대", "06": "불법행위 재공급"}


def fetch_applyhome(key: str, today: dt.date, raw_log: list | None = None) -> list[dict]:
    out: list[dict] = []
    since = (today - dt.timedelta(days=60)).isoformat()
    for op, label in APPLYHOME_OPS.items():
        page = 1
        while page <= 10:
            params = {
                "serviceKey": _norm_key(key),
                "page": page,
                "perPage": 500,
                "cond[RCRIT_PBLANC_DE::GTE]": since,
            }
            data = _get_json(APPLYHOME_BASE + op, params)
            items = _find_items(data, "HOUSE_NM")
            if raw_log is not None and page == 1:
                raw_log.append(("청약홈 " + label, data if not items else items[:1]))
            for it in items:
                addr = it.get("HSSPLY_ADRES") or ""
                region = _region(it.get("SUBSCRPT_AREA_CODE_NM"), addr[:6])
                if region not in REGIONS:
                    continue
                if op == "getAPTLttotPblancDetail":
                    type_text = " ".join(x for x in (
                        it.get("HOUSE_SECD_NM"), it.get("HOUSE_DTL_SECD_NM"), it.get("RENT_SECD_NM")) if x)
                    start = it.get("SPSPLY_RCEPT_BGNDE") or it.get("RCEPT_BGNDE")
                    end = it.get("RCEPT_ENDDE")
                    kind = "임대" if "임대" in (it.get("RENT_SECD_NM") or "") else "분양"
                elif op == "getUrbtyOfctlLttotPblancDetail":
                    secd = str(it.get("SEARCH_HOUSE_SECD") or "")
                    type_text = URBTY_SECD.get(secd) or it.get("HOUSE_SECD_NM") or label
                    start, end = it.get("SUBSCRPT_RCEPT_BGNDE"), it.get("SUBSCRPT_RCEPT_ENDDE")
                    kind = "임대" if "임대" in type_text else "분양"
                else:
                    secd = str(it.get("HOUSE_SECD") or "")
                    type_text = REMNDR_SECD.get(secd) or it.get("HOUSE_SECD_NM") or label
                    start = it.get("SPSPLY_RCEPT_BGNDE") or it.get("GNRL_RCEPT_BGNDE") or it.get("SUBSCRPT_RCEPT_BGNDE")
                    end = it.get("GNRL_RCEPT_ENDDE") or it.get("SUBSCRPT_RCEPT_ENDDE")
                    kind = "분양"
                manage_no = it.get("HOUSE_MANAGE_NO")
                pblanc_no = it.get("PBLANC_NO")
                url = it.get("PBLANC_URL") or (
                    "https://www.applyhome.co.kr/ai/aia/selectAPTLttotPblancDetail.do"
                    f"?houseManageNo={manage_no}&pblancNo={pblanc_no}" if manage_no and op == "getAPTLttotPblancDetail"
                    else "https://www.applyhome.co.kr")
                out.append({
                    "id": f"AH-{manage_no}-{pblanc_no}",
                    "source": "청약홈",
                    "agency": it.get("BSNS_MBY_NM") or "",
                    "title": (it.get("HOUSE_NM") or "").strip(),
                    "kind": kind,
                    "type": type_text,
                    "region": region,
                    "address": addr,
                    "noticeDate": _date(it.get("RCRIT_PBLANC_DE")),
                    "applyStart": _date(start),
                    "applyEnd": _date(end) or _date(start),
                    "winnerDate": _date(it.get("PRZWNER_PRESNATN_DE")),
                    "status": "",
                    "url": url,
                    "homepage": it.get("HMPG_ADRES") or "",
                })
            if len(items) < 500:
                break
            page += 1
    return out


# ---------- 마이홈포털 공공주택 모집공고 (국토교통부) ----------
# 주의: 이 API의 엔드포인트·필드명은 공식 명세로 확인하지 못했습니다.
# `python collector/collect.py --probe`로 실제 응답을 보고 필요하면 아래 값을 고치세요.

MYHOME_URL = "https://apis.data.go.kr/1613000/HWSPR02/rsdtRcritNtcList"
MYHOME_BRTC = {"11": "서울", "41": "경기"}


def fetch_myhome(key: str, today: dt.date, raw_log: list | None = None) -> list[dict]:
    out: list[dict] = []
    begin = (today - dt.timedelta(days=60)).strftime("%Y%m")
    end = (today + dt.timedelta(days=31)).strftime("%Y%m")
    errors: list[str] = []
    for code, region in MYHOME_BRTC.items():
        params = {
            "serviceKey": _norm_key(key),
            "pageNo": 1,
            "numOfRows": 500,
            "brtcCode": code,
            "yearMtBegin": begin,
            "yearMtEnd": end,
            "_type": "json",
        }
        try:
            data = _get_json(MYHOME_URL, params)
        except Exception as exc:
            errors.append(f"{region}: {exc}")
            continue
        items = _find_items(data, "pblancNm")
        if raw_log is not None:
            raw_log.append(("마이홈 " + region, data if not items else items[:1]))
        for it in items:
            type_text = " ".join(x for x in (it.get("suplyTyNm"), it.get("houseTyNm")) if x)
            out.append({
                "id": f"MH-{it.get('pblancId') or it.get('pblancNm')}",
                "source": "마이홈",
                "agency": it.get("suplyInsttNm") or "",
                "title": (it.get("pblancNm") or "").strip(),
                "kind": _kind(type_text + (it.get("pblancNm") or "")),
                "type": type_text,
                "region": region,
                "address": it.get("fullAdres") or " ".join(x for x in (it.get("brtcNm"), it.get("signguNm")) if x),
                "noticeDate": _date(it.get("rcritPblancDe")),
                "applyStart": _date(it.get("beginDe")),
                "applyEnd": _date(it.get("endDe")),
                "winnerDate": _date(it.get("przwnerPresnatnDe")),
                "status": it.get("sttusNm") or "",
                "url": it.get("url") or it.get("pcUrl") or "https://www.myhome.go.kr",
            })
    if errors and len(errors) == len(MYHOME_BRTC):
        raise RuntimeError("; ".join(errors))
    for e in errors:
        print(f"[마이홈] 일부 실패 - {e}")
    return out


SOURCES = {
    "LH": fetch_lh,
    "청약홈": fetch_applyhome,
    "마이홈": fetch_myhome,
}
