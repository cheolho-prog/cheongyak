"""공고 유형 → 자격 규칙 매칭, 내 조건(프로필)으로 자격 판정.

규칙은 docs/rules.json 한 곳에서 관리한다. 앱(docs/app.js의 judge)도 같은 규칙과 같은 순서로 판정한다.
판정 결과: 'ok'(신청 가능) / 'check'(확인 필요) / 'no'(대상 아님)
"""
from __future__ import annotations

import json
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent.parent / "docs" / "rules.json"


def load_rules() -> dict:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


def match_rule(notice: dict, rules: dict) -> dict:
    text = f"{notice.get('type', '')} {notice.get('title', '')}"
    for rule in rules["typeRules"]:
        if any(word in text for word in rule["match"]):
            return {k: v for k, v in rule.items() if k != "match"}
    return dict(rules["defaultRule"])


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def couple_profile(p: dict) -> dict:
    """미혼인 사람이 예비신혼부부로 신청할 때의 조건: 결혼 후 세대(2인+자녀), 두 사람 소득·자산 합산."""
    def add(a, b):
        return None if a is None or b is None else a + b

    mine = _num(p.get("monthlyIncome")) or 0
    partner = _num(p.get("partnerIncome"))  # 만원
    known = mine > 0 and partner is not None
    return {**p, "marital": "예비신혼", "householdSize": 2 + int(_num(p.get("children")) or 0),
            "monthlyIncome": mine + partner * 10000 if known else 0, "dualIncome": bool(known and partner > 0),
            "assets": add(_num(p.get("assets")), _num(p.get("partnerAssets"))),
            "carValue": add(_num(p.get("carValue")), _num(p.get("partnerCar"))),
            "homeless": p.get("homeless") is not False and p.get("partnerHomeless") is not False,
            "parentIncome": 0, "recipient": False}


RANK = {"no": 0, "check": 1, "ok": 2}


def judge_detail(notice: dict, profile: dict | None, rules: dict) -> tuple[str, list[tuple[str, str]]]:
    """미혼 자격으로 판정하고, '예비신혼부부로도 보기'를 켰으면 둘 중 유리한 쪽을 쓴다 (app.js의 judge와 같은 규칙)."""
    p = profile or {}
    single = _judge_one(notice, p, rules)
    if not p.get("alsoCouple") or p.get("marital") != "미혼":
        return single
    text = f"{notice.get('type', '')} {notice.get('title', '')}"
    newlywed = any(t["need"] == "newlywed" and any(w in text for w in t["match"]) for t in rules["targets"])
    if not newlywed and not match_rule(notice, rules).get("couple"):
        return single
    couple = _judge_one(notice, couple_profile(p), rules)
    use_couple = RANK[couple[0]] > RANK[single[0]] or (newlywed and single[0] == "no")
    return couple if use_couple else single


def _judge_one(notice: dict, p: dict, rules: dict) -> tuple[str, list[tuple[str, str]]]:
    rule = match_rule(notice, rules)
    text = f"{notice.get('type', '')} {notice.get('title', '')}"
    reasons: list[tuple[str, str]] = []
    status = "ok"

    def fail(t):
        nonlocal status
        reasons.append(("no", t))
        status = "no"

    def warn(t):
        nonlocal status
        reasons.append(("check", t))
        if status != "no":
            status = "check"

    def ok(t):
        reasons.append(("ok", t))

    age = _num(p.get("age"))
    income = _num(p.get("monthlyIncome")) or 0
    size = max(1, min(8, int(_num(p.get("householdSize")) or 1)))
    table = rules["incomeTable"]["values"]

    # 1) 대상 계층 (제목에 고령자·신혼·청년 등이 있으면)
    targets = [t for t in rules["targets"] if any(w in text for w in t["match"])]
    filled = age is not None or income > 0  # 내 조건을 아직 입력하지 않았으면 대상 계층은 판정하지 않는다
    if targets:
        def fits(need):
            if not filled:
                return None
            if need == "elderly":
                return None if age is None else age >= 65
            if need == "youth":
                return None if age is None else 19 <= age <= 39
            if need == "newlywed":
                return p.get("marital") in ("신혼", "예비신혼") or bool(p.get("newborn"))
            if need == "multichild":
                return (_num(p.get("children")) or 0) >= 2
            if need == "recipient":
                return bool(p.get("recipient"))
            return None
        results = [fits(t["need"]) for t in targets]
        labels = "·".join(t["label"] for t in targets)
        if any(r is True for r in results):
            ok(f"{labels} 대상: 해당")
        elif any(r is None for r in results):
            warn(f"{labels} 대상: 내 조건을 입력하면 판정")
        else:
            fail(f"{labels} 대상 공고")
        is_youth = any(t["need"] == "youth" for t in targets)
    else:
        is_youth = False

    # 2) 무주택
    if rule.get("homeless"):
        if p.get("homeless") is False:
            fail("무주택 세대 요건")
        else:
            ok("무주택 요건")

    # 3) 소득
    cat = rule.get("category")
    if cat == "free":
        ok("소득 기준 없음")
    elif cat == "income":
        pct = rule.get("pctDualIncome") if p.get("dualIncome") and rule.get("pctDualIncome") else rule.get("pct")
        pct_max = (rule.get("pctMaxDual") if p.get("dualIncome") else rule.get("pctMax")) or pct
        if income <= 0:
            warn(f"소득 {pct}% 기준: 소득을 입력하면 판정")
        elif income <= table[str(size)] * pct / 100:
            ok(f"소득 {pct}% 이내")
        elif income <= table[str(size)] * pct_max / 100:
            warn(f"소득 {pct}% 초과: 넓은 면적({pct_max}% 이하)만 가능")
        else:
            fail(f"소득 {pct_max}% 초과")
        parent = _num(p.get("parentIncome"))
        if is_youth and income > 0:
            if parent is None:
                warn("청년 공고: 부모 소득 합산 여부 확인")
            elif income + parent * 10000 > table[str(min(8, size + 2))]:  # 부모 소득은 만원 단위
                warn("부모 소득 합산 시 100% 초과: 후순위 가능")
    else:
        warn("자격 조건 공고문 확인")

    # 4) 자산·자동차 (추정 기준이라 초과해도 '확인 필요'로만 표시)
    for key, label in (("asset", "총자산"), ("car", "자동차가액")):
        limit = rule.get(key)
        if not limit:
            continue
        mine = _num(p.get("assets" if key == "asset" else "carValue"))
        if mine is None:
            warn(f"{label} 기준(약 {limit / 10000:.2f}억) 확인" if key == "asset" else f"{label} 기준(약 {limit:,.0f}만원) 확인")
        elif mine > limit:
            warn(f"{label} 기준 초과 가능 (약 {limit:,.0f}만원)")
        else:
            ok(f"{label} 기준 이내")

    # 5) 거주지
    res = p.get("residence")
    if rule.get("residence") and rule["residence"] == notice.get("region"):  # 하남시 등 경기 공고에는 적용하지 않는다
        if not res:
            warn(f"{rule['residence']} 거주 요건 확인")
        elif res != rule["residence"]:
            fail(f"{rule['residence']} 거주자 대상")
        else:
            ok(f"{rule['residence']} 거주 요건")

    # 6) 내 조건에 없는 요건
    if rule.get("ask"):
        warn(rule["ask"])

    if not p.get("monthlyIncome") and not p.get("age"):
        warn("'내 조건'을 입력하면 자동 판정")
    return status, reasons


def judge(notice: dict, profile: dict | None, rules: dict) -> str:
    return judge_detail(notice, profile, rules)[0]
