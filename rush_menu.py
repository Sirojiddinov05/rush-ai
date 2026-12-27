"""Rush AI in one window: every action that used to be a separate .cmd file.

    python rush_menu.py              open the window (Rush AI.cmd)
    python rush_menu.py run <action>  run one action in this console

Each button opens the action in its own console, so closing the window does not
stop the agent.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AGENT = "rush_agent_v10_115.py"
SHIFT = "import rush_agent_v10_115 as agent; agent.rush_choose_shift()"

# action: (button, hint, commands for Python)
ACTIONS = {
    "live": ("▶  Запустить LIVE", "Агент отвечает клиентам", [["rush_start.py", "--live"]]),
    "preview": ("Предпросмотр", "Только черновики, клиентам ничего не уходит", [["rush_start.py"]]),
    "center": ("Центр управления", "Живая панель в браузере", [["rush_control_center.py"]]),
    "shift": ("Дежурный", "Кто получает переданные тикеты", [["-c", SHIFT]]),
    "status": ("Статус сервиса", "Работает, улучшение или подготовка", [["rush_choose_status.py"]]),
    "keys": ("Ключи и пароль", "OpenAI, Rush и Telegram", [["rush_save_keys.py"]]),
    "openai_key": ("Заменить ключ OpenAI", "Проверяет новый ключ и сохраняет", [["rush_save_keys.py", "--openai-only"]]),
    "telegram": ("Telegram-бот", "Подключить бота или сменить его", [["rush_telegram_setup.py"]]),
    "watchdog": ("Сторож", "Сообщение, если компьютер выключился", [["rush_heartbeat.py"]]),
    "install": ("Обновить компоненты", "Библиотеки и браузер агента",
                [["-m", "pip", "install", "-r", "requirements.txt"], ["-m", "playwright", "install", "chromium"]]),
    "check": ("Связь с OpenAI", "Ключ, доступ к модели, короткий запрос", [["rush_check_connection.py"]]),
    "tests": ("Тесты", "Без OpenAI, Rush и Telegram",
              [[AGENT, "selftest"], [AGENT, "test118"], [AGENT, "test18"], ["rush_control_center.py", "selftest"]]),
    "evals": ("Качество ответов", "Платные запросы к OpenAI", [["rush_evals.py"]]),
    "export": ("Экспорт тикетов", "Сохранить переписки в файл", [["rush_export_tickets.py"]]),
}
GROUPS = (
    ("Каждый день", ("preview", "center", "shift", "status")),
    ("Настройка", ("telegram", "watchdog", "keys", "openai_key", "install")),
    ("Проверка и данные", ("check", "tests", "evals", "export")),
)
# These close their console by themselves when they finish without an error.
CLOSE_WHEN_OK = ("live", "preview")


def console_python():
    """python.exe even when the window itself runs in pythonw.exe."""
    path = Path(sys.executable)
    return str(path.with_name("python.exe")) if path.name.lower() == "pythonw.exe" else str(path)


def wait_for(process):
    """Ctrl+C reaches the action too. Wait for it: LIVE still has to say goodbye in Telegram."""
    while True:
        try:
            return process.wait()
        except KeyboardInterrupt:
            continue


def run(action):
    label, _, commands = ACTIONS[action]
    if os.name == "nt":
        os.system("title Rush AI - " + action)
    env = dict(os.environ, PYTHONUTF8="1")
    failed = 0
    for command in commands:
        if len(commands) > 1:
            print("===", " ".join(command), flush=True)
        failed = wait_for(subprocess.Popen([console_python(), *command], cwd=ROOT, env=env)) or failed
    if len(commands) > 1:
        print("Есть ошибки, смотрите сообщения выше." if failed else "Готово, ошибок нет.")
    if failed or action not in CLOSE_WHEN_OK:
        try:
            input("\nНажмите Enter, чтобы закрыть окно.")
        except (KeyboardInterrupt, EOFError):
            pass
    return failed


def launch(action):
    subprocess.Popen([console_python(), str(ROOT / "rush_menu.py"), "run", action], cwd=ROOT,
                     env=dict(os.environ, PYTHONUTF8="1"),
                     creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))


def main():
    import tkinter as tk
    from tkinter import messagebox

    background, card, text, muted = "#f3f5f7", "#ffffff", "#15191d", "#65707a"
    root = tk.Tk()
    root.title("Rush AI")
    root.configure(bg=background, padx=18, pady=14)
    root.resizable(False, False)

    def press(action):
        if action == "evals" and not messagebox.askyesno(
                "Качество ответов", "Проверка отправляет платные запросы к OpenAI. Запустить?"):
            return
        try:
            launch(action)
        except OSError as exc:
            messagebox.showerror("Rush AI", f"Не удалось запустить: {exc}")

    label, hint, _ = ACTIONS["live"]
    tk.Button(root, text=f"{label}\n{hint}", command=lambda: press("live"), bg="#d8232a", fg="white",
              activebackground="#b81c22", activeforeground="white", relief="flat", cursor="hand2",
              font=("Segoe UI", 13, "bold"), pady=10).pack(fill="x")
    for title, actions in GROUPS:
        tk.Label(root, text=title, bg=background, fg=text, font=("Segoe UI", 11, "bold"),
                 anchor="w").pack(fill="x", pady=(14, 4))
        grid = tk.Frame(root, bg=background)
        grid.pack(fill="x")
        for column in (0, 1):
            grid.columnconfigure(column, weight=1, uniform="buttons")
        for index, action in enumerate(actions):
            label, hint, _ = ACTIONS[action]
            box = tk.Frame(grid, bg=card, highlightbackground="#d9dee3", highlightthickness=1)
            box.grid(row=index // 2, column=index % 2, sticky="nsew", padx=3, pady=3)
            tk.Button(box, text=label, command=lambda chosen=action: press(chosen), bg=card, fg=text,
                      relief="flat", cursor="hand2", anchor="w", font=("Segoe UI", 10, "bold"),
                      padx=10).pack(fill="x", pady=(4, 0))
            tk.Label(box, text=hint, bg=card, fg=muted, anchor="w", font=("Segoe UI", 8),
                     padx=12).pack(fill="x", pady=(0, 6))
    tk.Label(root, text="Каждая кнопка открывает своё окно. Это окно можно закрыть, агент продолжит работать.",
             bg=background, fg=muted, font=("Segoe UI", 8)).pack(pady=(12, 0))
    root.mainloop()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "run" and sys.argv[2] in ACTIONS:
        raise SystemExit(run(sys.argv[2]))
    if len(sys.argv) > 1:
        raise SystemExit("Использование: rush_menu.py [run " + "|".join(ACTIONS) + "]")
    main()
