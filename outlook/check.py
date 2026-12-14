#!/usr/bin/env python3
"""
Проверка доступа к Exchange через EWS (HTTPS, порт 443).

    python3 ews_check.py                       # вход и число писем во «Входящих», без отправки
    python3 ews_check.py --email user@example.invalid        # проверить конкретный адрес ящика
    python3 ews_check.py --try-variants        # перебрать адреса из EWS_EMAIL (не логины!)
    python3 ews_check.py --auth BASIC          # NTLM (по умолчанию) или BASIC
    python3 ews_check.py --user 'name@example.invalid'  # другой формат логина
    python3 ews_check.py --send                # + письмо себе через send_and_save()

Настройки берутся из .env: EWS_SERVER, EWS_USER, EWS_PASSWORD, EWS_EMAIL
(если EWS_* нет, используются SMTP_HOST/SMTP_USER/SMTP_PASSWORD и FROM_EMAIL).
Пароль нигде не выводится.
"""

import argparse
import sys

from . import connection as ews


def main():
    p = argparse.ArgumentParser(description="Проверка входа в Exchange через EWS")
    p.add_argument("--env", default=".env")
    p.add_argument("--email", help="адрес ящика (по умолчанию первый из EWS_EMAIL/FROM_EMAIL)")
    p.add_argument("--user", help="логин (по умолчанию EWS_USER/SMTP_USER)")
    p.add_argument("--auth", choices=["NTLM", "BASIC"], help="тип авторизации")
    p.add_argument("--try-variants", action="store_true",
                   help="если адрес ящика не подошёл, попробовать остальные из EWS_EMAIL")
    p.add_argument("--send", action="store_true", help="после входа отправить тестовое письмо себе")
    args = p.parse_args()

    ews.load_env(args.env)
    cfg = ews.EwsConfig.from_env()
    if args.user:
        cfg.user = args.user
    try:
        cfg.validate()
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2

    emails = [args.email] if args.email else (cfg.emails if args.try_variants else cfg.emails[:1])
    print(f"Сервер: {cfg.server} | логин: {cfg.user} | авторизация: {args.auth or cfg.auth}")

    account = None
    for email in emails:
        print(f"-> ящик {email} ... ", end="", flush=True)
        try:
            count, account = ews.try_login(cfg, email=email, auth=args.auth)
        except Exception as exc:  # noqa: BLE001
            print("ошибка")
            print("   " + ews.diagnose(exc))
            # при неверном пароле другие адреса не помогут и только рискуют блокировкой
            if type(exc).__name__ in ("UnauthorizedError",) or "401" in str(exc):
                break
            continue
        print(f"OK, писем во «Входящих»: {count}")
        break

    if account is None:
        print("\nВход не выполнен.", file=sys.stderr)
        return 1

    if args.send:
        print(f"\nОтправляю тестовое письмо себе ({account.primary_smtp_address}) ...")
        try:
            r = ews.send_test_mail(account)
        except Exception as exc:  # noqa: BLE001
            print("Ошибка отправки: " + ews.diagnose(exc), file=sys.stderr)
            return 1
        print(f"Тема: {r['subject']}")
        print(f"«Отправленные»: {'есть' if r['sent_folder'] else 'НЕ найдено'}")
        print(f"«Входящие»:     {'есть' if r['inbox'] else 'НЕ найдено за 30 с'}")
        if r["bounce"]:
            print(f"ВНИМАНИЕ: пришёл отчёт о недоставке: {r['bounce']!r}")
        return 0 if (r["sent_folder"] and r["inbox"] and not r["bounce"]) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
