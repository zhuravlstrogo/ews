"""Совместимый импорт для teams.chats."""

import sys

from teams import chats

sys.modules[__name__] = chats
