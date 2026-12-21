"""Rush AI control center: a live dashboard of the agent on this PC.

Run "Open Control Center.cmd". A small web server starts on 127.0.0.1 only,
opens the page in the browser and refreshes the numbers every few seconds
from the agent's own databases. It only reads them: nothing is changed,
nothing leaves this computer, and customer texts are never shown, only
counts, handoff reasons and shortened ticket numbers.

    python rush_control_center.py            start and open the browser
    python rush_control_center.py --no-open  start without opening it
    python rush_control_center.py selftest   check the statistics code
"""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import webbrowser
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from rush_config import CONFIG

ROOT = Path(__file__).resolve().parent
APPDATA = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "RushAI"
PAGE = ROOT / "rush_control_center.html"
PORT = 8765
RUNNING_SECONDS = 180

STATUS_LABELS = {"working": "Работает", "maintenance": "Улучшение сервиса",
                 "preparing": "Подготовка к запуску", "paused": "Пауза", "unknown": "Не выбран"}
REASONS = [
    ("attachments", "Фото и вложения", ("влож",)),
    ("balance", "Возврат с баланса на карту", ("баланс",)),
    ("connection", "Ошибка связи с OpenAI", ("не удалось получить", "openai", "connection", "timeout")),
    ("earlier", "Уже был у оператора", ("ранее тикет",)),
    ("send", "Отправка не подтверждена", ("отправка не подтверждена",)),
    ("safety", "Безопасность", ("безопас", "тормоз", "травм")),
]
REASON_LABELS = {key: label for key, label, _ in REASONS} | {"model": "Решила модель"}


def reason_class(text):
    low = (text or "").lower()
    for key, _, words in REASONS:
        if any(word in low for word in words):
            return key
    return "model"


def _open_ro(path):
    if not path.is_file():
        return None
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2))


def _table(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def _service(root):
    try:
        data = json.loads((root / "rush_service_status.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"state": "unknown", "label": STATUS_LABELS["unknown"], "confirmed_at": None}
    state = data.get("status") if isinstance(data, dict) else None
    state = "working" if state == "active" else state
    state = state if state in STATUS_LABELS else "unknown"
    return {"state": state, "label": STATUS_LABELS[state], "confirmed_at": data.get("confirmed_at")}


def _latest_evals(logs):
    try:
        reports = sorted(logs.glob("evals_*.json"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return None
    for report in reversed(reports):
        try:
            data = json.loads(report.read_text(encoding="utf-8"))
            return {"passed": int(data["passed"]), "total": int(data["total"]),
                    "usd": data.get("usd"), "at": datetime.fromtimestamp(report.stat().st_mtime).isoformat(timespec="minutes")}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def _last_log(logs):
    try:
        files = list(logs.glob("rush_*.log"))
    except OSError:
        return None
    return max((f.stat().st_mtime for f in files), default=None)


def collect_stats(root=ROOT, appdata=APPDATA, now=None):
    now = now or datetime.now()
    today = now.date().isoformat()
    logs = appdata / "logs"
    out = {"now": now.isoformat(timespec="seconds"), "service": _service(root), "evals": _latest_evals(logs)}

    last_log = _last_log(logs)
    out["agent"] = {"last_log": datetime.fromtimestamp(last_log).isoformat(timespec="seconds") if last_log else None,
                    "running": bool(last_log) and now.timestamp() - last_log < RUNNING_SECONDS}

    handoffs = {}
    opened = _open_ro(appdata / "ticket_ownership.sqlite3")
    if opened:
        with opened as db:
            if _table(db, "human_tickets"):
                for ticket, notice, fingerprint in db.execute("SELECT ticket, notice, fingerprint FROM human_tickets"):
                    handoffs[(ticket, fingerprint or "")] = reason_class(notice)

    turns = []
    examples = pending = 0
    opened = _open_ro(root / "rush_learning.sqlite3")
    if opened:
        with opened as db:
            if _table(db, "live_turns"):
                turns = db.execute("SELECT ticket_id, fingerprint, outcome, input_tokens, cached_tokens, "
                                   "output_tokens, calls, updated_at FROM live_turns ORDER BY updated_at").fetchall()
            if _table(db, "approved_examples"):
                examples = db.execute("SELECT COUNT(*) FROM approved_examples").fetchone()[0]
            if _table(db, "operator_review"):
                pending = db.execute("SELECT COUNT(*) FROM operator_review WHERE approved_example_id IS NULL").fetchone()[0]

    outcome = Counter()
    outcome_today = Counter()
    reasons = Counter()
    reasons_today = Counter()
    calls = Counter()
    hours = [[0, 0] for _ in range(24)]
    day_keys = [(now.date() - timedelta(days=13 - i)).isoformat() for i in range(14)]
    days = {d: {"day": d, "sent": 0, "handoff": 0, "other": 0, "calls": 0, "usd": Decimal(0)} for d in day_keys}
    tickets, tickets_today = set(), set()
    recent = []
    tokens = 0
    matched = set()
    for ticket, fingerprint, state, inp, cached, outp, n, at in turns:
        key = (ticket, fingerprint)
        if key in handoffs:
            state = "handoff"
            matched.add(key)
        elif state == "sending":
            state = "prepared"
        is_today = str(at).startswith(today)
        bucket = days.get(str(at)[:10])
        if bucket:
            bucket[state if state in ("sent", "handoff") else "other"] += 1
        outcome[state] += 1
        tickets.add(ticket)
        calls[min(int(n or 0), 7)] += 1
        tokens += (inp or 0) + (outp or 0)
        if is_today:
            outcome_today[state] += 1
            tickets_today.add(ticket)
            hour = int(str(at)[11:13]) if len(str(at)) >= 13 and str(at)[11:13].isdigit() else None
            if hour is not None and state in ("sent", "handoff"):
                hours[hour][0 if state == "sent" else 1] += 1
        if state == "handoff":
            reasons[handoffs[key]] += 1
            if is_today:
                reasons_today[handoffs[key]] += 1
        recent.append({"at": str(at)[:19], "ticket": str(ticket)[:8], "outcome": state,
                       "reason": REASON_LABELS[handoffs[key]] if state == "handoff" else ""})
    for key, cls in handoffs.items():
        if key not in matched:
            reasons[cls] += 1
            outcome["handoff"] += 1

    usage = {"calls": 0, "calls_today": 0, "input": 0, "cached": 0, "output": 0,
             "usd": Decimal(0), "usd_today": Decimal(0), "unpriced": 0}
    opened = _open_ro(root / "rush_live_usage.sqlite3")
    if opened:
        with opened as db:
            if _table(db, "usage"):
                for day, inp, cached, outp, usd in db.execute(
                        "SELECT day, input_tokens, cached_tokens, output_tokens, usd FROM usage"):
                    usage["calls"] += 1
                    usage["input"] += inp or 0
                    usage["cached"] += cached or 0
                    usage["output"] += outp or 0
                    if usd is None:
                        usage["unpriced"] += 1
                    else:
                        usage["usd"] += Decimal(usd)
                    if day in days:
                        days[day]["calls"] += 1
                        if usd is not None:
                            days[day]["usd"] += Decimal(usd)
                    if day == today:
                        usage["calls_today"] += 1
                        if usd is not None:
                            usage["usd_today"] += Decimal(usd)
    usage["usd"] = float(round(usage["usd"], 6))
    usage["usd_today"] = float(round(usage["usd_today"], 6))

    total = len(turns) + len(handoffs) - len(matched)
    out.update({
        "turns": {"total": total, "today": sum(outcome_today.values()),
                  "outcomes": dict(outcome), "outcomes_today": dict(outcome_today)},
        "tickets": {"total": len(tickets | {t for t, _ in handoffs}), "today": len(tickets_today)},
        "handoffs": {"total": outcome["handoff"], "today": outcome_today["handoff"],
                     "reasons": {REASON_LABELS[k]: v for k, v in reasons.most_common()},
                     "reasons_today": {REASON_LABELS[k]: v for k, v in reasons_today.most_common()}},
        "calls_per_turn": {str(k): calls[k] for k in sorted(calls)},
        "tokens_per_turn": round(tokens / len(turns)) if turns else 0,
        "hours_today": hours,
        "days": [dict(d, usd=float(round(d["usd"], 6))) for d in days.values()],
        "recent": recent[-15:][::-1],
        "usage": usage,
        "learning": {"examples": examples, "pending_review": pending},
        "config": {"model": CONFIG["model"], "max_calls": CONFIG["max_api_calls_per_reply"]},
    })
    return out


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, kind):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"):
            return self._send(403, b"forbidden", "text/plain")
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if path == "/api/stats":
            try:
                body = json.dumps(collect_stats(), ensure_ascii=False).encode("utf-8")
            except (sqlite3.Error, OSError) as exc:
                body = json.dumps({"error": type(exc).__name__}).encode("utf-8")
                return self._send(503, body, "application/json; charset=utf-8")
            return self._send(200, body, "application/json; charset=utf-8")
        self._send(404, b"not found", "text/plain")

    def log_message(self, *args):
        pass


def selftest():
    failures = []

    def check(name, ok):
        print(("ok   " if ok else "FAIL ") + name)
        if not ok:
            failures.append(name)

    with tempfile.TemporaryDirectory() as tmp:
        root, appdata = Path(tmp) / "app", Path(tmp) / "local"
        (appdata / "logs").mkdir(parents=True)
        root.mkdir()
        empty = collect_stats(root, appdata, datetime(2026, 12, 22, 10, 0))
        check("empty folders give zeros", empty["turns"]["total"] == 0 and empty["usage"]["calls"] == 0
              and empty["service"]["state"] == "unknown" and empty["evals"] is None)

        with closing(sqlite3.connect(root / "rush_learning.sqlite3")) as db, db:
            db.execute("CREATE TABLE live_turns (ticket_id TEXT, fingerprint TEXT, outcome TEXT, question TEXT, answer TEXT,"
                       " reason TEXT, input_tokens INTEGER, cached_tokens INTEGER, output_tokens INTEGER, calls INTEGER, updated_at TEXT)")
            rows = [("aaaaaaaa-1", "f1", "sent", 2, "2026-12-22T09:10:00"),
                    ("bbbbbbbb-2", "f2", "prepared", 2, "2026-12-22T09:20:00"),
                    ("cccccccc-3", "f3", "superseded", 4, "2026-12-21T18:00:00"),
                    ("dddddddd-4", "f4", "prepared", 0, "2026-12-22T09:40:00")]
            for t, f, o, n, at in rows:
                db.execute("INSERT INTO live_turns VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                           (t, f, o, "секретный вопрос клиента", "ответ", "", 1000, 100, 50, n, at))
        with closing(sqlite3.connect(appdata / "ticket_ownership.sqlite3")) as db, db:
            db.execute("CREATE TABLE human_tickets(ticket TEXT PRIMARY KEY, row_key TEXT, notice TEXT, fingerprint TEXT)")
            db.execute("INSERT INTO human_tickets VALUES ('bbbbbbbb-2','r','Вложение клиента требует просмотра оператором','f2')")
            db.execute("INSERT INTO human_tickets VALUES ('dddddddd-4','r','Не удалось получить проверенный ответ Luna: APITimeoutError','f4')")
            db.execute("INSERT INTO human_tickets VALUES ('eeeeeeee-5','r','Клиент просит вернуть деньги с баланса на карту.','f5')")
        with closing(sqlite3.connect(root / "rush_live_usage.sqlite3")) as db, db:
            db.execute("CREATE TABLE usage (response_id TEXT PRIMARY KEY, day TEXT, model TEXT, input_tokens INTEGER,"
                       " cached_tokens INTEGER, output_tokens INTEGER, usd TEXT)")
            db.execute("INSERT INTO usage VALUES ('r1','2026-12-22','m',1000,100,50,'0.0001')")
            db.execute("INSERT INTO usage VALUES ('r2','2026-12-21','m',1000,0,50,'0.0002')")
            db.execute("INSERT INTO usage VALUES ('r3','2026-12-22','m',1000,0,50,NULL)")
        (root / "rush_service_status.json").write_text('{"status":"active"}', encoding="utf-8")
        (appdata / "logs" / "evals_2026-12-22_0241.json").write_text('{"passed":87,"total":87,"usd":0.0931}', encoding="utf-8")
        (appdata / "logs" / "rush_2026-12-22.log").write_text("x", encoding="utf-8")

        s = collect_stats(root, appdata, datetime(2026, 12, 22, 10, 0))
        o = s["turns"]["outcomes"]
        check("outcomes count sent, handoff, superseded", o == {"sent": 1, "handoff": 3, "superseded": 1})
        check("handoff without a turn is counted", s["turns"]["total"] == 5 and s["tickets"]["total"] == 5)
        check("today only counts today's turns", s["turns"]["today"] == 3 and s["tickets"]["today"] == 3)
        check("reasons are classified", s["handoffs"]["reasons"] == {"Фото и вложения": 1, "Ошибка связи с OpenAI": 1,
                                                                     "Возврат с баланса на карту": 1})
        check("usage sums and unpriced", s["usage"]["calls"] == 3 and s["usage"]["calls_today"] == 2
              and abs(s["usage"]["usd"] - 0.0003) < 1e-9 and s["usage"]["unpriced"] == 1)
        check("calls per turn", s["calls_per_turn"] == {"0": 1, "2": 2, "4": 1})
        check("hourly sent and handoff", s["hours_today"][9] == [1, 2])
        check("legacy active status means working", s["service"]["state"] == "working")
        check("latest evals report", s["evals"]["passed"] == 87 and s["evals"]["total"] == 87)
        check("recent list is newest first, shortened", s["recent"][0]["ticket"] == "dddddddd" and len(s["recent"]) == 4)
        check("customer text never appears", "секретный" not in json.dumps(s, ensure_ascii=False))
        d = s["days"]
        check("14 daily buckets ending today", len(d) == 14 and d[-1]["day"] == "2026-12-22"
              and d[-1]["sent"] == 1 and d[-1]["handoff"] == 2 and d[-2]["other"] == 1)
        check("daily usage", d[-1]["calls"] == 2 and d[-2]["calls"] == 1 and abs(d[-2]["usd"] - 0.0002) < 1e-9)
        check("old log means agent stopped", not s["agent"]["running"])
        check("unknown reason goes to model", reason_class("Клиент недоволен") == "model")
    print("Control center selftest:", "passed" if not failures else f"{len(failures)} failed")
    return 1 if failures else 0


def main(args):
    if args[:1] == ["selftest"]:
        return selftest()
    if not PAGE.is_file():
        print("Нет файла", PAGE.name)
        return 1
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        url = f"http://127.0.0.1:{PORT}/"
        print("Центр управления уже запущен:", url)
        if "--no-open" not in args:
            webbrowser.open(url)
        return 0
    url = f"http://127.0.0.1:{PORT}/"
    print("Центр управления Rush AI:", url)
    print("Данные читаются только с этого компьютера. Закройте окно, чтобы остановить.")
    if "--no-open" not in args:
        threading.Timer(0.6, webbrowser.open, (url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
