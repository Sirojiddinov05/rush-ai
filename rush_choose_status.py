import json
import secrets
from datetime import datetime
from pathlib import Path

options = {"1": ("working", "Работает"),
           "2": ("maintenance", "Улучшение сервиса"),
           "3": ("preparing", "Подготовка к запуску")}
path = Path(__file__).resolve().with_name("rush_service_status.json")
try:
    current = json.loads(path.read_text(encoding="utf-8-sig")).get("status")
except (OSError, ValueError, AttributeError):
    current = None
labels = dict(options.values())
print("Сейчас:", labels.get("working" if current == "active" else current, "не выбран"))
for key, (_, label) in options.items():
    print(f"{key}. {label}")
choice = input("Выбери подтверждённый статус (Enter — отмена): ").strip()
if choice in options:
    state, label = options[choice]
    record = {"status": state, "confirmed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
              "source": "manual_operator_confirmation", "via": "manual"}
    pending = path.with_suffix("." + secrets.token_hex(8) + ".tmp")
    pending.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(path)
    print(f"Статус сохранён — {label}. Действует, пока его не сменят (здесь или /status в Telegram).")
elif choice:
    print("Выбери 1, 2 или 3.")
