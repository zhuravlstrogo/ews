#!/usr/bin/env python3
"""Чтение Teams через официальный Graph PowerShell или MSAL.

Без собственного Client ID (нужны pwsh и Microsoft.Graph.Authentication):
    python3 teams_check.py --env /path/to/.env --backend powershell

С собственным TEAMS_CLIENT_ID:
    python3 teams_check.py --backend msal
    python3 teams_check.py --backend msal --chats
    python3 teams_check.py --backend msal --send CHAT_ID "Текст"

Пароль почты не используется. PowerShell выполняет обычный вход в браузере;
--device-code выбирает вместо него вход по коду. Политики организации сохраняются.
"""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

import teams_mail as t


def powershell_command(args, cfg):
    """Команда официального SDK. Ни пароль, ни токен в аргументы не передаются."""
    if args.send or args.chats:
        raise ValueError("Backend powershell читает последнее сообщение; --chats/--send доступны в MSAL")
    executable = args.pwsh or shutil.which("pwsh")
    if not executable:
        raise ValueError(
            "PowerShell не установлен. Установи pwsh, затем выполни в нём: "
            "Install-Module Microsoft.Graph.Authentication -Scope CurrentUser. "
            "Собственный Client ID не нужен. См. TEAMS.md."
        )
    command = [executable, "-NoLogo", "-NoProfile", "-File",
               str(Path(__file__).with_name("teams_read.ps1")), "-Tenant", cfg.tenant]
    hint = args.login_hint or os.environ.get("TEAMS_LOGIN_HINT") or os.environ.get("FROM_EMAIL", "")
    if hint:
        command += ["-LoginHint", hint.split(",")[0].strip()]
    if args.chat_id:
        command += ["-ChatId", args.chat_id]
    if args.device_code:
        command += ["-DeviceCode"]
    if args.signin_only:
        command += ["-SignInOnly"]
    return command


def main():
    p = argparse.ArgumentParser(description="Чтение сообщений Teams через Microsoft Graph")
    p.add_argument("--env", default=".env")
    p.add_argument("--backend", choices=["auto", "powershell", "msal"], default="auto",
                   help="auto: MSAL при наличии Client ID, иначе официальный PowerShell SDK")
    p.add_argument("--pwsh", help="путь к pwsh, если он не в PATH")
    p.add_argument("--login-hint", help="имя входа для браузера (не проверка существования учётки)")
    p.add_argument("--device-code", action="store_true", help="PowerShell: вход по коду вместо браузера")
    p.add_argument("--signin-only", action="store_true", help="только проверить вход и профиль")
    p.add_argument("--chats", action="store_true", help="MSAL: показать последние чаты")
    p.add_argument("--chat-id", help="последнее сообщение конкретного чата, не канала")
    p.add_argument("--send", nargs=2, metavar=("CHAT_ID", "TEXT"), help="MSAL: отправить сообщение в чат")
    args = p.parse_args()

    t.load_env(args.env)
    cfg = t.TeamsConfig.from_env()
    backend = args.backend
    if backend == "auto":
        backend = "msal" if cfg.client_id else "powershell"
    try:
        if backend == "powershell":
            command = powershell_command(args, cfg)
            # Do not pass the mail password loaded from .env to another runtime.
            environment = {key: value for key, value in os.environ.items()
                           if key not in {"SMTP_PASSWORD", "EWS_PASSWORD"}}
            return subprocess.run(command, env=environment, check=False).returncode

        cfg.validate()
        if args.send:
            cfg.scopes = [scope for scope in cfg.scopes if scope != "Chat.Read"]
            if "Chat.ReadWrite" not in cfg.scopes:
                cfg.scopes.append("Chat.ReadWrite")
        token = t.get_token(cfg)
        who = t.me(token)
        print(f"Вход выполнен: {who.get('displayName')} <{who.get('userPrincipalName')}>")
        if args.signin_only:
            return 0
        if args.send:
            t.send_chat_message(token, *args.send)
            print("Отправлено.")
            return 0
        if args.chats:
            for chat in t.list_chats(token, top=10):
                preview = chat.get("lastMessagePreview") or {}
                print(f"- {t.chat_title(chat, who.get('id'), token)} | "
                      f"{preview.get('createdDateTime', '')[:16]} | {chat['id']}")
        message = t.last_message(token, args.chat_id)
        if not message:
            print("Сообщений в чатах не найдено. Публикации каналов не проверялись.")
            return 0
        print(f"\nПоследнее сообщение в чатах (не каналах)\n  чат:   {message['chat']}\n"
              f"  от:    {message['from']}\n  время: {message['at']}\n  текст: {message['text']}")
    except (OSError, ValueError, t.TeamsError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
