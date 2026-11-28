"""공고 유형 → 소득 기준 규칙 매칭, 프로필로 자격 판정.

규칙과 소득표는 docs/rules.json 한 곳에서 관리하고, 앱(app.js)도 같은 파일을 쓴다.
"""
from __future__ import annotations

import json
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent.parent / "docs" / "rules.json"


def load_rules() -> dict:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


def match_rule(notice: dict, rules: dict) -> dict:
    # 유형 필드를 먼저 보고, 거기서 못 찾으면 제목까지 본다.
    for text in (notice.get("type", ""), notice.get("type", "") + " " + notice.get("title", "")):
        for rule in rules["typeRules"]:
            if any(word in text for word in rule["match"]):
                return {k: v for k, v in rule.items() if k != "match"}
    return dict(rules["defaultRule"])


def judge(notice: dict, profile: dict | None, rules: dict) -> str:
    """'free'(소득 무관) / 'ok'(소득 기준 이내) / 'over'(소득 초과) / 'check'(확인 필요)."""
    rule = notice.get("rule") or match_rule(notice, rules)
    cat = rule.get("category")
    if cat == "free":
        return "free"
    if cat != "income" or not profile:
        return "check"
    try:
        size = max(1, min(8, int(profile.get("householdSize", 0))))
        income = float(profile.get("monthlyIncome", 0))
    except (TypeError, ValueError):
        return "check"
    if income <= 0:
        return "check"
    pct = rule.get("pctDualIncome") if profile.get("dualIncome") and rule.get("pctDualIncome") else rule.get("pct")
    base = rules["incomeTable"]["values"].get(str(size))
    if not pct or not base:
        return "check"
    return "ok" if income <= base * pct / 100 else "over"
