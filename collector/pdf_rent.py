"""영구임대 공고문 PDF에서 '수급자 외' 임대보증금·월임대료 표를 읽는다.

API(LH·마이홈)는 영구임대 금액을 수급자 기준으로만 준다. 수급자 외 금액은 공고문 PDF의 임대조건 표에만 있어서,
LH 상세정보 API로 공고문 PDF 주소를 얻고 표를 읽는다. 표 모양이 예상과 다르면 None을 돌려준다 (앱은 '공고문 참조').
"""
from __future__ import annotations

import io
import re
import urllib.parse

import requests

PARSER_VERSION = 2  # 표 읽는 방식을 바꾸면 올린다 (이전 결과 재사용 안 함)
LH_DETAIL_URL ="https://apis.data.go.kr/B552555/lhLeaseNoticeDtlInfo1/getLeaseNoticeDtlInfo1"
HEADERS = {"User-Agent": "cheongyak-alert/1.0"}


def _clean(cell) -> str:
    return re.sub(r"\s+", "", str(cell or ""))


def _int(cell) -> int | None:
    digits = re.sub(r"[^\d]", "", str(cell or ""))
    return int(digits) if digits else None


def notice_pdf_url(key: str, codes: dict) -> str | None:
    params = {"serviceKey": urllib.parse.unquote(key.strip()), **{k: v for k, v in codes.items() if v}}
    data = requests.get(LH_DETAIL_URL, params=params, headers=HEADERS, timeout=30).json()
    files = [f for part in data if isinstance(part, dict) for f in part.get("dsAhflInfo", [])] if isinstance(data, list) else []
    pdf = next((f for f in files if "PDF" in (f.get("SL_PAN_AHFL_DS_CD_NM") or "")), None)
    return pdf.get("AHFL_URL") if pdf else None


def parse_rent_tables(pdf_bytes: bytes) -> list[dict]:
    """[{complex, area, count, deposit, rent, depositRecipient, rentRecipient}] — deposit/rent는 수급자 외 기준."""
    import pdfplumber  # GitHub Actions에서만 쓰므로 필요할 때 불러온다

    units: list[dict] = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables():
                units += _parse_table(table)
    return units


def _is_data_row(row) -> bool:
    return sum(1 for c in row if re.fullmatch(r"[\d,]{4,}", _clean(c))) >= 2


def _column_labels(header_rows: list[list[str]]) -> list[str]:
    """여러 줄 머리글을 열마다 한 줄로 합친다. 병합 셀(빈 칸)은 왼쪽 값을 이어받되, 맨 아래 줄은 그대로 둔다."""
    width = max(len(r) for r in header_rows)
    filled = []
    for depth, row in enumerate(header_rows):
        row = [_clean(c) for c in row] + [""] * (width - len(row))
        if depth < len(header_rows) - 1:
            for i in range(1, width):
                row[i] = row[i] or row[i - 1]
        filled.append(row)
    return ["|".join(r[i] for r in filled if r[i]) for i in range(width)]


# 두 가지 표 모양을 다룬다
#  서울형: 임대보증금(원) > [수급자 | 수급자외], 월임대료(원) > [수급자 | 수급자외]
#  경기형: 가군(수급자 등) / 나군(일반 등) > 임대보증금 > [계 | 계약금 | 잔금], 월임대료
OTHER = ("수급자외", "일반", "나군", "나형")
PARTS = ("계약금", "잔금", "중도금")


def _parse_table(table: list[list]) -> list[dict]:
    first_data = next((i for i, r in enumerate(table) if _is_data_row(r)), None)
    if not first_data:
        return []
    labels = _column_labels(table[:first_data])
    if not any("보증금" in c for c in labels) or not any(("수급자" in c or "가군" in c) for c in labels):
        return []

    def col(*, money: str, other: bool):
        for i, c in enumerate(labels):
            is_other = any(w in c for w in OTHER)
            is_recip = not is_other and ("수급자" in c or "가군" in c or "가형" in c)
            if money in c and not any(p in c for p in PARTS) and (is_other if other else is_recip):
                return i
        return None

    dep_other, rent_other = col(money="보증금", other=True), col(money="임대료", other=True)
    dep_recip, rent_recip = col(money="보증금", other=False), col(money="임대료", other=False)
    if dep_other is None or rent_other is None:
        return []
    area_col = next((i for i, c in enumerate(labels) if "전용" in c or "공급형" in c or "면적" in c), None)
    name_col = next((i for i, c in enumerate(labels) if "단지" in c and "규모" not in c), None)
    count_col = next((i for i, c in enumerate(labels) if ("모집" in c or "공급" in c) and "호수" in c), None)

    units, current = [], ""
    for row in table[first_data:]:
        row = list(row) + [None] * (len(labels) - len(row))
        if name_col is not None and _clean(row[name_col]):
            current = _clean(row[name_col])
        deposit, rent = _int(row[dep_other]), _int(row[rent_other])
        if not deposit or not rent:
            continue
        area = None
        if area_col is not None:
            m = re.search(r"\d+(?:\.\d+)?", str(row[area_col] or ""))
            area = float(m.group()) if m else None
        units.append({
            "complex": current,
            "area": area,
            "count": _int(row[count_col]) if count_col is not None else None,
            "deposit": deposit,
            "rent": rent,
            "depositRecipient": _int(row[dep_recip]) if dep_recip is not None else None,
            "rentRecipient": _int(row[rent_recip]) if rent_recip is not None else None,
        })
    return units


def permanent_rental_supply(key: str, codes: dict, default_name: str = "") -> dict | None:
    """영구임대 공고 → 공급 정보(units, 수급자 외 금액). 실패하면 None. 표에 단지명이 없으면 default_name."""
    url = notice_pdf_url(key, codes)
    if not url:
        return None
    resp = requests.get(url, headers=HEADERS, timeout=60)
    resp.raise_for_status()
    if not resp.content.startswith(b"%PDF"):
        return None
    units = parse_rent_tables(resp.content)
    if not units:
        return None
    complexes: dict[str, list] = {}
    for u in units:
        complexes.setdefault(u.pop("complex") or default_name or "단지", []).append({"type": "", "groups": ["일반"], **u})
    return {"kind": "units", "rentBasis": "수급자 외", "pdf": url, "parser": PARSER_VERSION,
            "complexes": [{"name": k, "units": v} for k, v in complexes.items()]}
