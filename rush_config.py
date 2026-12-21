"""Rush AI settings from rush_config.json, with built-in defaults.

A missing file or missing keys fall back to the defaults below, so the agent
behaves exactly as before the config existed. A broken file stops the
program with a clear message instead of silently using wrong values.
"""
import json
from pathlib import Path

CONFIG_FILE = Path(__file__).resolve().with_name("rush_config.json")

DEFAULTS = {
    # OpenAI model for every request. Change the prices below with it.
    "model": "gpt-6-luna",
    # USD per 1 million tokens, used only for the live-stats cost report.
    "price_input_per_m": 0.10,
    "price_cached_input_per_m": 0.01,
    "price_output_per_m": 0.50,
    # Rush account the agent signs in with and assigns its own tickets to.
    "ai_account": "ai_support",
    # Operator who receives handoffs when no shift has been chosen.
    "default_operator": "Sirojiddinov Sirojiddin",
    # Telegram bot (username without @) whose token Setup Telegram accepts.
    "telegram_bot": "sirojiddin_servicebot",
    # Most OpenAI requests the agent may make for one customer message.
    "max_api_calls_per_reply": 7,
    # Days to keep daily log files in %LOCALAPPDATA%\\RushAI\\logs.
    "log_keep_days": 14,
}


# Settings from older versions that are no longer used; ignored if present.
RETIRED = {"status_valid_hours"}


def _valid(key, value):
    default = DEFAULTS[key]
    if isinstance(default, str):
        return isinstance(value, str) and value.strip() != ""
    if isinstance(default, int):
        return isinstance(value, int) and not isinstance(value, bool) and value >= 1
    if isinstance(default, float):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0
    return False


def load(path=None):
    path = Path(path) if path else CONFIG_FILE
    config = dict(DEFAULTS)
    if not path.is_file():
        return config
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Не удалось прочитать {path.name}: {exc}") from None
    if not isinstance(data, dict):
        raise SystemExit(f"{path.name}: ожидается объект JSON с настройками.")
    data = {k: v for k, v in data.items() if k not in RETIRED}
    unknown = sorted(set(data) - set(DEFAULTS))
    if unknown:
        raise SystemExit(f"{path.name}: неизвестные настройки: {', '.join(unknown)}")
    for key, value in data.items():
        if not _valid(key, value):
            raise SystemExit(f"{path.name}: неверное значение «{key}»: {value!r}")
        config[key] = value.strip() if isinstance(value, str) else value
    return config


CONFIG = load()
