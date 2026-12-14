#!/usr/bin/env python3
"""
Отправка одного письма через EWS (HTTPS:443, работает из любой сети).

    python send_ews_mail.py --to user@example.invalid --subject "Тема" --body "Текст"
    python send_ews_mail.py --to user@example.invalid,other@example.invalid --subject "Тема" --body "<p>HTML</p>" --html
    python send_ews_mail.py --to user@example.invalid --subject "Тема" --body "Текст" --dry-run

Настройки берутся из .env (см. ews_mail.py). Пароль нигде не выводится.
"""

import argparse
import sys

from . import connection as ews


def main():
    p = argparse.ArgumentParser(description="Отправка письма через Exchange EWS")
    p.add_argument("--to", required=True, help="получатель(и) через запятую")
    p.add_argument("--subject", required=True)
    p.add_argument("--body", required=True)
    p.add_argument("--html", action="store_true", help="трактовать текст как HTML")
    p.add_argument("--dry-run", action="store_true", help="ничего не отправлять")
    p.add_argument("--env", default=".env")
    args = p.parse_args()

    ews.load_env(args.env)
    cfg = ews.EwsConfig.from_env()
    try:
        cfg.validate()
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2

    recipients = [x.strip() for x in args.to.split(",") if x.strip()]
    if args.dry_run:
        print(f"[DRY-RUN] -> {recipients} | тема: {args.subject!r} | текст: {args.body[:60]!r}")
        return 0

    from exchangelib import HTMLBody, Mailbox, Message

    try:
        account = ews.connect(cfg)
        msg = Message(
            account=account,
            subject=args.subject,
            body=HTMLBody(args.body) if args.html else args.body,
            to_recipients=[Mailbox(email_address=r) for r in recipients],
        )
        msg.send_and_save()
    except Exception as exc:  # noqa: BLE001
        print("Ошибка отправки: " + ews.diagnose(exc), file=sys.stderr)
        return 1
    print(f"Отправлено -> {', '.join(recipients)} | от: {account.primary_smtp_address} | тема: {args.subject!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
