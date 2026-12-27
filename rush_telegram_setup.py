"""Connect a Telegram bot: check its token, save it and see who still has to press Start.

Any bot from @BotFather is accepted, so this is also how the agent moves to a new bot.
Operators stay linked: a private chat has the same ID for every bot. Telegram only
requires that each of them presses Start in the new bot.
"""
from getpass import getpass
import re
import keyring
from rush_agent_v10_115 import v1018_configured_token, v1018_load_map, v1018_telegram


def bot_name(token):
    bot = v1018_telegram("getMe", candidate_token=token)
    if not isinstance(bot, dict) or not bot.get("username"):
        raise ValueError("Telegram не вернул имя бота. Попробуйте ещё раз.")
    return bot["username"]


def check_token(value):
    """Return (token, bot username, text to confirm). Nothing is saved yet."""
    token = value.strip()
    if not re.fullmatch(r"[0-9]{5,16}:[A-Za-z0-9_-]{25,}", token):
        raise ValueError("Скопируйте только полный токен: цифры, двоеточие и символы после него.")
    name = bot_name(token)
    text = f"Найден бот @{name}."
    current = v1018_configured_token()
    if current and current.split(":", 1)[0] != token.split(":", 1)[0]:
        try:
            old = "@" + bot_name(current)
        except (ValueError, RuntimeError):
            old = "прежнего бота"
        text += f" Он заменит {old}."
    return token, name, text


def save_token(token):
    keyring.set_password("RushAI", "RUSH_TG_BOT_TOKEN", token)


def not_started(operators):
    """Names of linked operators whose chat the current bot cannot open yet."""
    missing = []
    for row in operators.values():
        try:
            chat = v1018_telegram("getChat", {"chat_id": row["chat_id"]})
            ready = isinstance(chat, dict) and chat.get("id") == row["chat_id"]
        except RuntimeError as exc:
            if getattr(exc, "code", None) is None:
                raise
            ready = False
        if not ready:
            missing.append(row["name"])
    return missing


def wait_for_start(name):
    operators = v1018_load_map()
    if not operators:
        print("Операторы ещё не привязаны. Привязка начнётся при запуске LIVE.")
        return
    while missing := not_started(operators):
        print(f"\nОткройте https://t.me/{name} и нажмите Start. Ещё не нажали:")
        for person in missing:
            print("  -", person)
        try:
            answer = input("Enter — проверить ещё раз, 0 — закончить: ").strip()
        except (KeyboardInterrupt, EOFError):
            answer = "0"
        if answer == "0":
            print("Им не будут приходить уведомления, пока они не нажмут Start.")
            return
    print("Все привязанные операторы нажали Start:", ", ".join(row["name"] for row in operators.values()))


def main():
    """Ask for a token and save it. Returns the bot username."""
    try:
        import tkinter as tk
        root = tk.Tk()
    except (ImportError, RuntimeError):
        token, name, text = check_token(getpass("Токен Telegram: "))
        if input(text + " Подключить? (да/нет): ").strip().casefold() != "да":
            raise SystemExit("Отменено.")
        save_token(token)
        return name
    root.title("Rush AI — Telegram")
    message = tk.StringVar(value="Скопируйте токен бота из BotFather.")
    tk.Label(root, textvariable=message, wraplength=430, padx=20, pady=12).pack()
    checked = []
    success = []

    def paste():
        checked.clear()
        connect_button.config(state="disabled")
        try:
            value = root.clipboard_get()
        except tk.TclError:
            message.set("Буфер пуст. Скопируйте токен на этом ПК.")
            return
        try:
            token, name, text = check_token(value)
        except (ValueError, RuntimeError) as exc:
            message.set(str(exc))
            return
        checked.append((token, name))
        message.set(text + " Нажмите «Подключить».")
        connect_button.config(state="normal")

    def connect():
        token, name = checked[0]
        try:
            save_token(token)
        except Exception:
            message.set("Сохранение в Windows не удалось.")
            return
        success.append(name)
        root.destroy()

    tk.Button(root, text="Вставить из буфера и проверить", command=paste).pack(pady=(12, 4))
    connect_button = tk.Button(root, text="Подключить", command=connect, state="disabled")
    connect_button.pack(pady=(4, 12))
    root.mainloop()
    if not success:
        raise SystemExit("Отменено.")
    return success[0]


if __name__ == "__main__":
    try:
        username = main()
        print(f"Telegram проверен: @{username}. Токен сохранён.")
        wait_for_start(username)
    except (ValueError, RuntimeError) as err:
        raise SystemExit(str(err)) from None
