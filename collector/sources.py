"""공고 수집기: LH, 청약홈(한국부동산원), 마이홈포털(국토교통부).

각 함수는 공통 형식의 공고 dict 목록을 돌려줍니다.
API 응답 구조가 문서와 다를 수 있어서, 항목 목록은 응답 전체에서 찾아내는 방식으로 파싱합니다.
"""
from __future__ import annotations

import datetime as dt
import re
import urllib.parse

from net import PartialFailure, get, safe_error, scrub

REGIONS = ("서울", "경기")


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


def _get_json(url: str, params: dict, retries: int = 3) -> object:
    def check(resp):
        try:
            resp.json()
        except ValueError as exc:
            snippet = re.sub(r"<[^>]+>|\s+", " ", scrub(resp.text[:300])).strip()
            raise ValueError(f"예상과 다른 응답: {snippet}") from exc

    return get(url, params, retries=retries, check=check).json()


def _kind(text: str) -> str:
    if any(w in text for w in ("임대", "전세", "행복주택", "든든")):
        return "임대"
    if "분양" in text or "민영" in text or "국민" in text or "무순위" in text or "잔여" in text:
        return "분양"
    return "기타"


# ---------- LH 분양임대공고문 조회 (data.go.kr/data/15058530) ----------

LH_URL = "https://apis.data.go.kr/B552555/lhLeaseNoticeInfo1/lhLeaseNoticeInfo1"
# 임대 공고만 모은다 (05 분양주택은 제외). 39 신혼희망타운에는 행복주택(임대)과 분양이 섞여 있어 kind로 다시 거른다.
LH_TYPES = {"06": "임대주택", "13": "주거복지", "39": "신혼희망타운"}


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
                    # LH 공급정보 API 호출에 필요한 코드 (단지·주택형별 공급 정보용)
                    "lhCodes": {k: it.get(k) for k in ("PAN_ID", "SPL_INF_TP_CD", "CCR_CNNT_SYS_DS_CD", "UPP_AIS_TP_CD", "AIS_TP_CD")},
                })
            if len(items) < 100:
                break
            page += 1
    return out


# ---------- 청약홈 분양정보 조회 (data.go.kr/data/15098547) ----------
# 분양 공고(APT·무순위·오피스텔 분양)는 모으지 않고, 민간임대·공공지원민간임대만 가져온다.

APPLYHOME_URL = "https://api.odcloud.kr/api/ApplyhomeInfoDetailSvc/v1/getUrbtyOfctlLttotPblancDetail"
RENTAL_SECD = {"0203": "민간임대", "0303": "공공지원민간임대"}


def fetch_applyhome(key: str, today: dt.date, raw_log: list | None = None) -> list[dict]:
    out: list[dict] = []
    since = (today - dt.timedelta(days=60)).isoformat()
    page = 1
    while page <= 10:
        params = {
            "serviceKey": _norm_key(key),
            "page": page,
            "perPage": 500,
            "cond[RCRIT_PBLANC_DE::GTE]": since,
        }
        data = _get_json(APPLYHOME_URL, params)
        items = _find_items(data, "HOUSE_NM")
        if raw_log is not None and page == 1:
            raw_log.append(("청약홈 민간임대", data if not items else items[:1]))
        for it in items:
            type_text = RENTAL_SECD.get(str(it.get("SEARCH_HOUSE_SECD") or ""))
            addr = it.get("HSSPLY_ADRES") or ""
            region = _region(it.get("SUBSCRPT_AREA_CODE_NM"), addr[:6])
            if not type_text or region not in REGIONS:
                continue
            start, end = it.get("SUBSCRPT_RCEPT_BGNDE"), it.get("SUBSCRPT_RCEPT_ENDDE")
            out.append({
                "id": f"AH-{it.get('HOUSE_MANAGE_NO')}-{it.get('PBLANC_NO')}",
                "source": "청약홈",
                "agency": it.get("BSNS_MBY_NM") or "",
                "title": (it.get("HOUSE_NM") or "").strip(),
                "kind": "임대",
                "type": type_text,
                "region": region,
                "address": addr,
                "noticeDate": _date(it.get("RCRIT_PBLANC_DE")),
                "applyStart": _date(start),
                "applyEnd": _date(end) or _date(start),
                "winnerDate": _date(it.get("PRZWNER_PRESNATN_DE")),
                "status": "",
                "url": it.get("PBLANC_URL") or "https://www.applyhome.co.kr",
                "homepage": it.get("HMPG_ADRES") or "",
            })
        if len(items) < 500:
            break
        page += 1
    return out


# ---------- 마이홈포털 공공주택 모집공고 (국토교통부) ----------
# 한 공고가 단지마다 한 줄씩 온다 (houseSn). 공고 하나로 묶고, 단지별 대표 보증금·월세는 rents에 모은다.

MYHOME_URL = "https://apis.data.go.kr/1613000/HWSPR02/rsdtRcritNtcList"
MYHOME_BRTC = {"11": "서울", "41": "경기"}


def _myhome_rent(it: dict) -> dict | None:
    deposit, rent = _int(it.get("rentGtn")), _int(it.get("mtRntchrg"))
    if not deposit and not rent:
        return None
    return {"complex": it.get("hsmpNm") or it.get("signguNm") or "", "deposit": deposit, "rent": rent,
            "units": _int(it.get("sumSuplyCo"))}


def fetch_myhome(key: str, today: dt.date, raw_log: list | None = None) -> list[dict]:
    by_id: dict[str, dict] = {}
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
            errors.append(f"{region} {safe_error(exc)}")
            continue
        items = _find_items(data, "pblancNm")
        if raw_log is not None:
            raw_log.append(("마이홈 " + region, data if not items else items[:1]))
        for it in items:
            nid = f"MH-{it.get('pblancId') or it.get('pblancNm')}"
            rent = _myhome_rent(it)
            if nid in by_id:  # 같은 공고의 다른 단지
                if rent:
                    by_id[nid]["rents"].append(rent)
                continue
            type_text = " ".join(x for x in (it.get("suplyTyNm"), it.get("houseTyNm")) if x)
            by_id[nid] = {
                "id": nid,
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
                "rents": [rent] if rent else [],
            }
    if errors and len(errors) == len(MYHOME_BRTC):
        raise RuntimeError(", ".join(errors))
    if errors:
        raise PartialFailure(", ".join(errors), list(by_id.values()))
    return list(by_id.values())


# ---------- LH 분양임대공고별 공급정보 (data.go.kr/data/15056765) ----------
# 공공임대: 단지 · 주택형(괄호 안에 대상 계층) · 전용면적 · 이번 공급 세대수 · 보증금/월세(대부분 '공고문 참조')
# 매입임대: 시·군·구별 공급호수 · 모집인원

LH_SUPPLY_URL = "https://apis.data.go.kr/B552555/lhLeaseNoticeSplInfo1/getLeaseNoticeSplInfo1"
GROUP_WORDS = [("대학생", "대학생"), ("청년", "청년"), ("신혼", "신혼부부"), ("한부모", "한부모"), ("고령", "고령자"),
               ("주거약자", "주거약자"), ("수급", "수급자"), ("다자녀", "다자녀"), ("신생아", "신생아")]


def _int(v) -> int | None:
    digits = re.sub(r"[^\d]", "", str(v or ""))
    return int(digits) if digits else None


def _groups(unit_type: str) -> list[str]:
    """'36B(청년, 신혼부부·한부모가족)' → ['청년', '신혼부부', '한부모']. 괄호가 없으면 ['일반']."""
    inside = " ".join(re.findall(r"\(([^)]*)\)", unit_type))
    found = [label for word, label in GROUP_WORDS if word in inside]
    return found or ["일반"]


LH_DETAIL_URL = "https://apis.data.go.kr/B552555/lhLeaseNoticeDtlInfo1/getLeaseNoticeDtlInfo1"


def fetch_lh_schedule(key: str, codes: dict) -> dict:
    """LH 상세정보 API의 단지별 일정에서 접수 시작·마감, 당첨자 발표일을 가져온다 (여러 단지면 가장 이른 날)."""
    params = {"serviceKey": _norm_key(key), **{k: v for k, v in codes.items() if v}}
    data = _get_json(LH_DETAIL_URL, params, retries=1)
    rows = [r for part in data if isinstance(part, dict) for r in part.get("dsSplScdl", [])] if isinstance(data, list) else []
    def earliest(field):
        dates = sorted(d for d in (_date(r.get(field)) for r in rows) if d)
        return dates[0] if dates else None
    return {"applyStart": earliest("SBSC_ACP_ST_DT"), "applyEnd": earliest("SBSC_ACP_CLSG_DT"),
            "winnerDate": earliest("PZWR_ANC_DT")}


def fetch_lh_supply(key: str, codes: dict) -> dict | None:
    params = {"serviceKey": _norm_key(key), **{k: v for k, v in codes.items() if v}}
    data = _get_json(LH_SUPPLY_URL, params, retries=1)
    rows = [r for part in data if isinstance(part, dict) for r in part.get("dsList01", [])] if isinstance(data, list) else []
    if not rows:
        return None
    if "SBD_LGO_NM" in rows[0]:  # 공공임대: 단지별 주택형
        complexes: dict[str, list] = {}
        for r in rows:
            area = float(r["DDO_AR"]) if re.fullmatch(r"[\d.]+", str(r.get("DDO_AR") or "")) else None
            complexes.setdefault(r.get("SBD_LGO_NM") or "", []).append({
                "type": re.sub(r"\(.*", "", r.get("HTY_NNA") or "").strip(),
                "groups": _groups(r.get("HTY_NNA") or ""),
                "area": area,
                "count": _int(r.get("NOW_HSH_CNT")),
                "deposit": _int(r.get("LS_GMY")),
                "rent": _int(r.get("RFE")),
            })
        return {"kind": "units", "complexes": [{"name": k, "units": v} for k, v in complexes.items()]}
    if "QUP_CNT" in rows[0]:  # 매입임대: 지역별
        return {"kind": "areas", "rows": [{"area": r.get("DNG_HS_ADR") or r.get("SGG_NM") or "",
                                           "homes": _int(r.get("LTR_SPL_RMNO")), "applicants": _int(r.get("QUP_CNT"))}
                                          for r in rows]}
    return None


SOURCES = {
    "LH": fetch_lh,
    "청약홈": fetch_applyhome,
    "마이홈": fetch_myhome,
}
