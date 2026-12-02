#!/usr/bin/env python3
"""
Модуль работы с корпоративной почтой Exchange через EWS (HTTPS, порт 443).
Работает из любой сети, в отличие от SMTP (порт 587 закрыт снаружи).

Содержит:
    load_env()        - чтение .env без внешних зависимостей
    EwsConfig         - настройки из .env (EWS_* с запасным вариантом SMTP_*)
    connect()         - создание Account (вход)
    diagnose()        - человекочитаемый разбор ошибки входа
    send_test_mail()  - письмо себе через send_and_save() и проверка папок

CLI: ews_check.py
"""

import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime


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


def _split(value):
    return [x.strip() for x in (value or "").split(",") if x.strip()]


@dataclass
class EwsConfig:
    server: str
    user: str
    password: str
    emails: list = field(default_factory=list)  # кандидаты основного SMTP-адреса
    auth: str = "NTLM"  # NTLM | BASIC

    @classmethod
    def from_env(cls):
        # EWS_* приоритетнее; если не заданы, берём данные SMTP из того же .env
        emails = _split(os.environ.get("EWS_EMAIL")) or _split(os.environ.get("FROM_EMAIL"))
        return cls(
            server=os.environ.get("EWS_SERVER") or os.environ.get("SMTP_HOST") or "exchange.example.invalid",
            user=os.environ.get("EWS_USER") or os.environ.get("SMTP_USER", ""),
            password=os.environ.get("EWS_PASSWORD") or os.environ.get("SMTP_PASSWORD", ""),
            emails=emails,
            auth=(os.environ.get("EWS_AUTH") or "NTLM").upper(),
        )

    def validate(self):
        missing = [n for n, v in (("EWS_USER", self.user), ("EWS_PASSWORD", self.password),
                                  ("EWS_EMAIL/FROM_EMAIL", self.emails)) if not v]
        if missing:
            raise ValueError("Не заполнено в .env: " + ", ".join(missing))


def login_variants(user, domain="example.invalid"):
    """Допустимые написания логина: ДОМЕН\\Логин, Логин@ДОМЕН и просто Логин."""
    if "\\" in user:
        domain, _, name = user.partition("\\")
    elif "@" in user:
        name, _, domain = user.partition("@")
    else:
        name = user
    return [f"{domain}\\{name}", f"{name}@{domain}", name]


def connect(cfg, email=None, user=None, auth=None):
    """Создаёт Account для EWS. Сетевой запрос случится при первом обращении к ящику."""
    from exchangelib import Account, Configuration, Credentials, DELEGATE
    from exchangelib.transport import BASIC, NTLM

    auth_type = {"NTLM": NTLM, "BASIC": BASIC}[(auth or cfg.auth).upper()]
    config = Configuration(
        server=cfg.server,
        credentials=Credentials(user or cfg.user, cfg.password),
        auth_type=auth_type,
    )
    return Account(
        primary_smtp_address=email or cfg.emails[0],
        config=config,
        autodiscover=False,  # сервер известен, autodiscover не нужен
        access_type=DELEGATE,
    )


def diagnose(exc):
    """Короткое объяснение ошибки входа и что делать дальше."""
    from exchangelib import errors

    name = type(exc).__name__
    text = str(exc)
    low = text.lower()

    if isinstance(exc, errors.UnauthorizedError) or "401" in low or "unauthorized" in low:
        return (f"{name}: сервер отклонил логин/пароль (401). Проверь формат логина "
                "(example.invalid\\Логин или Логин@example.invalid), пароль и тип авторизации NTLM/BASIC. "
                "Не перебирай много раз подряд: возможна блокировка учётной записи.")
    if isinstance(exc, errors.ErrorAccessDenied) or "403" in low or "forbidden" in low:
        return (f"{name}: пароль верный, но доступ к EWS запрещён (403/ErrorAccessDenied). "
                "Скорее всего EWS отключён для учётной записи: попроси ИТ включить или "
                "используй запасной вариант ActiveSync.")
    if isinstance(exc, errors.ErrorNonExistentMailbox) or "nonexistentmailbox" in low:
        return f"{name}: вход прошёл, но ящика с таким адресом нет. Попробуй другой адрес в EWS_EMAIL."
    if isinstance(exc, errors.ErrorImpersonateUserDenied):
        return f"{name}: вход прошёл, но адрес ящика не совпадает с логином. Попробуй другой адрес в EWS_EMAIL."
    if "locked" in low or "disabled" in low or "expired" in low:
        return f"{name}: похоже, учётная запись заблокирована/отключена или пароль просрочен. Обратись в ИТ."
    if isinstance(exc, errors.ErrorServerBusy):
        return f"{name}: сервер просит подождать (throttling). Повтори позже."
    if isinstance(exc, errors.TransportError) or "timed out" in low or "connection" in low:
        return f"{name}: нет соединения с {text[:120]}. Проверь интернет/VPN и адрес сервера."
    if "certificate" in low or "ssl" in low:
        return f"{name}: проблема с сертификатом: {text[:200]}"
    return f"{name}: {text[:300]}"


def try_login(cfg, email=None, user=None, auth=None):
    """Проверяет вход, читая число писем во «Входящих». Возвращает (inbox_count, account)."""
    account = connect(cfg, email=email, user=user, auth=auth)
    return account.inbox.total_count, account


def send_test_mail(account, wait=30):
    """Отправляет письмо себе через send_and_save() и ищет его в «Входящих» и «Отправленных».
    Возвращает словарь с результатами."""
    from exchangelib import Mailbox, Message

    marker = uuid.uuid4().hex[:8]
    subject = f"EWS test {datetime.now():%Y-%m-%d %H:%M:%S} [{marker}]"
    me = account.primary_smtp_address
    msg = Message(
        account=account,
        subject=subject,
        body="Тестовое письмо от ews_check.py. Можно удалить.",
        to_recipients=[Mailbox(email_address=me)],
    )
    msg.send_and_save()

    result = {"to": me, "subject": subject, "sent_folder": False, "inbox": False, "bounce": None}
    deadline = time.time() + wait
    while time.time() < deadline:
        if not result["sent_folder"]:
            result["sent_folder"] = account.sent.filter(subject=subject).exists()
        # точное совпадение темы: отчёт о недоставке тоже содержит метку, но тема у него другая
        if not result["inbox"]:
            result["inbox"] = account.inbox.filter(subject=subject).exists()
        if result["bounce"] is None:
            for item in account.inbox.filter(subject__contains=marker).exclude(subject=subject)[:1]:
                result["bounce"] = item.subject
        if result["bounce"] or (result["sent_folder"] and result["inbox"]):
            break
        time.sleep(3)
    return result
