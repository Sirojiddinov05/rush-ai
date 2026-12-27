"""Outside watchdog: the Telegram bot reports that this PC or the agent went silent.

The bot runs inside the agent, so it cannot speak when the PC is off. While LIVE works,
the agent sends a short signal to a Healthchecks.io check every minute. When the signals
stop, Healthchecks.io calls the Telegram address made here, and the message arrives from
our own bot. The signal contains no ticket or customer data.

The signal body is the Telegram chat ID of the operator on duty (empty when the admin is
on duty). A second Healthchecks.io integration puts it into its request as $BODY, so the
operator is told only during their own shift.

    python rush_heartbeat.py    open the setup window ("Сторож" in Rush AI.cmd)
"""
import json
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


def send_signal(url, duty_chat=None):
    body = str(duty_chat or "").encode("ascii")
    with urlopen(Request(url, data=body, method="POST", headers={"User-Agent": "agent-heartbeat"}), timeout=10) as response:
        response.read(100)


def alert_url(token, chat_id, text):
    """Telegram address that Healthchecks.io opens. It contains the bot token: keep it private."""
    return f"https://api.telegram.org/bot{token}/sendMessage?" + urlencode({"chat_id": chat_id, "text": text})


def duty_url(token):
    """Address of the second integration. It contains the bot token: keep it private."""
    return f"https://api.telegram.org/bot{token}/sendMessage"


def duty_body(text):
    """Request body: Healthchecks.io replaces $BODY with the chat ID from the latest signal."""
    return json.dumps({"chat_id": "$BODY", "text": text}, ensure_ascii=False)


class Heartbeat(threading.Thread):
    """Sends the signal while last_activity() (time.monotonic) stays fresh."""

    def __init__(self, url, last_activity, duty_chat=lambda: None, send=send_signal):
        super().__init__(name="heartbeat", daemon=True)
        self.url, self.last_activity, self.duty_chat, self.send = url, last_activity, duty_chat, send
        self.stopped = threading.Event()
        self.failing = False

    def beat(self):
        if time.monotonic() - self.last_activity() > STUCK_SECONDS:
            return False
        try:
            self.send(self.url, self.duty_chat())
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
        raise SystemExit("Администратор не привязан к боту. Сначала нажмите кнопку «Telegram-бот» в Rush AI.cmd и LIVE.")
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

    def copy(value, place, secret=False):
        root.clipboard_clear()
        root.clipboard_append(value)
        root.update()
        message.set("Скопировано. Вставьте " + place + " на Healthchecks.io."
                    + (" Никому не отправляйте: внутри токен бота." if secret else ""))

    def copy_button(label, value, place, secret=False):
        tk.Button(root, text=label, command=lambda: copy(value, place, secret)).pack(fill="x", padx=20, pady=4)

    tk.Button(root, text="1. Вставить адрес сигнала", command=paste).pack(fill="x", padx=20, pady=4)
    tk.Label(root, text="Webhook для администратора (метод GET)").pack(pady=(10, 0))
    copy_button("2. Адрес для «goes down»", alert_url(token, admin["chat_id"], DOWN_TEXT),
                "в поле URL под «Execute when a check goes down»", True)
    copy_button("3. Адрес для «goes up»", alert_url(token, admin["chat_id"], UP_TEXT),
                "в поле URL под «Execute when a check goes up»", True)
    tk.Label(root, text="Второй Webhook для дежурного (метод POST)").pack(pady=(10, 0))
    copy_button("4. Адрес, один для обоих полей URL", duty_url(token), "в оба поля URL", True)
    copy_button("5. Request Body для «goes down»", duty_body(DOWN_TEXT), "в Request Body под «goes down»")
    copy_button("6. Request Body для «goes up»", duty_body(UP_TEXT), "в Request Body под «goes up»")
    copy_button("7. Request Headers, один для обоих", "Content-Type: application/json", "в оба поля Request Headers")
    root.mainloop()
    print("Сторож настроен: сигнал пойдёт при следующем запуске LIVE." if signal_url()
          else "Адрес сигнала не сохранён. Сторож выключен.")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as err:
        raise SystemExit(str(err)) from None
