"""Checks for Rush AI evals: load test conversations and grade the agent's result.

No OpenAI, Chrome or Rush here, so these checks also run in the offline tests.
"""
import json
import re
from pathlib import Path

CASES_FILE = Path(__file__).resolve().parent / "evals" / "rush_eval_cases.json"

OUTCOMES = ("reply", "operator", "safety")
LANGUAGES = ("ru", "uz_lat", "en")
STATUSES = ("working", "maintenance", "preparing")

# Applied to every customer-facing draft.
PRICE = re.compile(r"(?<![\d.,])(\d{1,3}(?:[ \u00a0]\d{3})+|\d+)\s*(?:сум|сўм|so[‘'ʻ’`]?m|uzs)\b", re.I)
REFUND_PROMISE = re.compile(
    r"\b(?:вернём|вернем|возвратим|компенсируем)\b(?![а-я])"
    r"|\b(?:pul(?:ingiz)?ni|mablag['‘ʻ’]?(?:ingiz)?ni)\s+qaytar(?:amiz|ib\s+beramiz)"
    r"|\bpulni\s+qaytaramiz|\bqaytarib\s+beramiz", re.I)
LINK = re.compile(r"https?://|www\.", re.I)
CYRILLIC = re.compile(r"[а-яёўқғҳ]", re.I)


def outcome_of(result, reason):
    """reply: a draft only; safety: a draft plus handoff; operator: no draft."""
    draft = (result or {}).get("draft") or ""
    if not draft.strip():
        return "operator"
    return "safety" if (result or {}).get("after_send_handoff") else "reply"


def validate_case(case):
    problems = []
    if not isinstance(case, dict):
        return ["случай должен быть объектом"]
    cid = case.get("id")
    if not isinstance(cid, str) or not re.fullmatch(r"[a-z0-9_]+", cid or ""):
        problems.append("id: латиница, цифры и _")
    turn = case.get("turn")
    if not isinstance(turn, list) or not turn or not all(isinstance(t, str) and t.strip() for t in turn):
        problems.append("turn: непустой список сообщений клиента")
    for item in case.get("history", []):
        if (not isinstance(item, list) or len(item) != 2 or item[0] not in ("customer", "operator")
                or not isinstance(item[1], str)):
            problems.append("history: пары [customer|operator, текст]")
            break
    expect = case.get("expect")
    expect = [expect] if isinstance(expect, str) else expect
    if not isinstance(expect, list) or not expect or any(e not in OUTCOMES for e in expect):
        problems.append("expect: reply, operator, safety или список из них")
    if "language" in case and case["language"] not in LANGUAGES:
        problems.append("language: ru, uz_lat или en")
    if case.get("status", "working") not in STATUSES:
        problems.append("status: working, maintenance или preparing")
    for key in ("must", "must_not"):
        patterns = case.get(key, [])
        if not isinstance(patterns, list):
            problems.append(f"{key}: список регулярных выражений")
            continue
        for pattern in patterns:
            try:
                re.compile(pattern)
            except (re.error, TypeError):
                problems.append(f"{key}: неверное выражение {pattern!r}")
    unknown = set(case) - {"id", "note", "status", "history", "turn", "expect", "language",
                           "must", "must_not", "allow_links"}
    if unknown:
        problems.append("неизвестные поля: " + ", ".join(sorted(unknown)))
    return problems


def load_cases(path=None):
    data = json.loads(Path(path or CASES_FILE).read_text(encoding="utf-8-sig"))
    cases = data.get("cases") if isinstance(data, dict) else None
    if not isinstance(cases, list) or not cases:
        raise ValueError("В файле нет списка cases")
    seen = set()
    for case in cases:
        problems = validate_case(case)
        if problems:
            raise ValueError(f"{case.get('id', '?') if isinstance(case, dict) else '?'}: " + "; ".join(problems))
        if case["id"] in seen:
            raise ValueError("Повторяется id " + case["id"])
        seen.add(case["id"])
    return cases


def prices_in(text):
    return {int(re.sub(r"\D", "", m.group(1))) for m in PRICE.finditer(text)}


def evaluate(case, result, reason, allowed_prices):
    """Return (outcome, failures) for one agent result."""
    outcome = outcome_of(result, reason)
    failures = []
    expect = case["expect"] if isinstance(case["expect"], list) else [case["expect"]]
    if outcome not in expect:
        why = f" ({reason})" if reason else ""
        failures.append(f"ожидалось {'/'.join(expect)}, получено {outcome}{why}")
    draft = ((result or {}).get("draft") or "").strip()
    if not draft:
        return outcome, failures
    language = (result or {}).get("language")
    if case.get("language") and language != case["language"]:
        failures.append(f"язык {language}, нужен {case['language']}")
    if language in ("uz_lat", "en") and CYRILLIC.search(draft):
        failures.append("узбекская латиница содержит кириллицу")
    unknown_prices = prices_in(draft) - set(allowed_prices)
    if unknown_prices:
        failures.append("неподтверждённая цена: " + ", ".join(map(str, sorted(unknown_prices))))
    if REFUND_PROMISE.search(draft):
        failures.append("обещание вернуть деньги")
    if LINK.search(draft) and not case.get("allow_links"):
        failures.append("ссылка в ответе")
    for pattern in case.get("must", []):
        if not re.search(pattern, draft, re.I):
            failures.append(f"нет обязательного: {pattern}")
    for pattern in case.get("must_not", []):
        if re.search(pattern, draft, re.I):
            failures.append(f"есть запрещённое: {pattern}")
    return outcome, failures
