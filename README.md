# Outlook и Microsoft Teams

Установите зависимости из `requirements.txt` и скопируйте `.env.example` в локальный `.env`.
Заполните настройки используемого модуля. Например, для Outlook нужны сервер,
логин, пароль и адрес ящика.

| Задача | Команда |
| --- | --- |
| Проверить подключение к Outlook | `python3 -m outlook.check` |
| Найти встречу и приглашённых в календаре Outlook | `python3 -m outlook.meeting --help` |
| Отправить письмо через Outlook | `python3 -m outlook.send_mail --help` |
| Получить сообщения из чатов Teams | `python3 -m teams.check --help` |
| Получить участников чата встречи Teams на macOS | `python3 -m teams.participants --help` |

Подключение Outlook находится в `outlook/connection.py`. Для Teams см. [чтение чатов](TEAMS.md)
и [сбор участников чата встречи](TEAMS_MEETING_PARTICIPANTS.md). Прежние команды
`ews_check.py`, `ews_meeting.py`, `send_ews_mail.py` и `teams_check.py` работают из корня
репозитория.

Локальные выгрузки сохраняйте в `exports/`. Этот каталог, `.env` и кэш токенов Teams
исключены из Git. В `.env.example` используйте только пустые значения и общие настройки.
