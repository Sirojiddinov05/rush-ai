from getpass import getpass
import re
import keyring
from rush_agent_v10_115 import v1018_telegram
from rush_config import CONFIG

BOT = CONFIG["telegram_bot"]

def save_token(value):
    token = value.strip()
    if not re.fullmatch(r"[0-9]{5,16}:[A-Za-z0-9_-]{25,}", token):
        raise ValueError("Скопируйте только полный токен: цифры, двоеточие и символы после него.")
    bot = v1018_telegram("getMe", candidate_token=token)
    if not isinstance(bot, dict) or str(bot.get("username", "")).lower() != BOT.lower():
        raise ValueError(f"Это токен другого бота. Выберите @{BOT} в BotFather.")
    keyring.set_password("RushAI", "RUSH_TG_BOT_TOKEN", token)

def main():
    try:
        import tkinter as tk
        root = tk.Tk()
    except (ImportError, RuntimeError):
        save_token(getpass("Токен Telegram: "))
        return
    root.title("Rush AI — Telegram")
    message = tk.StringVar(value=f"Скопируйте токен @{BOT} из BotFather.")
    tk.Label(root, textvariable=message, wraplength=430, padx=20, pady=12).pack()
    success = []
    def paste():
        try:
            value = root.clipboard_get()
        except tk.TclError:
            message.set("Буфер пуст. Скопируйте токен на этом ПК.")
            return
        try:
            save_token(value)
        except (ValueError, RuntimeError) as exc:
            message.set(str(exc))
            return
        except Exception:
            message.set("Проверка или сохранение в Windows не удались.")
            return
        success.append(True)
        root.destroy()
    tk.Button(root, text="Вставить из буфера и проверить", command=paste).pack(pady=12)
    root.mainloop()
    if not success:
        raise SystemExit("Отменено.")
if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError) as err:
        raise SystemExit(str(err)) from None
    print(f"Telegram проверен: @{BOT}. Токен сохранён.")
