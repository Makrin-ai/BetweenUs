"""Создать локальные секреты только один раз, без перезаписи старого ключа."""

import os
from pathlib import Path

from cryptography.fernet import Fernet

root = Path(__file__).resolve().parent
if os.name == "posix":
    os.umask(0o077)
try:
    with (root / ".env").open("x", encoding="utf-8") as f:
        f.write(
            (root / ".env.example")
            .read_text(encoding="utf-8")
            .replace("DATA_KEY=", "DATA_KEY=" + Fernet.generate_key().decode())
        )
except FileExistsError:
    print(".env уже существует. Настройки оставлены без изменений.")
else:
    print(
        "Создан .env. Вставь BOT_TOKEN и сохрани резервную копию DATA_KEY в безопасном месте."
    )
