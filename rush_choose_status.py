import json
from datetime import datetime
from pathlib import Path

from rush_config import CONFIG

options = {"1": ("working", "Работает"),
           "2": ("maintenance", "Улучшение сервиса"),
           "3": ("preparing", "Подготовка к запуску")}
for key, (_, label) in options.items():
    print(f"{key}. {label}")
choice = input("Выбери подтверждённый статус (Enter — отмена): ").strip()
if choice in options:
    state, label = options[choice]
    path = Path(__file__).resolve().with_name("rush_service_status.json")
    record = {"status": state, "confirmed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
              "source": "manual_operator_confirmation"}
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    pending.replace(path)
    print(f"Статус сохранён на {CONFIG['status_valid_hours']} ч — {label}")
elif choice:
    print("Выбери 1, 2 или 3.")
