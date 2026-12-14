"""Совместимый импорт для outlook.connection."""

import sys

from outlook import connection

sys.modules[__name__] = connection
