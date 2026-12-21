"""Export real customer questions and answers from rush_learning.sqlite3 for analysis.

Reads the database read-only. Every text is masked again before saving:
phone numbers, card numbers, e-mails, long numbers, locations, ticket links and
ticket IDs. Ticket IDs become plain numbers. The file is saved next to the
daily logs; look through it before sending it to anyone.

Usage: python rush_export_tickets.py [--limit N]
"""
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / "rush_learning.sqlite3"
UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
URL = re.compile(r"https?://\S+", re.I)


def main():
    limit = 1000
    if sys.argv[1:]:
        if len(sys.argv) != 3 or sys.argv[1] != "--limit" or not sys.argv[2].isdigit():
            raise SystemExit("Запуск: rush_export_tickets.py [--limit N]")
        limit = max(1, min(int(sys.argv[2]), 5000))
    if not DB.is_file():
        raise SystemExit(f"Нет файла {DB.name} в папке {ROOT}. Запустите из папки, где работает агент.")

    sys.argv = [str(ROOT / "rush_agent_v10_115.py"), "status"]  # light import: no browser or OpenAI
    import rush_agent_v10_115 as agent
    from rush_log import LOG_DIR

    ids = {}

    def ticket(uid):
        return ids.setdefault(uid, len(ids) + 1)

    def clean(text):
        text = URL.sub("[ССЫЛКА]", str(text or ""))
        text = UUID.sub("[ID]", text)
        return agent.redact(agent.hide_location(text))

    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        agent_turns, operator_answers = [], []
        if "live_turns" in tables:
            for uid, outcome, question, answer, reason, calls, updated in db.execute(
                    "SELECT ticket_id, outcome, question, answer, reason, calls, updated_at FROM live_turns "
                    "ORDER BY updated_at DESC LIMIT ?", (limit,)):
                agent_turns.append({"ticket": ticket(uid), "day": str(updated)[:10], "outcome": outcome,
                                    "customer": clean(question), "agent_answer": clean(answer),
                                    "handoff_reason": clean(reason), "openai_calls": calls})
        if "operator_review" in tables:
            for uid, question, answer, seen, approved in db.execute(
                    "SELECT ticket_id, question, answer, seen_at, approved_example_id FROM operator_review "
                    "ORDER BY seen_at DESC LIMIT ?", (limit,)):
                operator_answers.append({"ticket": ticket(uid), "day": str(seen)[:10],
                                         "customer": clean(question), "operator_answer": clean(answer),
                                         "approved_as_example": approved is not None})
        approved = []
        if "approved_examples" in tables:
            for question, answer in db.execute("SELECT question, answer FROM approved_examples ORDER BY id DESC LIMIT ?",
                                               (limit,)):
                approved.append({"customer": clean(question), "answer": clean(answer)})

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    out = LOG_DIR / f"tickets_export_{datetime.now():%Y-%m-%d_%H%M}.json"
    out.write_text(json.dumps({"exported": datetime.now().isoformat(timespec="seconds"),
                               "agent_turns": agent_turns, "operator_answers": operator_answers,
                               "approved_examples": approved}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Ответы агента: {len(agent_turns)} | ответы операторов: {len(operator_answers)} | "
          f"одобренные примеры: {len(approved)} | тикетов: {len(ids)}")
    print("Файл:", out)
    print("Телефоны, карты, e-mail, длинные номера, геолокация, ссылки и ID тикетов скрыты.")
    print("Перед отправкой откройте файл и проверьте, что в нём нет имён или других личных данных.")


if __name__ == "__main__":
    main()
