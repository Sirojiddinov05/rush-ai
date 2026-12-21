from getpass import getpass
import sys

import keyring

from rush_config import CONFIG

SERVICE = "RushAI"
MODEL = CONFIG["model"]
AI_ACCOUNT = CONFIG["ai_account"]


def clipboard_key_problem(value):
    if not value:
        return "Буфер пуст. Сначала скопируйте ключ на этом ПК."
    if "…" in value or "..." in value or "*" in value or "•" in value:
        return "Скопирован сокращённый или скрытый текст. Нужен полный секретный ключ."
    if len(value.splitlines()) > 1:
        return "Скопировано несколько строк. Выберите только строку ключа."
    if any(c.isspace() for c in value):
        return "В середине текста есть пробел или табуляция."
    if not value.isascii():
        return "В тексте есть символы вне латиницы ASCII. Проверьте источник копирования."
    if not value.startswith("sk-"):
        return "Скопированный текст не начинается с sk-. Проверьте, что скопирован сам ключ."
    if any(not 33 <= ord(c) <= 126 for c in value):
        return "В тексте есть невидимый управляющий символ."
    return ""


def read_key_window():
    import tkinter as tk
    window = tk.Tk()
    window.title("Rush AI — ключ OpenAI")
    result = []
    status = tk.StringVar(value="Скопируйте полный ключ на этом компьютере.")
    def paste():
        try:
            value = window.clipboard_get().strip()
        except tk.TclError:
            value = ""
        problem = clipboard_key_problem(value)
        if problem:
            status.set(problem)
            return
        result.append(value)
        window.destroy()
    tk.Label(window, textvariable=status, wraplength=420, padx=20, pady=16).pack()
    tk.Button(window, text="Вставить из буфера и проверить", command=paste).pack(padx=20, pady=12)
    window.mainloop()
    if not result:
        raise SystemExit("Ввод отменён.")
    return result[0]


def replace_openai_key():
    from openai import APIError, AuthenticationError, OpenAI

    from rush_api_check import probe, diagnostic

    api_key = read_key_window()
    if not api_key:
        raise SystemExit("Ключ не введён.")
    if not api_key.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in api_key):
        raise SystemExit("В ключе есть пробел или недопустимый символ. Скопируйте секретный ключ ещё раз.")
    try:
        with OpenAI(api_key=api_key, timeout=30, max_retries=0) as client:
            try:
                probe(client, MODEL)
            except APIError as exc:
                if getattr(exc, "status_code", None) != 400:
                    raise
                from rush_check_connection import report_error
                from urllib.parse import urlsplit
                print("Сервер API:", urlsplit(str(client.base_url)).hostname)
                print("Проверка ответа модели:")
                report_error(exc, api_key)
                print(f"Проверка доступа к {MODEL} с тем же введённым ключом:")
                try:
                    client.models.retrieve(MODEL)
                    print("Доступ к описанию модели: OK")
                except APIError as lookup:
                    report_error(lookup, api_key)
                raise SystemExit("Новый ключ не сохранён.") from None
    except AuthenticationError:
        raise SystemExit("OpenAI вернул 401. Этот ключ недействителен. Создайте новый ключ API.") from None
    except APIError as exc:
        raise SystemExit(diagnostic(exc, api_key)) from None
    keyring.set_password(SERVICE, "OPENAI_API_KEY", api_key)
    print(f"Ключ проверен на {MODEL} и сохранён в Windows.")


def main():
    if sys.argv[1:] == ["--openai-only"]:
        replace_openai_key()
        return
    print("Rush AI | Windows Credential Manager")
    api_key = getpass("Ключ OpenAI (Enter — оставить текущий): ").strip()
    password = getpass(f"Пароль Rush для {AI_ACCOUNT} (Enter — оставить текущий): ")
    token = getpass("Токен Telegram для уведомлений (Enter — пропустить): ").strip()
    if password:
        keyring.set_password(f"RushAI.{AI_ACCOUNT}", AI_ACCOUNT, password)
    credentials = {"OPENAI_API_KEY": api_key, "RUSH_TG_BOT_TOKEN": token}
    for name, value in credentials.items():
        if value:
            keyring.set_password(SERVICE, name, value)
    print("Готово.")


if __name__ == "__main__":
    main()
