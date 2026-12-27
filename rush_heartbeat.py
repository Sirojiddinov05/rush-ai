"""Outside watchdog: the Telegram bot reports that this PC or the agent went silent.

The bot runs inside the agent, so it cannot speak when the PC is off. While LIVE works,
the agent sends a short signal to a Healthchecks.io check every minute. When the signals
stop, Healthchecks.io calls the Telegram address made here, and the message arrives from
our own bot. The signal contains no ticket or customer data.

    python rush_heartbeat.py    open the setup window (Setup Watchdog.cmd)
"""
import re
import threading
import time
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import keyring
from keyring.errors import KeyringError

SIGNAL_NAME = "RUSH_HEARTBEAT_URL"
SIGNAL_URL = re.compile(r"https://hc-ping\.com/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
SIGNAL_SECONDS = 60
# The signal stops when the agent's main loop has not moved for this long.
STUCK_SECONDS = 600
DOWN_TEXT = "🔴 Rush AI не отвечает: выключен компьютер, нет интернета или агент остановлен. ИИ не отвечает клиентам."
UP_TEXT = "🟢 Rush AI снова на связи."


def signal_url():
    """The saved signal address, or '' when the watchdog is not set up."""
    try:
        return (keyring.get_password("RushAI", SIGNAL_NAME) or "").strip()
    except KeyringError:
        return ""


def check_signal_url(value):
    url = value.strip()
    if not SIGNAL_URL.fullmatch(url):
        raise ValueError("Нужен адрес сигнала из Healthchecks.io. Он начинается с https://hc-ping.com/")
    return url


def send_signal(url):
    with urlopen(Request(url, headers={"User-Agent": "agent-heartbeat"}), timeout=10) as response:
        response.read(100)


def alert_url(token, chat_id, text):
    """Telegram address that Healthchecks.io opens. It contains the bot token: keep it private."""
    return f"https://api.telegram.org/bot{token}/sendMessage?" + urlencode({"chat_id": chat_id, "text": text})


class Heartbeat(threading.Thread):
    """Sends the signal while last_activity() (time.monotonic) stays fresh."""

    def __init__(self, url, last_activity, send=send_signal):
        super().__init__(name="heartbeat", daemon=True)
        self.url, self.last_activity, self.send = url, last_activity, send
        self.stopped = threading.Event()
        self.failing = False

    def beat(self):
        if time.monotonic() - self.last_activity() > STUCK_SECONDS:
            return False
        try:
            self.send(self.url)
        except (OSError, HTTPException) as exc:
            if not self.failing:
                print("Сторож: сигнал не отправлен:", type(exc).__name__)
            self.failing = True
            return False
        if self.failing:
            print("Сторож: сигнал снова отправляется.")
        self.failing = False
        return True

    def run(self):
        while not self.stopped.is_set():
            self.beat()
            self.stopped.wait(SIGNAL_SECONDS)

    def stop(self):
        self.stopped.set()


def main():
    import tkinter as tk

    from rush_agent_v10_115 import v1018_load_map, v1018_operator_key, v1018_token
    from rush_config import CONFIG

    token = v1018_token()
    admin = v1018_load_map().get(v1018_operator_key(CONFIG["default_operator"]))
    if not admin:
        raise SystemExit("Администратор не привязан к боту. Сначала запустите Setup Telegram.cmd и LIVE.")
    root = tk.Tk()
    root.title("Rush AI — сторож")
    message = tk.StringVar(value="Адрес сигнала уже сохранён." if signal_url()
                           else "Скопируйте адрес https://hc-ping.com/… из Healthchecks.io и нажмите кнопку 1.")
    tk.Label(root, textvariable=message, wraplength=460, padx=20, pady=12).pack()

    def paste():
        try:
            url = check_signal_url(root.clipboard_get())
            send_signal(url)
            keyring.set_password("RushAI", SIGNAL_NAME, url)
        except tk.TclError:
            message.set("Буфер пуст. Скопируйте адрес на этом ПК.")
        except ValueError as exc:
            message.set(str(exc))
        except (OSError, HTTPException):
            message.set("Healthchecks.io не принял сигнал. Проверьте адрес и интернет.")
        except KeyringError:
            message.set("Не удалось сохранить адрес в Windows.")
        else:
            message.set("Адрес сохранён, пробный сигнал отправлен. Теперь кнопка 2.")

    def copy(text, field):
        root.clipboard_clear()
        root.clipboard_append(alert_url(token, admin["chat_id"], text))
        root.update()
        message.set(f"Скопировано. Вставьте в поле URL под «{field}» на Healthchecks.io."
                    " Никому не отправляйте: внутри токен бота.")

    tk.Button(root, text="1. Вставить адрес сигнала", command=paste).pack(fill="x", padx=20, pady=4)
    tk.Button(root, text="2. Скопировать адрес для «goes down»",
              command=lambda: copy(DOWN_TEXT, "Execute when a check goes down")).pack(fill="x", padx=20, pady=4)
    tk.Button(root, text="3. Скопировать адрес для «goes up»",
              command=lambda: copy(UP_TEXT, "Execute when a check goes up")).pack(fill="x", padx=20, pady=(4, 16))
    root.mainloop()
    print("Сторож настроен: сигнал пойдёт при следующем запуске LIVE." if signal_url()
          else "Адрес сигнала не сохранён. Сторож выключен.")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as err:
        raise SystemExit(str(err)) from None
