#!/usr/bin/env python3
"""Совместимая точка входа для outlook.send_mail."""

import sys

from outlook.send_mail import main


if __name__ == "__main__":
    sys.exit(main())
