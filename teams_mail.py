#!/usr/bin/env python3
"""
Модуль работы с Microsoft Teams через Microsoft Graph (вход Device Code, MSAL).
Без собственного Client ID используйте teams_check.py --backend powershell.

Содержит:
    TeamsConfig        - настройки из .env (TEAMS_TENANT_ID, TEAMS_CLIENT_ID, TEAMS_SCOPES)
    get_token()        - токен: из кэша или через вход по коду в браузере (с MFA)
    graph_get/post()   - обёртки над Graph с разбором ошибок
    list_chats()       - чаты пользователя
    last_message()     - последнее сообщение (по всем чатам или в одном)
    send_chat_message()- отправка сообщения в чат

Пароль не хранится: после входа токен лежит в .teams_token_cache.json (в .gitignore).
CLI: teams_check.py
"""

import html
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from itertools import islice
from urllib.parse import quote, urlsplit

from ews_mail import load_env  # тот же .env, что и у почты

GRAPH = "https://graph.microsoft.com/v1.0"
DEFAULT_SCOPES = ["User.Read", "Chat.Read"]
CACHE_FILE = ".teams_token_cache.json"


@dataclass
class TeamsConfig:
    tenant: str
    client_id: str
    scopes: list

    @classmethod
    def from_env(cls):
        scopes = [s.strip() for s in os.environ.get("TEAMS_SCOPES", "").split(",") if s.strip()]
        return cls(
            tenant=os.environ.get("TEAMS_TENANT_ID") or "organizations",
            client_id=os.environ.get("TEAMS_CLIENT_ID", ""),
            scopes=scopes or DEFAULT_SCOPES,
        )

    def validate(self):
        if not self.client_id:
            raise ValueError("Для MSAL нужен TEAMS_CLIENT_ID. Без собственного Client ID: teams_check.py --backend powershell")


class TeamsError(RuntimeError):
    pass


def get_token(cfg, cache_file=CACHE_FILE, interactive=True, out=sys.stderr):
    """Возвращает access token. Сначала из кэша, иначе вход по коду (device code flow)."""
    import msal

    cache = msal.SerializableTokenCache()
    if os.path.exists(cache_file):
        with open(cache_file, "r", encoding="utf-8") as fh:
            cache.deserialize(fh.read())
    app = msal.PublicClientApplication(
        cfg.client_id, authority=f"https://login.microsoftonline.com/{cfg.tenant}", token_cache=cache)

    result = None
    accounts = app.get_accounts()
    if accounts:
        result = app.acquire_token_silent(cfg.scopes, account=accounts[0])
    if not result:
        if not interactive:
            raise TeamsError("Нет сохранённого входа. Запусти teams_check.py интерактивно.")
        flow = app.initiate_device_flow(scopes=cfg.scopes)
        if "user_code" not in flow:
            raise TeamsError(diagnose(flow))
        print(flow["message"], file=out, flush=True)
        result = app.acquire_token_by_device_flow(flow)
    if cache.has_state_changed:
        fd = os.open(cache_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(cache.serialize())
    if "access_token" not in result:
        raise TeamsError(diagnose(result))
    return result["access_token"]


def diagnose(res):
    """Человекочитаемый разбор ошибки Entra ID / Graph."""
    err = res.get("error", "") if isinstance(res, dict) else str(res)
    desc = (res.get("error_description", "") if isinstance(res, dict) else "")
    code = re.search(r"AADSTS\d+", desc)
    code = code.group(0) if code else ""
    hints = {
        "AADSTS50034": "учётка не найдена в указанном тенанте: проверь UPN и выбранную организацию; это не проверка лицензии Teams",
        "AADSTS500022": "доступ к тенанту ограничен (tenant restrictions); ошибка не доказывает отсутствие учётки или необходимость другого Client ID",
        "AADSTS65001": "пользователь или администратор ещё не дал согласие; выполни интерактивный вход, если политика организации это разрешает",
        "AADSTS700016": "Client ID не найден в тенанте: проверь TEAMS_CLIENT_ID",
        "AADSTS7000218": "в приложении не включён public client flow (Allow public client flows = Yes)",
        "AADSTS53003": "доступ заблокирован политикой условного доступа",
        "AADSTS90002": "тенант не найден: проверь TEAMS_TENANT_ID",
        "AADSTS50076": "нужна MFA",
        "AADSTS90009": "приложение запрашивает токен для самого себя с неверным идентификатором ресурса",
    }
    return f"{err} {code}: {hints.get(code, desc[:300])}".strip()


def _request(method, token, path, **kw):
    import requests

    url = GRAPH + path if path.startswith("/") and not path.startswith("//") else path
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "graph.microsoft.com"
            or not parsed.path.startswith("/v1.0/")):
        raise TeamsError("Недопустимый URL Microsoft Graph: токен не отправлен")
    r = requests.request(method, url, headers={"Authorization": f"Bearer {token}"},
                         timeout=30, allow_redirects=False, **kw)
    if 300 <= r.status_code < 400:
        raise TeamsError("Microsoft Graph вернул перенаправление: токен не пересылается")
    if r.status_code == 401:
        raise TeamsError("401: токен недействителен/просрочен, удали .teams_token_cache.json и войди заново")
    if r.status_code == 403:
        raise TeamsError("403: не хватает разрешений (scope) или запрещено политикой тенанта: "
                         + r.text[:200])
    if r.status_code == 429:
        raise TeamsError("429: throttling, повтори позже")
    if not r.ok:
        raise TeamsError(f"{r.status_code}: {r.text[:300]}")
    return r.json() if r.content else {}


def graph_get(token, path, **params):
    return _request("GET", token, path, params=params or None)


def graph_post(token, path, payload):
    return _request("POST", token, path, json=payload)


def me(token):
    return graph_get(token, "/me")


def iter_graph_collection(token, path, **params):
    """Читает все страницы Graph; параметры nextLink уже содержатся в URL."""
    while path:
        data = graph_get(token, path, **params)
        yield from data.get("value", [])
        path = data.get("@odata.nextLink")
        params = {}


def iter_chats(token):
    return iter_graph_collection(token, "/me/chats", **{
        "$expand": "lastMessagePreview", "$top": 50,
        "$orderby": "lastMessagePreview/createdDateTime desc",
    })


def list_chats(token, top=50):
    """До top чатов, отсортированных сервером по последнему событию."""
    if top < 1:
        raise ValueError("top должен быть положительным")
    return list(islice(iter_chats(token), top))


def html_to_text(s):
    s = re.sub(r"<br\s*/?>|</p>|</div>", "\n", s or "")
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def message_text(msg):
    body = msg.get("body") or {}
    text = body.get("content", "")
    return html_to_text(text) if body.get("contentType") == "html" else text.strip()


def _sender(msg):
    u = ((msg.get("from") or {}).get("user")) or {}
    return u.get("displayName") or "система/бот"


def chat_title(chat, my_id=None, token=None):
    if chat.get("topic"):
        return chat["topic"]
    if token:
        try:
            chat_id = quote(chat['id'], safe="")
            members = iter_graph_collection(token, f"/chats/{chat_id}/members")
            names = [m.get("displayName") for m in members if m.get("userId") != my_id]
            if names:
                return ", ".join(n for n in names if n)
        except TeamsError:
            pass
    return f"({chat.get('chatType', 'chat')})"


def last_message(token, chat_id=None):
    """Самое новое по дате создания сообщение среди доступных чатов (не каналов).

    Проверяет все страницы чатов; пропускает удалённые и системные сообщения.
    Стандартная сортировка Graph по дате изменения для этой задачи не подходит.
    """
    my = me(token)
    chats = [graph_get(token, f"/chats/{quote(chat_id, safe='')}")] if chat_id else iter_chats(token)
    best = None
    best_at = None
    for chat in chats:
        encoded_id = quote(chat['id'], safe="")
        messages = iter_graph_collection(token, f"/chats/{encoded_id}/messages", **{
            "$top": 50, "$orderby": "createdDateTime desc",
        })
        for message in messages:
            if message.get("messageType") != "message" or message.get("deletedDateTime"):
                continue
            created_at = datetime.fromisoformat(message["createdDateTime"].replace("Z", "+00:00"))
            if best_at is None or created_at > best_at:
                best = {"chat": chat, "msg": message}
                best_at = created_at
            break
    if not best:
        return None
    return {
        "chat": chat_title(best["chat"], my.get("id"), token),
        "from": _sender(best["msg"]),
        "at": best["msg"]["createdDateTime"],
        "text": message_text(best["msg"]),
        "me": my.get("userPrincipalName"),
    }


def send_chat_message(token, chat_id, text):
    return graph_post(token, f"/chats/{quote(chat_id, safe='')}/messages",
                      {"body": {"content": text}})
