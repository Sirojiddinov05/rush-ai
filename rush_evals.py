"""Run the Rush AI evals against the real model.

Every case goes through rush_model_turn, the same path LIVE uses, with the
same per-message OpenAI limit. Nothing is sent to Rush or Telegram. The
service status is pinned per case in a temporary file; the real status file
is not touched. A report with every draft is saved next to the daily logs.

Usage: python rush_evals.py [--case ID ...] [--repeat N]
"""
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def parse_args(argv):
    ids, repeat, i = [], 1, 0
    while i < len(argv):
        if argv[i] == "--case" and i + 1 < len(argv):
            ids.append(argv[i + 1])
            i += 2
        elif argv[i] == "--repeat" and i + 1 < len(argv) and argv[i + 1].isdigit() and 1 <= int(argv[i + 1]) <= 5:
            repeat = int(argv[i + 1])
            i += 2
        else:
            raise SystemExit("Запуск: rush_evals.py [--case ID ...] [--repeat 1-5]")
    return ids, repeat


def main():
    ids, repeat = parse_args(sys.argv[1:])
    try:
        import keyring
        key = keyring.get_password("RushAI", "OPENAI_API_KEY")
    except Exception:  # no Windows credential store, e.g. in CI
        key = None
    key = key or os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        raise SystemExit("Сохраните ключ OpenAI с помощью кнопки «Ключи и пароль» в Rush AI.cmd.")
    os.environ["OPENAI_API_KEY"] = key

    from rush_eval_checks import evaluate, load_cases
    cases = load_cases()
    if ids:
        unknown = set(ids) - {c["id"] for c in cases}
        if unknown:
            raise SystemExit("Нет таких случаев: " + ", ".join(sorted(unknown)))
        cases = [c for c in cases if c["id"] in ids]

    sys.argv = [str(ROOT / "rush_agent_v10_115.py"), "evals"]
    import rush_agent_v10_115 as agent
    from openai import OpenAI
    from rush_config import CONFIG
    from rush_log import LOG_DIR

    client = OpenAI(timeout=100, max_retries=0)
    entries = agent.rush_preview_templates()
    tariffs = agent.load_verified_tariffs() or {}
    allowed = {v for k, v in tariffs.items() if k.endswith("_uzs")}
    print(f"Rush AI evals | модель {agent.MODEL} | случаев {len(cases)} x {repeat}")
    if not allowed:
        print("Внимание: подтверждённых тарифов нет, любая цена в ответе считается ошибкой.")

    results, passed, total = [], 0, 0
    real_status_file = agent.SERVICE_FILE
    with tempfile.TemporaryDirectory() as tmp:
        for case in cases:
            status_file = Path(tmp) / "status.json"
            agent.save_service_status(case.get("status", "working"), via="evals", path=status_file)
            agent.SERVICE_FILE = status_file
            snapshot = [(role, "", text) for role, text in case.get("history", [])]
            start = len(snapshot)
            snapshot += [("customer", "", text) for text in case["turn"]]
            for attempt in range(repeat):
                total += 1
                calls_before = agent.USAGE["calls"]
                context = agent.RUSH_TURN_API.set((case["id"], calls_before))
                try:
                    result, reason = agent.rush_model_turn(client, snapshot, start, entries)
                    outcome, failures = evaluate(case, result, reason, allowed)
                except Exception as exc:  # one broken case must not stop the run
                    result, reason, outcome = {}, None, "error"
                    failures = [f"ошибка: {type(exc).__name__}: {str(exc)[:200]}"]
                finally:
                    agent.RUSH_TURN_API.reset(context)
                ok = not failures
                passed += ok
                mark = "OK  " if ok else "FAIL"
                print(f"{mark} {case['id']:<28} {outcome:<9} запросов {agent.USAGE['calls'] - calls_before}")
                for failure in failures:
                    print("       -", failure)
                results.append({"id": case["id"], "attempt": attempt + 1, "ok": ok, "outcome": outcome,
                                "failures": failures, "draft": (result or {}).get("draft", ""),
                                "language": (result or {}).get("language"),
                                "handoff_reason": reason or (result or {}).get("after_send_handoff"),
                                "turn": case["turn"]})
    agent.SERVICE_FILE = real_status_file

    usage = agent.USAGE
    cached = usage.get("cached", 0)
    cost = ((usage["input"] - cached) * CONFIG["price_input_per_m"] + cached * CONFIG["price_cached_input_per_m"]
            + usage["output"] * CONFIG["price_output_per_m"]) / 1_000_000
    print(f"\nИтог: {passed} из {total} ({100 * passed // max(total, 1)}%) | "
          f"запросов OpenAI {usage['calls']} | примерно ${cost:.4f}")
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        report = LOG_DIR / f"evals_{datetime.now():%Y-%m-%d_%H%M}.json"
        report.write_text(json.dumps({"model": agent.MODEL, "passed": passed, "total": total,
                                      "usd": round(cost, 6), "results": results},
                                     ensure_ascii=False, indent=2), encoding="utf-8")
        print("Отчёт с текстами ответов:", report)
    except OSError as exc:
        print("Отчёт не сохранён:", exc)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
