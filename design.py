"""Оформление в оперативной памяти. Файлы пользователя не записываются на диск."""

from io import BytesIO

import qrcode
from PIL import Image, ImageDraw, ImageFont, ImageOps

THEMES = [
    ("💌 Письмо", "#fff3db", "#982841"),
    ("📸 Полароид", "#fffefa", "#242124"),
    ("🌙 Созвездия", "#171935", "#ffdb92"),
    ("🎀 Бантики", "#ffe4ec", "#9d265f"),
    ("🌷 Сад", "#e2eed7", "#456346"),
    ("🧸 Уют", "#f2dcc4", "#74321f"),
    ("❄️ Зима", "#174738", "#fbe9ba"),
    ("🖤 Минимализм", "#141414", "#ffffff"),
]


def qr(link):
    out = BytesIO()
    qrcode.make(link).save(out, format="PNG")
    return out.getvalue()


def frame(data, theme, day, days):
    _, bg, fg = THEMES[theme]
    with Image.open(BytesIO(data)) as src:
        if src.width * src.height > 22000000:
            raise ValueError("Размер")
        img = ImageOps.exif_transpose(src).convert("RGB")
    img.thumbnail((1120, 1340))
    w = max(720, img.width + 96)
    h = img.height + 203
    canvas = Image.new("RGB", (w, h), bg)
    canvas.paste(img, ((w - img.width) // 2, 48))
    pen = ImageDraw.Draw(canvas)
    if theme != 1:
        pen.rounded_rectangle((18, 18, w - 19, h - 19), radius=16, outline=fg, width=2)
    y = h - 85
    pen.text(
        (53, y),
        f"DAY   {day:02d}   /   {days:02d}",
        fill=fg,
        font=ImageFont.load_default(size=31),
        anchor="lm",
    )
    x = w - 104
    if theme == 0:
        pen.rectangle((x - 40, y - 25, x + 40, y + 25), outline=fg, width=3)
        pen.line([(x - 40, y - 25), (x, y + 5), (x + 40, y - 25)], fill=fg, width=3)
    elif theme in (2, 6):
        for dx, dy, r in [(-42, 7, 11), (0, -8, 24), (35, 14, 9)]:
            pen.regular_polygon((x + dx, y + dy, r), 4, 45, fill=fg)
    elif theme in (3, 4):
        for dx, dy in (
            [(-20, 0), (20, 0)]
            if theme == 3
            else [(-15, 0), (15, 0), (0, -15), (0, 15)]
        ):
            pen.ellipse(
                (x + dx - 14, y + dy - 14, x + dx + 14, y + dy + 14),
                outline=fg,
                width=4,
            )
        pen.line([(x - 16, y + 30), (x, y), (x + 16, y + 30)], fg, 4)
    else:
        pen.line((x - 70, y, x + 50, y), fg, 3)
        pen.ellipse((x - 10, y - 10, x + 10, y + 10), fill=fg)
    out = BytesIO()
    canvas.save(out, "JPEG", quality=91)
    return out.getvalue()
