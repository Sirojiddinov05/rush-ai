import os
import runpy
import sys
from pathlib import Path

import keyring
from getpass import getpass

from rush_config import CONFIG
import rush_log

ROOT = Path(__file__).resolve().parent
AGENT = ROOT / "rush_agent_v10_115.py"


def main():
    if not AGENT.is_file():
        raise SystemExit(f"Файл агента не найден: {AGENT.name}")
    api_key = keyring.get_password("RushAI", "OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("Сохраните ключ OpenAI с помощью rush_save_keys.py.")
    os.environ["OPENAI_API_KEY"] = api_key

    live = sys.argv[1:] == ["--live"]
    args = [str(AGENT), "rush-live", "--ai-live" if live else "--ai-preview"]
    login = CONFIG["ai_account"]
    password = keyring.get_password(f"RushAI.{login}", login)
    if not password:
        password = getpass(f"Введите пароль Rush для {login}: ")
        if not password:
            raise SystemExit(f"Для входа нужен пароль {login}.")
        keyring.set_password(f"RushAI.{login}", login, password)
    os.environ.update(RUSH_LOGIN=login, RUSH_PASSWORD=password)
    args.append("--auto-login")

    os.chdir(ROOT)
    sys.argv = args
    log_dir = rush_log.start(CONFIG["log_keep_days"])
    if log_dir:
        print("Журнал:", log_dir)
    print("Rush AI v10.115 |", "LIVE — отправка клиентам" if live else "предпросмотр")
    runpy.run_path(str(AGENT), run_name="__main__")


if __name__ == "__main__":
    main()
