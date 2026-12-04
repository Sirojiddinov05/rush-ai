from getpass import getpass
import sys

import keyring

SERVICE = "RushAI"


def replace_openai_key():
    from openai import APIError, AuthenticationError, OpenAI

    from rush_api_check import probe, diagnostic

    api_key = getpass("Вставьте новый ключ OpenAI и нажмите Enter: ").strip()
    if not api_key:
        raise SystemExit("Ключ не введён.")
    try:
        with OpenAI(api_key=api_key, timeout=30, max_retries=0) as client:
            probe(client, "gpt-6-luna")
    except AuthenticationError:
        raise SystemExit("OpenAI вернул 401. Этот ключ недействителен. Создайте новый ключ API.") from None
    except APIError as exc:
        raise SystemExit(diagnostic(exc, api_key)) from None
    keyring.set_password(SERVICE, "OPENAI_API_KEY", api_key)
    print("Ключ проверен на gpt-6-luna и сохранён в Windows.")


def main():
    if sys.argv[1:] == ["--openai-only"]:
        replace_openai_key()
        return
    print("Rush AI | Windows Credential Manager")
    api_key = getpass("Ключ OpenAI (Enter — оставить текущий): ").strip()
    password = getpass("Пароль Rush для ai_support (Enter — оставить текущий): ")
    token = getpass("Токен Telegram для уведомлений (Enter — пропустить): ").strip()
    if password:
        keyring.set_password("RushAI.ai_support", "ai_support", password)
    credentials = {"OPENAI_API_KEY": api_key, "RUSH_TG_BOT_TOKEN": token}
    for name, value in credentials.items():
        if value:
            keyring.set_password(SERVICE, name, value)
    print("Готово.")


if __name__ == "__main__":
    main()
