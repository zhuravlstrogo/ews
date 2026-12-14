#!/usr/bin/env python3
"""
Поиск встречи в календаре Exchange (EWS) и список её участников. Только чтение.

    python3 ews_meeting.py --date 2026-01-15 --start 11:00 --end 12:00
    python3 ews_meeting.py --date 2026-01-15 --start 11:00 --end 12:00 --tz Europe/Moscow --env /path/.env

Настройки из .env (как у ews_check.py). Пароль не выводится.
"""

import argparse
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from . import connection as ews


def person(mb):
    if mb is None:
        return "?"
    name = getattr(mb, "name", None)
    addr = getattr(mb, "email_address", None)
    return f"{name} <{addr}>" if name and addr else (name or addr or "?")


def main():
    p = argparse.ArgumentParser(description="Встреча в календаре Exchange и её участники")
    p.add_argument("--env", default=".env")
    p.add_argument("--date", required=True, help="YYYY-MM-DD")
    p.add_argument("--start", required=True, help="HH:MM")
    p.add_argument("--end", required=True, help="HH:MM")
    p.add_argument("--tz", default="Europe/Moscow")
    p.add_argument("--email", help="адрес ящика (по умолчанию первый из EWS_EMAIL/FROM_EMAIL)")
    p.add_argument("--try-variants", action="store_true", help="перебрать адреса из EWS_EMAIL/FROM_EMAIL")
    args = p.parse_args()

    ews.load_env(args.env)
    cfg = ews.EwsConfig.from_env()
    try:
        cfg.validate()
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2

    from exchangelib import EWSDateTime, EWSTimeZone

    tz = ZoneInfo(args.tz)
    day = datetime.strptime(args.date, "%Y-%m-%d").date()
    t0 = datetime.strptime(args.start, "%H:%M").time()
    t1 = datetime.strptime(args.end, "%H:%M").time()
    want_start = datetime.combine(day, t0, tzinfo=tz)
    want_end = datetime.combine(day, t1, tzinfo=tz)

    emails = [args.email] if args.email else (cfg.emails if args.try_variants else cfg.emails[:1])
    account = None
    for email in emails:
        try:
            account = ews.connect(cfg, email=email)
            account.calendar.total_count  # первый сетевой запрос
            break
        except Exception as exc:  # noqa: BLE001
            print(f"ящик {email}: {ews.diagnose(exc)}", file=sys.stderr)
            account = None
    if account is None:
        return 1
    print(f"Ящик: {account.primary_smtp_address} | окно: {want_start:%Y-%m-%d %H:%M} – {want_end:%H:%M} ({args.tz})")

    ews_tz = EWSTimeZone.from_timezone(tz) if hasattr(EWSTimeZone, "from_timezone") else EWSTimeZone(args.tz)
    # Окно шире нужного, чтобы поймать пересекающиеся встречи; точное время сверяем ниже.
    view_start = EWSDateTime.from_datetime(datetime.combine(day, datetime.min.time(), tzinfo=tz))
    view_end = EWSDateTime.from_datetime(datetime.combine(day, datetime.max.time().replace(microsecond=0), tzinfo=tz))
    items = list(account.calendar.view(start=view_start, end=view_end).only(
        "subject", "start", "end", "organizer", "required_attendees", "optional_attendees",
        "location", "is_cancelled", "item_class", "legacy_free_busy_status"))

    print(f"Событий в этот день: {len(items)}")
    exact, overlap = [], []
    for it in items:
        s = it.start.astimezone(tz)
        e = it.end.astimezone(tz)
        row = (s, e, it)
        if s == want_start and e == want_end:
            exact.append(row)
        elif s < want_end and e > want_start:
            overlap.append(row)

    def show(rows, title):
        if not rows:
            return
        print(f"\n== {title} ==")
        for s, e, it in rows:
            print(f"\nТема:       {it.subject}")
            print(f"Время:      {s:%H:%M}–{e:%H:%M} ({args.tz})" + ("  [ОТМЕНЕНА]" if it.is_cancelled else ""))
            print(f"Организатор: {person(it.organizer)}")
            if it.location:
                print(f"Место:      {it.location}")
            req = it.required_attendees or []
            opt = it.optional_attendees or []
            print(f"Обязательные ({len(req)}):")
            for a in req:
                print(f"  - {person(a.mailbox)} | ответ: {a.response_type}")
            print(f"Необязательные ({len(opt)}):")
            for a in opt:
                print(f"  - {person(a.mailbox)} | ответ: {a.response_type}")

    show(exact, "Точное совпадение по времени")
    show(overlap, "Пересекаются с этим временем")
    if not exact and not overlap:
        print("\nВ календаре Exchange встреч в это время не найдено.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
