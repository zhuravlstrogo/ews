"""Загрузка локальных настроек Outlook и Teams."""

import os


def load_env(path=".env"):
    """Читает key=value из .env в os.environ (не перезаписывая уже заданное)."""
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
