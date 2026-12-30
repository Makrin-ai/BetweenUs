"""Постоянные данные. Один процесс, короткие транзакции без вызовов Telegram."""

import secrets
from datetime import UTC, datetime, timedelta
from threading import Lock
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    Integer,
    String,
    Text,
    create_engine,
    delete,
    or_,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Session


def now():
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Identity(Base):
    __tablename__ = "service_identity"
    id = Column(Integer, primary_key=True)
    check_value = Column(Text)


class Account(Base):
    __tablename__ = "accounts"
    id = Column(BigInteger, primary_key=True, autoincrement=False)
    step = Column(String(200), default="")
    last = Column(BigInteger, default=0)
    created = Column(BigInteger)
    count = Column(Integer, default=0)


class Gift(Base):
    __tablename__ = "gifts"
    id = Column(String(16), primary_key=True, default=lambda: secrets.token_hex(6))
    owner = Column(BigInteger, index=True)
    guest = Column(BigInteger, index=True)
    name = Column(Text)
    days = Column(Integer, default=30)
    theme = Column(Integer, default=0)
    start = Column(Date)
    clock = Column(String(5), default="09:00")
    zone = Column(String(64), default="Europe/Moscow")
    keep = Column(Integer, default=30)
    token = Column(String(64), unique=True)
    applicant = Column(BigInteger)
    nonce = Column(String(12))
    paused = Column(Boolean, default=False)
    sent = Column(Integer, default=0)
    last_date = Column(Date)
    expires = Column(BigInteger, index=True)


class Card(Base):
    __tablename__ = "cards"
    gid = Column(String(16), primary_key=True)
    day = Column(Integer, primary_key=True)
    photo = Column(Text)
    caption = Column(Text)
    opened = Column(Boolean, default=False)
    notified = Column(Boolean, default=False)
    retry = Column(BigInteger, default=0)


def erase(s, g):
    s.execute(delete(Card).where(Card.gid == g.id))
    s.delete(g)


def expire(s, g, dt):
    if g.expires and g.expires <= dt.timestamp():
        erase(s, g)
        return True
    return False


def due(s, dt):
    # После простоя открываем максимум один следующий день. Повторяем только уведомление.
    jobs = []
    for g in s.scalars(
        select(Gift).where(
            or_(Gift.expires <= int(dt.timestamp()), Gift.guest.is_not(None))
        )
    ):
        if expire(s, g, dt) or g.paused or not g.guest:
            continue
        local = dt.astimezone(ZoneInfo(g.zone))
        if (
            g.sent < g.days
            and local.date() >= g.start
            and local.strftime("%H:%M") >= g.clock
            and (not g.last_date or local.date() > g.last_date)
        ):
            g.sent += 1
            g.last_date = local.date()
            if g.sent == g.days:
                g.expires = int((dt + timedelta(days=g.keep)).timestamp())
        if g.sent:
            card = s.get(Card, (g.id, g.sent))
            if not card.notified and not card.opened and card.retry <= dt.timestamp():
                card.retry = int(dt.timestamp()) + 300
                jobs.append((g.guest, g.id, g.sent))
    return jobs


def mark(s, gid, d, opened=False):
    c = s.get(Card, (gid, d))
    if c:
        c.notified = True
        if opened:
            c.opened = True


def allowed(s, uid, gid, d, preview=False):
    g = s.get(Gift, gid)
    return bool(
        g
        and not expire(s, g, now())
        and (g.owner == uid if preview else g.guest == uid and 1 <= d <= g.sent)
    )


class Store:
    def __init__(self, url, key):
        self.engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
        self.lock = Lock()
        self.box = Fernet(key)
        Base.metadata.create_all(self.engine)

    def bind_bot(self, bot_id):
        # Смена токена того же бота допустима. Новый бот требует отдельной базы.
        def check(s):
            rec = s.get(Identity, 1)
            expected = f"between-us-{bot_id}"
            if rec is None:
                s.add(Identity(id=1, check_value=self.enc(expected)))
            elif self.dec(rec.check_value) != expected:
                raise ValueError("Другая база")

        self.run(check)

    def enc(self, value):
        return self.box.encrypt(value.encode()).decode()

    def dec(self, value):
        return self.box.decrypt(value.encode()).decode()

    def run(self, fn, *args):
        with self.lock, Session(self.engine) as s, s.begin():
            return fn(s, *args)
