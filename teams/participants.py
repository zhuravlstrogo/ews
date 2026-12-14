"""Запуск сбора участников чата встречи через Microsoft Teams на macOS."""

import argparse
import os
from pathlib import Path
import subprocess
import sys

from env_config import load_env


def main():
    parser = argparse.ArgumentParser(description="Участники чата встречи Teams (macOS)")
    parser.add_argument("meeting", nargs="?", help="точное название встречи из списка чатов")
    parser.add_argument("--env", default=".env", help="файл с TEAMS_MEETING_NAME")
    parser.add_argument("--list", action="store_true", help="показать загруженные чаты встреч")
    args = parser.parse_args()
    if args.list and args.meeting:
        parser.error("--list используется без названия встречи")

    # Сохраняем окружение до загрузки .env, чтобы не передавать его значения Swift.
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(("EWS_", "SMTP_", "FROM_", "TEAMS_"))}
    load_env(args.env)
    meeting = "--list" if args.list else args.meeting or os.environ.get("TEAMS_MEETING_NAME")
    if not meeting:
        parser.error("укажите название встречи или заполните TEAMS_MEETING_NAME в .env")
    if sys.platform != "darwin":
        parser.error("сбор участников через Accessibility требует macOS")

    source = Path(__file__).with_name("teams_meeting_participants.swift")
    try:
        return subprocess.run(["swift", str(source), meeting], env=environment, check=False).returncode
    except OSError:
        print("Не удалось запустить Swift. Проверьте установку Xcode Command Line Tools.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
