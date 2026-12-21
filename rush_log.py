"""Copy everything Rush AI prints to a daily log file.

The console output stays exactly as before. Each line is also written, with
a timestamp, to %LOCALAPPDATA%\\RushAI\\logs\\rush_YYYY-MM-DD.log, and files
older than log_keep_days are deleted. A logging problem never stops the agent:
the file copy is simply switched off.
"""
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

LOG_DIR = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "RushAI" / "logs"


class _Tee:
    def __init__(self, stream, log):
        self._stream = stream
        self._log = log

    def write(self, text):
        result = self._stream.write(text)
        self._log.write(text)
        return result

    def flush(self):
        self._stream.flush()
        self._log.flush()

    def __getattr__(self, name):
        return getattr(self._stream, name)


class _DailyLog:
    def __init__(self, folder):
        self.folder = folder
        self.day = None
        self.file = None
        self.line_start = True
        self.enabled = True

    def _open(self, now):
        if self.file:
            self.file.close()
        self.day = now.date()
        self.file = open(self.folder / f"rush_{self.day.isoformat()}.log", "a", encoding="utf-8")

    def write(self, text):
        if not self.enabled or not text:
            return
        try:
            now = datetime.now()
            if self.day != now.date():
                self._open(now)
            stamp = now.strftime("%H:%M:%S ")
            parts = text.split("\n")
            out = []
            for i, part in enumerate(parts):
                if part and self.line_start:
                    out.append(stamp)
                out.append(part)
                if i < len(parts) - 1:
                    out.append("\n")
                    self.line_start = True
                elif part:
                    self.line_start = False
            self.file.write("".join(out))
            self.file.flush()
        except (OSError, ValueError):
            self.enabled = False

    def flush(self):
        if self.enabled and self.file:
            try:
                self.file.flush()
            except (OSError, ValueError):
                self.enabled = False


def remove_old_logs(folder, keep_days, today=None):
    cutoff = (today or datetime.now().date()) - timedelta(days=keep_days)
    for path in folder.glob("rush_????-??-??.log"):
        try:
            day = datetime.strptime(path.stem[5:], "%Y-%m-%d").date()
        except ValueError:
            continue
        if day < cutoff:
            try:
                path.unlink()
            except OSError:
                pass


def start(keep_days, folder=None):
    """Start copying stdout and stderr to the daily log. Returns the folder or None."""
    folder = Path(folder) if folder else LOG_DIR
    try:
        folder.mkdir(parents=True, exist_ok=True)
        remove_old_logs(folder, keep_days)
    except OSError:
        return None
    log = _DailyLog(folder)
    sys.stdout = _Tee(sys.stdout, log)
    sys.stderr = _Tee(sys.stderr, log)
    return folder
