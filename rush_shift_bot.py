"""Private Telegram commands for the on-duty Rush operator."""
import json
import re
import time
from datetime import datetime, timedelta, timezone

from rush_config import CONFIG

COMMANDS = [
    {"command": "dashboard", "description": "Прислать панель заново"},
    {"command": "add_operator", "description": "Добавить оператора"},
    {"command": "shift", "description": "Посмотреть или сменить дежурного"},
    {"command": "status", "description": "Посмотреть или сменить статус сервиса"},
    {"command": "menu", "description": "Показать кнопки управления"},
]
ADD_PROMPT = "Введите Telegram ID и точное имя исполнителя в Rush через пробел."
STATUS_BUTTON = "📊 Статус сервиса"
SHIFT_BUTTON = "👤 Дежурный"
PANEL_BUTTON = "🌐 Панель"
BUTTON_COMMANDS = {STATUS_BUTTON: "/status", SHIFT_BUTTON: "/shift", PANEL_BUTTON: "/dashboard"}
ADMIN_ONLY = ("/shift", "/status", "/add_operator", "/menu", "/dashboard")
RUSH_ALERT_SECONDS = 120
PANEL_SECONDS = 15
OPENAI_CHECK_SECONDS = 60
TASHKENT = timezone(timedelta(hours=5))


def clock(stamp):
    """Tashkent time, with the date when it is not today."""
    moment = datetime.fromtimestamp(stamp, TASHKENT)
    same_day = moment.date() == datetime.now(TASHKENT).date()
    return moment.strftime("%H:%M" if same_day else "%d.%m %H:%M")


class ShiftBot:
    def __init__(self, api, load, save, set_shift, current, key, admin,
                 status_labels=None, get_status=None, set_status=None,
                 check_openai=None, get_stats=None, panel_file=None):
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
        # The agent calls poll() on every step, so this shows that its main loop is moving.
        self.last_poll = time.monotonic()
        # check_openai() -> (ok, text); get_stats() -> numbers for today or None.
        self.check_openai, self.get_stats = check_openai, get_stats
        self.paused_at = None
        self.rush_ok = None
        self.rush_ok_at = None
        self.rush_down_at = None
        self.rush_reason = ""
        self.rush_alerted = False
        self.outbox = []
        # The operator on duty also hears whether the bot works: (chat_id, text).
        self.duty_outbox = []
        self.duty_told = None
        self.duty_seen = False
        # The live panel is one pinned message that the bot keeps editing. Its ID is
        # stored in panel_file so that a restart continues the same message.
        self.panel_file = panel_file
        self.panel = self.load_panel()
        self.panel_view = "main"
        self.next_panel = 0
        self.openai_result = None
        self.next_openai = 0

    @property
    def paused(self):
        return self.paused_at is not None

    def main_keyboard(self):
        """Buttons that stay under the admin's input field."""
        row = [SHIFT_BUTTON]
        if self.status_labels:
            row.insert(0, STATUS_BUTTON)
        rows = [[PANEL_BUTTON], row] if self.panel_file else [row]
        return {"keyboard": rows, "resize_keyboard": True, "is_persistent": True}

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
        if text.casefold() == "да" and context.get("from", {}).get("is_bot"):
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
        elif cmd == "/dashboard" and self.panel_file:
            self.new_panel(cid)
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
            self.send(cid, "Не удалось сохранить статус. Попробуйте ещё раз или используйте кнопку «Статус сервиса» в Rush AI.cmd.")
            return
        self.send(cid, "Статус сервиса: " + labels[state] + ". Действует, пока его не сменят.",
                  self.main_keyboard())

    def duty_chat(self):
        """Chat of the operator on duty, or None when it is the admin or is not linked."""
        operators = self.load()
        chat_id = operators.get(self.key(self.current()), {}).get("chat_id")
        return None if chat_id == operators.get(self.admin, {}).get("chat_id") else chat_id

    def tell_duty(self, text):
        chat_id = self.duty_chat()
        if chat_id:
            self.duty_outbox.append((chat_id, text))

    def announce(self, text):
        self.outbox.append(text)
        self.tell_duty(text)

    def welcome_duty(self):
        """Tell an operator whose shift is on that the bot works, once per start and per shift."""
        chat_id = self.duty_chat()
        if chat_id and chat_id != self.duty_told:
            text = ("👤 Началась ваша смена. Агент: " + self.agent_state() if self.duty_seen
                    else "🟢 Rush AI запущен. Сейчас ваша смена.")
            self.duty_outbox.append((chat_id, text))
        self.duty_told, self.duty_seen = chat_id, True

    def deliver_duty(self):
        while self.duty_outbox:
            chat_id, text = self.duty_outbox[0]
            try:
                self.send(chat_id, text)
            except RuntimeError as exc:
                if getattr(exc, "code", None) not in (400, 403):
                    raise
                print("Telegram: дежурный не нажал Start у бота, сообщение ему не доставлено.")
            self.duty_outbox.pop(0)

    def note_rush(self, ok, reason=""):
        """Remember whether the Rush ticket list loads; queue an alert when it stays down."""
        now = time.time()
        if ok:
            if self.rush_alerted:
                minutes = max(1, round((now - self.rush_down_at) / 60))
                self.announce(f"✅ Связь с Rush восстановлена. Её не было около {minutes} мин.")
            self.rush_ok_at, self.rush_down_at, self.rush_alerted = now, None, False
        else:
            self.rush_reason = reason or "список тикетов не загрузился"
            if self.rush_down_at is None:
                self.rush_down_at = now
            if not self.rush_alerted and now - self.rush_down_at >= RUSH_ALERT_SECONDS:
                self.announce(f"⚠️ Нет связи с Rush с {clock(self.rush_down_at)}: {self.rush_reason}."
                              " Агент не видит тикеты и повторяет подключение сам.")
                self.rush_alerted = True
        self.rush_ok = ok

    def agent_state(self):
        if self.paused:
            return "⏸ на паузе с " + clock(self.paused_at)
        if self.rush_ok is False:
            return "⚠️ запущен, но не видит тикеты"
        if self.rush_ok is None:
            return "⏳ запускается"
        return "✅ работает"

    def report(self):
        """One message: is the agent working, are its services reachable, what it did today."""
        agent = self.agent_state()
        if self.rush_ok:
            rush = "✅ есть связь, список загружен в " + clock(self.rush_ok_at)
        elif self.rush_ok is None:
            rush = "⏳ список тикетов ещё не загружен"
        else:
            rush = f"❌ нет с {clock(self.rush_down_at)}: {self.rush_reason}"
        lines = ["🤖 Агент: " + agent, "Запущен: " + clock(self.started), "", "🌐 Связь", "Rush: " + rush]
        if self.check_openai:
            if self.openai_result is None or time.monotonic() >= self.next_openai:
                self.openai_result = self.check_openai()
                self.next_openai = time.monotonic() + OPENAI_CHECK_SECONDS
            ok, text = self.openai_result
            lines.append("OpenAI: " + ("✅ " if ok else "❌ ") + text)
        lines.append("Telegram: ✅ есть связь")
        stats = self.get_stats() if self.get_stats else None
        if stats:
            lines += ["", "📈 Сегодня", f"Тикетов: {stats['tickets']}", f"Ответов отправлено: {stats['sent']}",
                      f"Передано оператору: {stats['handoff']}", f"Запросов к OpenAI: {stats['calls']}"]
        elif self.get_stats:
            lines += ["", "📈 Цифры за сегодня сейчас недоступны"]
        lines.append("")
        if self.status_labels and self.get_status:
            lines.append("Статус сервиса: " + self.status_labels.get(self.get_status(), "не выбран"))
        lines.append("Дежурный: " + self.current())
        lines += ["", datetime.now(TASHKENT).strftime("🔄 Обновлено в %H:%M:%S")
                  + ". Если время отстало на несколько минут, агент выключен или нет интернета."]
        return "\n".join(lines)

    def load_panel(self):
        if not self.panel_file:
            return None
        try:
            data = json.loads(self.panel_file.read_text(encoding="utf-8"))
            return {"chat_id": int(data["chat_id"]), "message_id": int(data["message_id"])}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def panel_keyboard(self):
        """Buttons inside the panel. The start time in the data rejects presses from an earlier run."""
        def button(text, action):
            return {"text": text, "callback_data": f"{self.started}:{action}"}

        if self.panel_view == "status":
            current = self.get_status()
            rows = [[button(("• " if key == current else "") + label, "status=" + key)]
                    for key, label in self.status_labels.items()]
            return {"inline_keyboard": rows + [[button("← Назад", "main")]]}
        if self.panel_view == "shift":
            current = self.key(self.current())
            people = sorted(self.load().items(), key=lambda item: item[1]["name"])
            rows = [[button(("• " if key == current else "") + row["name"], f"shift={row['chat_id']}")]
                    for key, row in people]
            return {"inline_keyboard": rows + [[button("← Назад", "main")]]}
        toggle = button("▶️ Продолжить работу", "resume") if self.paused else button("⏸ Пауза агента", "pause")
        settings = [button(SHIFT_BUTTON, "shift")]
        if self.status_labels:
            settings.insert(0, button(STATUS_BUTTON, "status"))
        return {"inline_keyboard": [[toggle, button("🔄 Обновить", "refresh")], settings]}

    def new_panel(self, chat_id):
        """Send the panel as the newest message, pin it and remove the previous one."""
        old, self.panel_view = self.panel, "main"
        sent = self.api("sendMessage", {"chat_id": chat_id, "text": self.report(), "disable_notification": "true",
                                        "reply_markup": json.dumps(self.panel_keyboard(), ensure_ascii=False)})
        self.panel = {"chat_id": chat_id, "message_id": sent["message_id"]}
        self.next_panel = time.monotonic() + PANEL_SECONDS
        try:
            self.panel_file.write_text(json.dumps(self.panel), encoding="utf-8")
        except OSError:
            print("Telegram: не удалось запомнить панель; после перезапуска бот пришлёт новую.")
        extra = [("pinChatMessage", dict(self.panel, disable_notification="true"))]
        if old:
            extra.append(("deleteMessage", old))
        for method, params in extra:
            try:
                self.api(method, params)
            except RuntimeError:
                pass  # The panel works unpinned too, and an old message may already be gone.

    def update_panel(self, chat_id):
        if not self.panel or self.panel["chat_id"] != chat_id:
            self.new_panel(chat_id)
            return
        try:
            self.api("editMessageText", dict(self.panel, text=self.report(),
                                             reply_markup=json.dumps(self.panel_keyboard(), ensure_ascii=False)))
        except RuntimeError as exc:
            if getattr(exc, "code", None) != 400:
                raise
            self.new_panel(chat_id)  # The admin deleted the message.
        self.next_panel = time.monotonic() + PANEL_SECONDS

    def handle_button(self, query):
        """A press on a button inside the panel."""
        chat_id = query.get("message", {}).get("chat", {}).get("id")
        admin_id = self.load().get(self.admin, {}).get("chat_id")
        if not admin_id or query.get("from", {}).get("id") != admin_id or chat_id != admin_id:
            return
        run, _, action = str(query.get("data", "")).partition(":")
        note = ""
        if run != str(self.started):
            note = "Агент перезапускался. Нажмите ещё раз."
        elif action in ("main", "status", "shift"):
            self.panel_view = action
        elif action == "refresh":
            self.next_openai = 0
        elif action == "pause":
            if not self.paused:
                self.paused_at = time.time()
                print("Telegram: агент поставлен на паузу.")
                self.tell_duty("⏸ Агент на паузе: не берёт тикеты и не отвечает клиентам.")
            note = "Пауза: агент не берёт тикеты и не отвечает клиентам."
        elif action == "resume":
            if self.paused:
                self.paused_at = None
                print("Telegram: агент снят с паузы.")
                self.tell_duty("▶️ Агент снова работает.")
            note = "Агент снова работает и проверит тикеты, пришедшие за время паузы."
        elif action.startswith("status=") and action[7:] in self.status_labels:
            try:
                self.set_status(action[7:])
                note = "Статус сервиса: " + self.status_labels[action[7:]]
                self.panel_view = "main"
            except (OSError, ValueError):
                note = "Не удалось сохранить статус. Попробуйте ещё раз."
        elif action.startswith("shift="):
            row = next((r for r in self.load().values() if str(r["chat_id"]) == action[6:]), None)
            if row:
                self.set_shift(row["name"])
                note = "Новые тикеты получит " + row["name"]
                self.panel_view = "main"
        self.next_panel = 0
        try:
            self.api("answerCallbackQuery", {"callback_query_id": query["id"], "text": note})
        except RuntimeError:
            pass  # Telegram drops the confirmation when the agent was busy; the panel still updates.

    def farewell(self, reason=""):
        """Tell the admin that the agent stopped: after this nobody answers the buttons."""
        try:
            admin_id = self.load().get(self.admin, {}).get("chat_id")
            if admin_id and self.panel and self.panel["chat_id"] == admin_id:
                self.api("editMessageText", dict(self.panel, text="🛑 Агент остановлен в " + clock(time.time())
                         + ". Панель оживёт после запуска LIVE."), timeout=5)
            if admin_id:
                self.api("sendMessage", {"chat_id": admin_id, "text": "🛑 Rush AI остановлен"
                         + (f" ({reason})" if reason else "") + ". Кнопки не работают до следующего запуска LIVE."},
                         timeout=5)
        except (RuntimeError, OSError):
            print("Telegram: не удалось сообщить администратору об остановке.")
        try:
            duty = self.duty_chat()
            if duty:
                self.api("sendMessage", {"chat_id": duty, "text": "🛑 Rush AI остановлен"
                         + (f" ({reason})" if reason else "") + ". ИИ не отвечает клиентам."}, timeout=5)
        except (RuntimeError, OSError):
            print("Telegram: не удалось сообщить дежурному об остановке.")

    def poll(self):
        self.last_poll = time.monotonic()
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
                      " Нажмите кнопку «Telegram-бот» в Rush AI.cmd.")
                self.greeted = False
            if admin_id and self.greeted != admin_id:
                self.send(admin_id, "🟢 Rush AI запущен. Кнопки управления под полем ввода.", self.main_keyboard())
                self.greeted = admin_id
            while admin_id and self.outbox:
                self.send(admin_id, self.outbox[0])
                self.outbox.pop(0)
            updates = self.api("getUpdates", {"offset": self.offset, "timeout": 0, "limit": 50,
                                               "allowed_updates": '["message","callback_query"]'}, timeout=5)
            for update in updates:
                msg = update.get("message", {})
                if update.get("callback_query"):
                    self.handle_button(update["callback_query"])
                elif msg.get("date", 0) >= self.started:
                    self.handle(msg)
                self.offset = update["update_id"] + 1
            self.welcome_duty()
            self.deliver_duty()
            if self.panel_file and admin_id and time.monotonic() >= self.next_panel:
                self.update_panel(admin_id)
            self.next_poll = time.monotonic() + 3
        except (RuntimeError, OSError) as exc:
            print("Telegram: управление сменой временно недоступно:", str(exc))
            self.next_poll = time.monotonic() + 30
