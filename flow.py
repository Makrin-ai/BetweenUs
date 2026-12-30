"""Сценарии личного чата. Результаты отправляются только после фиксации транзакции."""

import hashlib
import re
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, or_, select

from design import THEMES
from storage import Account, Card, Gift, erase, expire, now

HOME = [
    ("🎁 Создать подарок", "new"),
    ("💌 Мои подарки", "mine"),
    ("📬 Полученные подарки", "inbox"),
    ("⚙️ Настройки", "settings"),
    ("🔐 Конфиденциальность", "privacy"),
    ("❓ Как это работает", "help"),
]
PRIVACY = (
    "Фото проходят через обычный чат Telegram без сквозного шифрования. Бот временно обрабатывает снимки в памяти. "
    "В базе шифруются названия, подписи и ссылки на фото. ID, расписание и статусы видны оператору. "
    "Автор видит, сколько открыток открыто. Не загружай чувствительные материалы и чужие фото без согласия. "
    "Удаление в боте не стирает историю Telegram. Черновики и приглашения хранятся 90 дней после изменения, "
    "активные подарки — до финала и ещё выбранное число дней. Приостановленный подарок можно удалить вручную."
)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def flow(s, db, username, admin, uid, action="", text="", photo="", mid=0, handle=""):
    dt = now()
    ts = int(dt.timestamp())
    user = s.get(Account, uid)
    if not user:
        user = Account(id=uid, created=ts)
        s.add(user)
        s.flush()
    if mid and mid <= user.last:
        return []
    if mid:
        user.last = mid
    out = []

    def say(body, keys=None, to=uid):
        out.append(
            ("msg", to, body, keys if keys is not None else [("‹ Меню", "home")])
        )
        return out

    def ask(step, body, keys=None):
        user.step = step
        return say(body, keys)

    def denied():
        return say("Действие недоступно. Обнови меню.")

    if text.startswith("/") and not photo:
        cmd, _, arg = text.partition(" ")
        action = {
            "/start": "join:" + arg[5:] if arg.startswith("gift_") else "home",
            "/cancel": "home",
            "/help": "help",
            "/id": "id",
            "/admin": "admin",
            "/archive": "inbox",
            "/pending": "inbox",
            "/privacy": "privacy",
            "/delete": "forget",
        }.get(cmd.split("@")[0], "home")
    if not action:
        action = user.step or "home"
    user.step = ""
    op, *args = action.split(":")
    if op == "home":
        keys = HOME + ([("📊 Статистика", "admin")] if uid == admin else [])
        return say(
            "Между нами 💌\n\nПодари близкому человеку по одному воспоминанию каждый день. Загрузи фото с пожеланиями или открой полученный календарь.",
            keys,
        )
    if op == "id":
        return say(f"Твой Telegram ID — {uid}")
    if op == "admin":
        if uid != admin:
            return denied()

        def count(cls, *where):
            return s.scalar(select(func.count()).select_from(cls).where(*where))

        return say(
            f"📊 Сервис\nПользователей — {count(Account)}\nКалендарей — {count(Gift)}\nАктивировано — {count(Gift, Gift.guest.is_not(None))}\nОткрыто — {count(Card, Card.opened.is_(True))} из {count(Card)}"
        )
    if op == "help":
        return say(
            "1. Назови подарок и выбери срок.\n2. Загружай по одной фотографии с подписью.\n3. Настрой время и отправь ссылку.\n4. Подтверди получателя по ID.\n\nЧерновики лежат в «Моих подарках». Пропущенные дни и архив — в «Полученных». /cancel возвращает в меню."
        )
    if op == "settings":
        return say(
            f"ID — {uid}\nРасписание меняется в каждом подарке отдельно.",
            [
                ("Конфиденциальность", "privacy"),
                ("Удалить аккаунт", "forget"),
                ("‹ Меню", "home"),
            ],
        )
    if op == "privacy":
        return say(PRIVACY)
    if op == "forget":
        return say(
            "Удалить аккаунт и все созданные и полученные календари у обоих участников? Отменить это нельзя.",
            [("Да, удалить", "wipe"), ("Отмена", "home")],
        )
    if op == "wipe":
        for g in s.scalars(
            select(Gift).where(
                or_(Gift.owner == uid, Gift.guest == uid, Gift.applicant == uid)
            )
        ):
            if uid in (g.owner, g.guest):
                erase(s, g)
            else:
                g.applicant = g.nonce = None
        s.delete(user)
        return say("Данные удалены. Новый /start создаст чистый аккаунт.", [])
    if op in ("mine", "inbox"):
        own = op == "mine"
        offset = int(args[0]) if args and args[0].isdigit() else 0
        gifts = list(
            s.scalars(
                select(Gift)
                .where((Gift.owner if own else Gift.guest) == uid)
                .order_by(Gift.id)
                .offset(offset)
                .limit(11)
            )
        )
        keys = []
        for g in gifts[:10]:
            if expire(s, g, dt):
                continue
            status = (
                "Финал"
                if g.sent == g.days
                else "Пауза"
                if g.paused
                else f"{g.sent}/{g.days}"
                if g.guest
                else "Заявка"
                if g.applicant
                else "Приглашение"
                if g.token
                else "Черновик"
            )
            keys.append((f"{db.dec(g.name)} · {status}", f"view:{g.id}"))
        if offset:
            keys.append(("← Назад", f"{op}:{max(0, offset - 10)}"))
        if len(gifts) > 10:
            keys.append(("Далее →", f"{op}:{offset + 10}"))
        return say(
            ("Выбери календарь" if keys else "Здесь пока нет подарков."),
            keys + [("‹ Меню", "home")],
        )
    if op == "new":
        return ask(
            "name",
            "Как назовём подарок? Например, «Для Ани». Название увидит получатель.\n\n"
            + PRIVACY,
        )
    if op == "name":
        if photo or not 1 <= len(text.strip()) <= 40:
            return ask("name", "Пришли название текстом, от 1 до 40 символов.")
        if ts - user.created >= 86400:
            user.created, user.count = ts, 0
        if user.count >= 10:
            return say("Можно создавать до 10 подарков за 24 часа.")
        user.count += 1
        g = Gift(
            owner=uid,
            name=db.enc(" ".join(text.split())),
            start=dt.astimezone(ZoneInfo("Europe/Moscow")).date(),
            expires=ts + 90 * 86400,
        )
        s.add(g)
        s.flush()
        return ask(
            "length:" + g.id,
            "Сколько дней? Выбери или напиши число от 1 до 365.",
            [(f"{n} дней", f"length:{g.id}:{n}") for n in (7, 14, 30)]
            + [("‹ Меню", "home")],
        )
    if not args:
        return denied()
    if op in ("join", "accept"):
        if not re.fullmatch("[A-Za-z0-9_-]{32}", args[0]):
            return denied()
        g = s.scalar(select(Gift).where(Gift.token == digest(args[0])))
        if not g or g.guest or g.owner == uid or expire(s, g, dt):
            return denied()
        if op == "join":
            return say(
                f"💌 Для тебя подарок на {g.days} дн.\nПосле согласия автор увидит твой ID и username, а затем статистику открытий. Заявку можно отозвать.\n\n"
                + PRIVACY,
                [("🎁 Принять подарок", "accept:" + args[0]), ("Отмена", "home")],
            )
        if g.applicant:
            return say("Приглашение уже ожидает подтверждения.")
        g.applicant = uid
        g.nonce = secrets.token_hex(5)
        say(
            f"Заявка на «{db.dec(g.name)}»\n{handle} · ID {uid}\nСверь ID с получателем лично.",
            [
                ("✅ Подтвердить", f"yes:{g.id}:{g.nonce}"),
                ("Отклонить", f"no:{g.id}:{g.nonce}"),
            ],
            g.owner,
        )
        return say(
            "Заявка создана. Передай автору свой ID для проверки — " + str(uid),
            [("Отозвать заявку", "withdraw:" + g.id), ("‹ Меню", "home")],
        )
    gid = args[0]
    g = s.get(Gift, gid)
    if not g or expire(s, g, dt):
        return denied()
    if op == "withdraw" and g.applicant == uid:
        g.applicant = g.nonce = None
        return say("Заявка отозвана.")
    own = g.owner == uid
    if not own and g.guest != uid:
        return denied()

    def key(title, code):
        return (title, code + ":" + gid)

    back = [key("‹ К подарку", "view"), ("Главное меню", "home")]
    title = db.dec(g.name)
    cards = list(s.scalars(select(Card).where(Card.gid == gid).order_by(Card.day)))
    total = len(cards)
    opened = sum(c.opened for c in cards)

    def screen():
        keys = []
        body = f"💌 {title}\n{THEMES[g.theme][0]} · {g.days} дн.\nС {g.start:%d.%m.%Y} в {g.clock} · {g.zone}\nДоступно {g.sent} · открыто {opened}\nХранение после финала — {g.keep} дн."
        if g.expires:
            body += f"\nУдаление {datetime.fromtimestamp(g.expires, ZoneInfo(g.zone)):%d.%m.%Y %H:%M}"
        if own:
            body += f"\nЗагружено {total}/{g.days}"
            if total < g.days:
                keys.append(key("➕ Добавить фото", "add"))
            if total:
                keys.append(key("👁 Просмотр и правка", "pages"))
            if g.sent < g.days:
                keys += [
                    key("🕘 Расписание", "time"),
                    key("🎨 Оформление", "themes"),
                    key("Срок хранения", "keep"),
                ]
                if not total and not g.token:
                    keys.append(key("Количество дней", "length"))
            if g.applicant:
                body += f"\nПроверь ID заявителя — {g.applicant}"
                keys += [
                    ("Подтвердить", f"yes:{gid}:{g.nonce}"),
                    ("Отклонить", f"no:{gid}:{g.nonce}"),
                ]
            if total == g.days and not g.guest:
                keys.append(
                    key(
                        "🔗 Заменить ссылку" if g.token else "🔗 Создать приглашение",
                        "link",
                    )
                )
                if g.token:
                    keys.append(key("Отозвать ссылку", "revoke"))
            if g.guest and g.sent < g.days:
                keys.append(key("▶️ Продолжить" if g.paused else "⏸ Пауза", "pause"))
        else:
            keys += [
                key("🎁 Ждут открытия", "pending"),
                key("🗂 Архив открыток", "archive"),
            ]
        return say(body, keys + [key("Удалить подарок", "remove"), ("‹ Меню", "home")])

    if op == "view":
        return screen()
    if op == "remove":
        return say(
            f"Удалить «{title}» для обоих участников без восстановления?",
            [key("Да, удалить", "erase")] + back,
        )
    if op == "erase":
        erase(s, g)
        return say("Подарок удалён из базы.")
    arg = args[1] if len(args) > 1 else text.strip()
    n = int(arg) if re.fullmatch("[0-9]{1,3}", arg) else -1
    if op in ("archive", "pending", "pages"):
        if own != (op == "pages"):
            return denied()
        rows = [
            c
            for c in cards
            if own or (c.day <= g.sent and c.opened == (op == "archive"))
        ]
        if not rows:
            return say(
                "Пока нет открытых открыток, дождись первой!"
                if op == "archive"
                else "Новых открыток пока нет.",
                back,
            )
        i = max(n, 0)
        keys = [
            (f"День {c.day}", f"{'preview' if own else 'open'}:{gid}:{c.day}")
            for c in rows[i : i + 12]
        ]
        if i >= 12:
            keys.append(("←", f"{op}:{gid}:{i - 12}"))
        if len(rows) > i + 12:
            keys.append(("→", f"{op}:{gid}:{i + 12}"))
        return say(title, keys + back)
    if op in ("open", "preview"):
        if own != (op == "preview") or not 1 <= n <= (total if own else g.sent):
            return denied()
        c = cards[n - 1]
        keys = [("✏️ Заменить", f"edit:{gid}:{n}")] if own and n > g.sent else []
        out.append(
            (
                "photo",
                uid,
                gid,
                n,
                own,
                db.dec(c.photo),
                db.dec(c.caption),
                g.theme,
                g.days,
                keys + back,
            )
        )
        return out
    if not own or g.sent == g.days:
        return denied()
    if not g.guest:
        g.expires = ts + 90 * 86400
    if op == "length" and not total and not g.token:
        if not 1 <= n <= 365:
            return ask("length:" + gid, "Напиши число от 1 до 365.", back)
        g.days = n
        op = "themes"
    if op == "themes":
        return say(
            "Выбери рамку для фото. Изменение темы действует и при повторном просмотре.",
            [(t[0], f"theme:{gid}:{i}") for i, t in enumerate(THEMES)] + back,
        )
    if op == "theme" and 0 <= n < len(THEMES):
        g.theme = n
    elif op == "keep":
        return say(
            "Через сколько дней после последней карточки удалить календарь?",
            [(str(x), f"retain:{gid}:{x}") for x in (1, 7, 30, 90)] + back,
        )
    elif op == "retain" and n in (1, 7, 30, 90):
        g.keep = n
    elif op in ("add", "edit", "upload"):
        if op == "add":
            n = total + 1
        if not g.sent < n <= min(total + 1, g.days):
            return denied()
        if op != "upload" or not photo or not text.strip():
            return ask(
                f"upload:{gid}:{n}",
                f"День {n} из {g.days}. Пришли одно фото с подписью одним сообщением, без альбома.",
                back,
            )
        c = cards[n - 1] if n <= total else Card(gid=gid, day=n)
        c.photo, c.caption = db.enc(photo), db.enc(text)
        s.add(c)
        keys = (
            [key("➕ Следующая", "add")]
            if max(n, total) < g.days
            else [key("Настроить расписание", "time")]
        )
        return say(
            f"Открытка для Дня {n} сохранена! 💌\nЗагружено {max(n, total)}/{g.days}",
            keys + [(f"Посмотреть день {n}", f"preview:{gid}:{n}")] + back,
        )
    elif op in ("time", "schedule"):
        prompt = (
            "Пришли дату начала, время и часовой пояс одной строкой. Например,\n"
            + f"{g.start:%d.%m.%Y} {g.clock} {g.zone}\n\nДругие зоны — Europe/Berlin, America/Toronto, Asia/Almaty. Если время уже прошло, открытка станет доступна сразу после активации."
        )
        try:
            day, clock, zone = text.split()
            dateval = datetime.strptime(day, "%d.%m.%Y").date()
            tm = datetime.strptime(clock, "%H:%M")
            if len(zone) > 64 or not re.fullmatch(r"[A-Za-z0-9_+/-]+", zone):
                raise ValueError()
            ZoneInfo(zone)
        except (ValueError, OSError, ZoneInfoNotFoundError):
            return ask("schedule:" + gid, prompt, back)
        g.start, g.clock, g.zone = dateval, tm.strftime("%H:%M"), zone
    elif op == "link" and total == g.days and not g.guest:
        token = secrets.token_urlsafe(24)
        g.token = digest(token)
        g.applicant = g.nonce = None
        link = f"https://t.me/{username}?start=gift_{token}"
        say(
            f"Приглашение для «{title}»\n{link}\n\nОтправь ссылку или QR лично. Предыдущие приглашения отменены. Проверь ID перед подтверждением.",
            back,
        )
        out.append(("qr", uid, link))
        return out
    elif op == "revoke" and not g.guest:
        g.token = g.applicant = g.nonce = None
    elif op in ("yes", "no") and g.applicant and g.nonce == arg:
        if op == "yes":
            g.guest = g.applicant
            g.expires = None
            say(
                f"Подарок «{title}» активирован! 💌",
                [key("Перейти к календарю", "view")],
                g.guest,
            )
        else:
            say("Заявка отклонена. Запроси новую ссылку у автора.", [], g.applicant)
        g.applicant = g.nonce = g.token = None
    elif op == "pause" and g.guest:
        g.paused = not g.paused
    else:
        return denied()
    return screen()
