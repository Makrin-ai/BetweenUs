"""Запуск Telegram-бота. Один экземпляр на токен и базу."""

import asyncio
import logging
import os
import time
from collections import deque
from contextlib import suppress
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.fsm.storage.memory import SimpleEventIsolation
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    ErrorEvent,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from cryptography.fernet import InvalidToken
from dotenv import load_dotenv

from design import frame, qr
from flow import flow
from storage import Card, Gift, Store, allowed, due, mark, now

ROOT = Path(__file__).resolve().parent
log = logging.getLogger("betweenus")


def markup(keys):
    if not keys:
        return None
    rows = []
    for label, code in keys:
        button = InlineKeyboardButton(text=label, callback_data=code)
        if (
            label.startswith("День ")
            and rows
            and len(rows[-1]) < 3
            and rows[-1][0].text.startswith("День ")
        ):
            rows[-1].append(button)
        else:
            rows.append([button])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def still_due(s, uid, gid, n):
    if not allowed(s, uid, gid, n):
        return False
    g = s.get(Gift, gid)
    c = s.get(Card, (gid, n))
    return not g.paused and g.sent == n and not c.notified


class App:
    def __init__(self, bot, db, username, admin):
        self.bot, self.db, self.username, self.admin = bot, db, username, admin
        self.hits = {}
        self.images = asyncio.Semaphore(3)

    async def run(self, fn, *args):
        return await asyncio.to_thread(self.db.run, fn, *args)

    async def send(self, item):
        kind, uid, *data = item
        if kind == "msg":
            body, keys = data
            await self.bot.send_message(
                uid,
                body,
                reply_markup=markup(keys),
                link_preview_options={"is_disabled": True},
            )
        elif kind == "qr":
            png = await asyncio.to_thread(qr, data[0])
            await self.bot.send_photo(
                uid, BufferedInputFile(png, filename="invite.png")
            )
        else:
            gid, n, preview, file_id, caption, theme, days, keys = data
            async with self.images:
                source = await self.bot.download(file_id)
                jpg = await asyncio.to_thread(frame, source.getvalue(), theme, n, days)
                if not await self.run(allowed, uid, gid, n, preview):
                    return
                await self.bot.send_photo(
                    uid,
                    BufferedInputFile(jpg, filename="gift.jpg"),
                    caption=caption,
                    protect_content=True,
                    reply_markup=markup(keys),
                )
                if not preview:
                    await self.run(mark, gid, n, True)

    async def process(self, person, action="", text="", photo="", mid=0):
        uid = person.id
        stamp = time.monotonic()
        q = self.hits.setdefault(uid, deque())
        while q and q[0] < stamp - 10:
            q.popleft()
        if len(q) >= 12:
            return
        q.append(stamp)
        items = await self.run(
            flow,
            self.db,
            self.username,
            self.admin,
            uid,
            action,
            text,
            photo,
            mid,
            "@" + person.username if person.username else "Без username",
        )
        for item in items:
            try:
                await self.send(item)
            except (TelegramAPIError, OSError, ValueError) as exc:
                log.warning("Ошибка отправки %s", type(exc).__name__)
                if item[1] == uid:
                    with suppress(TelegramAPIError):
                        await self.bot.send_message(
                            uid,
                            "Не удалось доставить сообщение. Открой /start и попробуй снова.",
                        )

    async def tick(self):
        stamp = time.monotonic()
        self.hits = {k: v for k, v in self.hits.items() if v and v[-1] > stamp - 60}
        jobs = await self.run(due, now())
        for uid, gid, n in jobs:
            if not await self.run(still_due, uid, gid, n):
                continue
            try:
                await self.bot.send_message(
                    uid,
                    "Новый день — новая открытка! ✨",
                    reply_markup=markup([("🎁 Открыть", f"open:{gid}:{n}")]),
                    protect_content=True,
                )
                await self.run(mark, gid, n)
            except TelegramRetryAfter as exc:
                await asyncio.sleep(exc.retry_after)
            except TelegramAPIError as exc:
                log.warning("Уведомление: %s", type(exc).__name__)
            await asyncio.sleep(0.06)

    def dispatcher(self):
        dp = Dispatcher(events_isolation=SimpleEventIsolation())

        @dp.message(F.chat.type == "private")
        async def message(m: Message):
            if not m.from_user or m.chat.id != m.from_user.id:
                return
            if m.media_group_id:
                await m.answer("Пришли одно фото с подписью, без альбома.")
                return
            await self.process(
                m.from_user,
                text=m.caption if m.photo and m.caption else m.text or "",
                photo=m.photo[-1].file_id if m.photo else "",
                mid=m.message_id,
            )

        @dp.callback_query()
        async def callback(q: CallbackQuery):
            with suppress(TelegramAPIError):
                await q.answer()
            if (
                isinstance(q.message, Message)
                and q.message.chat.type == "private"
                and q.message.chat.id == q.from_user.id
                and q.data
            ):
                await self.process(q.from_user, action=q.data)

        @dp.error()
        async def error(event: ErrorEvent):
            log.error("Ошибка обработки %s", type(event.exception).__name__)
            msg = event.update.message or (
                event.update.callback_query and event.update.callback_query.message
            )
            if isinstance(msg, Message) and msg.chat.type == "private":
                with suppress(TelegramAPIError):
                    await msg.answer("Не удалось обработать действие. Попробуй /start.")

        return dp


async def main():
    os.chdir(ROOT)
    if os.name == "posix":
        os.umask(0o077)
    load_dotenv(ROOT / ".env", interpolate=False)
    token = os.getenv("BOT_TOKEN", "").strip()
    key = os.getenv("DATA_KEY", "").strip()
    if not key or not token:
        raise SystemExit("Выполни python setup_bot.py и укажи BOT_TOKEN в .env")
    admin = int(os.getenv("ADMIN_ID") or 0)
    Path("data").mkdir(exist_ok=True)
    db = Store(os.getenv("DATABASE_URL") or "sqlite:///data/public.sqlite3", key)
    async with Bot(token) as bot:
        me = await bot.get_me()
        try:
            db.bind_bot(me.id)
        except (ValueError, InvalidToken):
            raise SystemExit(
                "Проверьте DATA_KEY и токен. База связана с другим ключом или ботом."
            ) from None
        app = App(bot, db, me.username, admin)
        scheduler = AsyncIOScheduler(timezone="UTC")
        scheduler.add_job(
            app.tick,
            "cron",
            second=0,
            next_run_time=now(),
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )
        scheduler.start()
        print(f"Бот запущен: https://t.me/{me.username}", flush=True)
        try:
            await app.dispatcher().start_polling(
                bot,
                close_bot_session=False,
                allowed_updates=["message", "callback_query"],
            )
        finally:
            scheduler.shutdown(wait=False)


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except Exception as exc:  # noqa: BLE001 — не выводим секреты из текста ошибки
        raise SystemExit(
            f"Ошибка запуска ({type(exc).__name__}). Проверь .env, сеть и базу."
        ) from None
