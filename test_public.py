"""Без реальных аккаунтов и сетевых обращений к Telegram."""

import tempfile
import unittest
from datetime import timedelta
from io import BytesIO
from unittest.mock import AsyncMock

from cryptography.fernet import Fernet
from PIL import Image

from bot import App
from design import frame, qr
from flow import flow
from storage import Account, Card, Gift, Store, due, mark, now


class Public(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.url = "sqlite:///" + tmp.name + "/test.sqlite3"
        self.key = Fernet.generate_key()
        self.db = Store(self.url, self.key)
        self.addCleanup(self.db.engine.dispose)

    def go(self, u, a="", t="", p=""):
        return self.db.run(flow, self.db, "ExampleBot", 99, u, a, t, p)

    def make(self, u=1):
        self.go(u, "new")
        gid = self.go(u, t="Подарок")[0][3][0][1].split(":")[1]
        self.go(u, "length:" + gid + ":2")
        self.go(u, "theme:" + gid + ":1")
        self.go(u, "time:" + gid)
        self.go(u, t="01.01.2025 00:00 Europe/Moscow")
        for i in (1, 2):
            self.go(u, "add:" + gid)
            self.go(u, t="желание" + str(i), p="photo" + str(i))
        return gid

    def invite(self, g):
        link = self.go(1, "link:" + g)[-1][2]
        data = link.split("?start=")[1]
        return self.go(2, t="/start " + data)[0][3][0][1]

    def activate(self):
        g = self.make()
        accept = self.invite(g)
        yes = self.go(2, accept)[0][3][0][1]
        self.go(1, yes)
        return g

    def test_roles(self):
        g = self.make()
        self.make(2)
        for a in ("view", "preview", "edit", "link", "erase", "pause", "open", "pages"):
            self.assertIn("недоступно", self.go(2, f"{a}:{g}:1")[0][2])
        self.assertIn("недоступно", self.go(1, "admin")[0][2])
        self.assertIn("Календарей — 2", self.go(99, "admin")[0][2])

    def test_nonce(self):
        g = self.make()
        old = self.invite(g)
        first = self.go(2, old)[0][3][0][1]
        accept = self.invite(g)
        self.assertIn("недоступно", self.go(2, old)[0][2])
        second = self.go(3, accept)[0][3][0][1]
        self.assertIn("недоступно", self.go(1, first)[0][2])
        self.go(1, second)
        self.assertIn("недоступно", self.go(2, accept)[0][2])
        self.assertIn("недоступно", self.go(2, "view:" + g)[0][2])

    def test_schedule(self):
        g = self.activate()
        t = now().replace(hour=12, minute=0)
        self.go(1, "pause:" + g)
        self.assertFalse(self.db.run(due, t))
        self.go(1, "pause:" + g)
        self.assertEqual(self.db.run(due, t), [(2, g, 1)])
        self.assertFalse(self.db.run(due, t))
        self.assertEqual(self.db.run(due, t + timedelta(minutes=6))[0][2], 1)
        self.db.run(mark, g, 1)
        self.assertIn("недоступно", self.go(2, f"open:{g}:2")[0][2])
        self.assertIn("Пока нет", self.go(2, "archive:" + g)[0][2])
        self.assertEqual(self.go(2, f"open:{g}:1")[0][6], "желание1")
        self.db.run(mark, g, 1, True)
        self.assertEqual(self.go(2, "archive:" + g)[0][3][0][0], "День 1")
        self.assertEqual(self.db.run(due, t + timedelta(days=1)), [(2, g, 2)])
        self.db.run(due, t + timedelta(days=32))
        self.assertIsNone(self.db.run(lambda s: s.get(Card, (g, 1))))

    def test_draft(self):
        g = self.make()
        self.go(1, "edit:" + g + ":2")
        self.assertIn("фото", self.go(1, t="нет фото")[0][2])
        self.db = Store(self.url, self.key)
        self.addCleanup(self.db.engine.dispose)
        self.go(1, t="новое", p="picture")
        self.assertEqual(self.go(1, "preview:" + g + ":2")[0][6], "новое")
        self.assertNotIn("новое", self.db.run(lambda s: s.get(Card, (g, 2)).caption))

    def test_wipe(self):
        g = self.activate()
        self.go(2, "wipe")
        self.assertIsNone(self.db.run(lambda s: s.get(Account, 2)))
        self.assertIsNone(self.db.run(lambda s: s.get(Gift, g)))

    def test_media(self):
        buf = BytesIO()
        Image.new("RGB", (1600, 800)).save(buf, "JPEG")
        for i in range(8):
            Image.open(BytesIO(frame(buf.getvalue(), i, 1, 30))).verify()
        self.assertTrue(qr("https://t.me/ExampleBot").startswith(b"\x89PNG"))

    def test_delivery(self):
        import asyncio

        g = self.activate()
        bot = AsyncMock()
        img = BytesIO()
        Image.new("RGB", (450, 320)).save(img, "PNG")
        bot.download.return_value = img
        app = App(bot, self.db, "ExampleBot", 99)
        asyncio.run(app.tick())
        self.assertEqual(bot.send_message.call_args.args[0], 2)
        asyncio.run(app.send(self.go(2, "open:" + g + ":1")[0]))
        self.assertEqual(bot.send_photo.call_args.kwargs["caption"], "желание1")
        self.assertTrue(self.db.run(lambda s: s.get(Card, (g, 1)).opened))

    def test_binding(self):
        self.db.bind_bot(12)
        self.db.bind_bot(12)
        with self.assertRaises(ValueError):
            self.db.bind_bot(13)

    def test_dispatcher(self):
        import asyncio

        from aiogram import Bot
        from aiogram.types import Update

        async def check():
            bot = Bot("222:offline")
            bot.session = AsyncMock(return_value=True)
            dp = App(bot, self.db, "ExampleBot", 99).dispatcher()
            u = {"id": 33, "is_bot": False, "first_name": "Анна"}
            m = {
                "message_id": 1,
                "date": 1700000000,
                "from": u,
                "chat": {"id": 33, "type": "private"},
                "text": "/start",
            }
            await dp.feed_update(
                bot, Update.model_validate({"update_id": 1, "message": m})
            )
            self.assertEqual(
                bot.session.call_args.args[1]
                .reply_markup.inline_keyboard[0][0]
                .callback_data,
                "new",
            )
            q = {
                "id": "1",
                "from": u,
                "message": m,
                "chat_instance": "123",
                "data": "new",
            }
            await dp.feed_update(
                bot, Update.model_validate({"update_id": 2, "callback_query": q})
            )
            self.assertIn("назовём", bot.session.call_args.args[1].text)

        asyncio.run(check())
