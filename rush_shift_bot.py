"""Private Telegram commands for the on-duty Rush operator."""
import json
import re
import time

from rush_config import CONFIG

COMMANDS = [
    {"command": "add_operator", "description": "Добавить оператора"},
    {"command": "shift", "description": "Посмотреть или сменить дежурного"},
    {"command": "status", "description": "Посмотреть или сменить статус сервиса"},
    {"command": "menu", "description": "Показать кнопки управления"},
]
ADD_PROMPT = "Введите Telegram ID и точное имя исполнителя в Rush через пробел."
STATUS_BUTTON = "📊 Статус сервиса"
SHIFT_BUTTON = "👤 Дежурный"
BUTTON_COMMANDS = {STATUS_BUTTON: "/status", SHIFT_BUTTON: "/shift"}
ADMIN_ONLY = ("/shift", "/status", "/add_operator", "/menu")


class ShiftBot:
    def __init__(self, api, load, save, set_shift, current, key, admin,
                 status_labels=None, get_status=None, set_status=None):
        self.api, self.load, self.save = api, load, save
        self.status_labels = status_labels or {}
        self.get_status, self.set_status = get_status, set_status
        self.set_shift, self.current, self.key = set_shift, current, key
        self.admin = key(admin)
        self.offset = 0
        self.started = int(time.time())
        self.menu_ready = False
        self.menu_admin = None
        self.greeted = None
        self.next_poll = 0

    def main_keyboard(self):
        """Buttons that stay under the admin's input field."""
        row = [SHIFT_BUTTON]
        if self.status_labels:
            row.insert(0, STATUS_BUTTON)
        return {"keyboard": [row], "resize_keyboard": True, "is_persistent": True}

    def send(self, chat_id, text, keyboard=None):
        params = {"chat_id": chat_id, "text": text}
        if keyboard:
            params["reply_markup"] = json.dumps(keyboard, ensure_ascii=False)
        self.api("sendMessage", params)

    def handle(self, msg):
        chat = msg.get("chat", {})
        user = msg.get("from", {})
        cid = chat.get("id")
        if chat.get("type") != "private" or not cid or user.get("id") != cid or user.get("is_bot"):
            return
        text = (msg.get("text") or "").strip()
        text = BUTTON_COMMANDS.get(text, text)
        operators = self.load()
        is_admin = operators.get(self.admin, {}).get("chat_id") == cid
        # Leave one-time pairing codes to the existing local pairing workflow.
        if text == "/start" and not is_admin:
            self.send(cid, f"Ваш Telegram ID: {cid}. Сообщите его администратору Rush.")
            return
        if not is_admin:
            if text.split("@", 1)[0].split(" ", 1)[0] in ADMIN_ONLY:
                self.send(cid, "Эта команда доступна только администратору Rush. Ваш Telegram ID: " + str(cid))
            return
        if text in ("/start", "/menu"):
            self.send(cid, "Кнопки управления под полем ввода.", self.main_keyboard())
            return
        context = msg.get("reply_to_message", {})
        previous = context.get("text", "")
        if text.casefold() == "да" and context.get("from", {}).get("username", "").lower() == CONFIG["telegram_bot"].lower():
            lines = previous.splitlines()
            if lines and lines[-1].startswith("/add_operator "):
                text = lines[-1]
        if previous == ADD_PROMPT and not text.startswith("/"):
            text = "/add_operator " + text
        parts = text.split(maxsplit=1)
        if not parts:
            return
        cmd = parts[0].split("@", 1)[0]
        arg = parts[1].strip() if len(parts) > 1 else ""
        if cmd == "/shift":
            if not arg:
                names = sorted(v["name"] for v in operators.values())
                buttons = [[{"text": "/shift " + name}] for name in names]
                self.send(cid, "Сейчас дежурит " + self.current() + ". Выберите следующего оператора.",
                          {"keyboard": buttons, "resize_keyboard": True, "one_time_keyboard": True})
                return
            row = operators.get(self.key(arg))
            if not row:
                self.send(cid, "Имя не найдено. Откройте /shift или добавьте оператора через /add_operator.")
                return
            self.set_shift(row["name"])
            self.send(cid, "Новые тикеты и уведомления получит " + row["name"], self.main_keyboard())
        elif cmd == "/status" and self.status_labels and self.get_status and self.set_status:
            self.handle_status(cid, arg)
        elif cmd == "/add_operator":
            if not arg:
                self.send(cid, ADD_PROMPT, {"force_reply": True})
                return
            match = re.fullmatch(r"([1-9][0-9]{0,15})\s+([^<>\r\n]{2,100})", arg)
            if not match:
                self.send(cid, "Формат: /add_operator 123456789 Nosir")
                return
            target, name = int(match[1]), match[2].strip()
            key = self.key(name)
            if len(key) < 2 or key == self.key(CONFIG["ai_account"]):
                self.send(cid, "Введите имя человека из поля «Исполнитель» в Rush.")
                return
            if key in operators or any(r["chat_id"] == target for r in operators.values()):
                self.send(cid, "Это имя или Telegram ID уже привязаны. Проверьте список через /shift.")
                return
            try:
                person = self.api("getChat", {"chat_id": target})
            except RuntimeError:
                self.send(cid, "Не удалось проверить чат. Попросите оператора нажать Старт у бота и сверьте ID.")
                return
            if person.get("id") != target or person.get("type") != "private":
                self.send(cid, "Нужен ID личного чата оператора.")
                return
            # Confirm the Telegram identity before adding a destination for customer information.
            handle = person.get("username") or person.get("first_name") or str(target)
            confirm = "/add_operator " + str(target) + " " + name
            context = msg.get("reply_to_message", {})
            prompt = f"Подтвердите привязку {name} к {handle} (ID {target}). Ответьте на это сообщение словом ДА для подтверждения:\n{confirm}"
            if context.get("text") != prompt or not context.get("from", {}).get("is_bot"):
                self.send(cid, prompt, {"force_reply": True})
                return
            operators[key] = {"name": name, "chat_id": target, "chat_type": "private"}
            self.save(operators)
            self.send(cid, f"{name} добавлен. Для выбора смены нажмите /shift.")

    def handle_status(self, cid, arg):
        labels = self.status_labels
        if not arg:
            current = labels.get(self.get_status(), "не выбран")
            buttons = [[{"text": "/status " + label}] for label in labels.values()]
            self.send(cid, "Статус сервиса: " + current + ". Выберите новый статус.",
                      {"keyboard": buttons, "resize_keyboard": True, "one_time_keyboard": True})
            return
        wanted = arg.casefold()
        state = next((k for k, label in labels.items() if wanted in (k, label.casefold())), None)
        if not state:
            self.send(cid, "Такого статуса нет. Откройте /status и выберите кнопку.")
            return
        try:
            self.set_status(state)
        except (OSError, ValueError):
            self.send(cid, "Не удалось сохранить статус. Попробуйте ещё раз или используйте Choose Rush Status.cmd.")
            return
        self.send(cid, "Статус сервиса: " + labels[state] + ". Действует, пока его не сменят.",
                  self.main_keyboard())

    def poll(self):
        if time.monotonic() < self.next_poll:
            return
        try:
            if not self.menu_ready:
                self.api("setMyCommands", {"commands": "[]"})
                self.menu_ready = True
            admin_id = self.load().get(self.admin, {}).get("chat_id")
            if admin_id and self.menu_admin != admin_id:
                scope = json.dumps({"type": "chat", "chat_id": admin_id})
                self.api("setMyCommands", {"scope": scope, "commands": json.dumps(COMMANDS, ensure_ascii=False)})
                self.menu_admin = admin_id
            if not admin_id and self.greeted is None:
                print("Telegram: администратор не привязан к боту, кнопки управления не появятся."
                      " Запустите Setup Telegram.cmd.")
                self.greeted = False
            if admin_id and self.greeted != admin_id:
                self.send(admin_id, "Rush AI запущен. Кнопки управления под полем ввода.", self.main_keyboard())
                self.greeted = admin_id
            updates = self.api("getUpdates", {"offset": self.offset, "timeout": 0, "limit": 50,
                                               "allowed_updates": '["message"]'}, timeout=5)
            for update in updates:
                msg = update.get("message", {})
                if msg.get("date", 0) >= self.started:
                    self.handle(msg)
                self.offset = update["update_id"] + 1
            self.next_poll = time.monotonic() + 3
        except (RuntimeError, OSError) as exc:
            print("Telegram: управление сменой временно недоступно:", str(exc))
            self.next_poll = time.monotonic() + 30
