import asyncio
import io
import math
from pathlib import Path

import discord
from PIL import Image, ImageDraw, ImageFont, ImageOps

BEIGE = 0xC5AA92

LEVELS = [
    (0, "Little Strangers"),
    (100, "Familiar Faces"),
    (250, "Sweet Companions"),
    (500, "Kindred Spirits"),
    (1000, "Inseparable"),
    (2000, "Safe Place"),
    (3500, "Two Peas"),
    (5000, "Soulbound"),
    (7500, "Forever Friends"),
    (10000, "Written in the Stars"),
]


def level_info(xp):
    idx = max(
        i for i, (minimum, _) in enumerate(LEVELS)
        if xp >= minimum
    )

    minimum, title = LEVELS[idx]

    if idx == len(LEVELS) - 1:
        return idx + 1, title, 1.0, None, None

    goal = LEVELS[idx + 1][0] - minimum
    progress = xp - minimum

    return idx + 1, title, progress / goal, progress, goal


def embed(title, description=None):
    return discord.Embed(
        title=title,
        description=description,
        color=BEIGE,
    )


def safe(value):
    return discord.utils.escape_markdown(
        discord.utils.escape_mentions(str(value))
    )


def duration(start, now):
    days = max(0, (int(now) - int(start)) // 86400)

    return (
        "Less than a day"
        if days == 0
        else f"{days:,} day" + ("s" if days != 1 else "")
    )


ROOT = Path(__file__).resolve().parent

BG = "#F4EBDD"
INK = "#765B45"
MUTED = "#92745D"
LINE = "#CBB59D"
ROSE = "#C7A08F"
SAGE = "#A8AB90"


def font(size, style="sans"):
    names = {
        "serif": [
            "PlayfairDisplay_400Regular.ttf",
            "DejaVuSerif.ttf",
        ],
        "italic": [
            "PlayfairDisplay_400Regular_Italic.ttf",
            "DejaVuSerif-Italic.ttf",
        ],
        "sans": ["DejaVuSans.ttf"],
    }[style]

    directories = [
        ROOT / "assets",
        Path("/usr/share/fonts/truetype/artifacts/playfair-display"),
        Path("/usr/share/fonts/truetype/dejavu"),
    ]

    for name in names:
        for path in [*(d / name for d in directories), name]:
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                pass

    return ImageFont.load_default(size=size)


def fitted(draw, value, size, width, style="sans"):
    value = str(value).replace("\n", " ")

    for s in range(size, 19, -2):
        f = font(s, style)

        if draw.textlength(value, font=f) <= width:
            return value, f

    f = font(19, style)

    while value and draw.textlength(
        value + "…", font=f
    ) > width:
        value = value[:-1]

    return value + "…", f


def heart(draw, x, y, size, color):
    points = []

    for step in range(101):
        t = step / 100 * 2 * math.pi

        px = 16 * math.sin(t) ** 3

        py = -(
            13 * math.cos(t)
            - 5 * math.cos(2 * t)
            - 2 * math.cos(3 * t)
            - math.cos(4 * t)
        )

        points.append(
            (x + px * size / 32, y + py * size / 32)
        )

    draw.polygon(points, fill=color)


def flower(draw, x, y):
    for angle in range(0, 360, 72):
        a = math.radians(angle)

        cx = x + 13 * math.cos(a)
        cy = y + 13 * math.sin(a)

        draw.ellipse(
            (cx - 10, cy - 10, cx + 10, cy + 10),
            fill="#D8B9A6",
        )

    draw.ellipse(
        (x - 5, y - 5, x + 5, y + 5),
        fill="#B29371",
    )


def bow(draw, x, y, color, knot):
    draw.polygon(
        [
            (x - 9, y),
            (x - 43, y - 22),
            (x - 49, y + 20),
            (x - 9, y + 5),
        ],
        fill=color,
    )

    draw.polygon(
        [
            (x + 9, y),
            (x + 43, y - 22),
            (x + 49, y + 20),
            (x + 9, y + 5),
        ],
        fill=color,
    )

    draw.ellipse(
        (x - 10, y - 9, x + 10, y + 9),
        fill=knot,
    )


def avatar(
    canvas, center, avatar_bytes, initials, ribbon, knot
):
    x, y = center
    r = 96

    d = ImageDraw.Draw(canvas)

    d.ellipse(
        (x - r - 8, y - r - 8, x + r + 8, y + r + 8),
        fill="#FFF8EF",
        outline=LINE,
        width=3,
    )

    size = 2 * r

    if avatar_bytes:
        try:
            with Image.open(io.BytesIO(avatar_bytes)) as pic:
                pic = ImageOps.fit(
                    pic.convert("RGB"),
                    (size, size),
                    method=Image.Resampling.LANCZOS,
                )

        except (OSError, ValueError, Image.DecompressionBombError):
            pic = None

    else:
        pic = None

    if pic is None:
        pic = Image.new(
            "RGB",
            (size, size),
            "#E6D4C0",
        )

        p = ImageDraw.Draw(pic)

        p.text(
            (r, r),
            initials[:2].upper() or "?",
            font=font(58, "serif"),
            fill=INK,
            anchor="mm",
        )

    mask = Image.new("L", (size, size))

    ImageDraw.Draw(mask).ellipse(
        (0, 0, size - 1, size - 1),
        fill=255,
    )

    canvas.paste(pic, (x - r, y - r), mask)

    bow(
        ImageDraw.Draw(canvas),
        x,
        y + r - 1,
        ribbon,
        knot,
    )


def render_card(name_a, name_b, avatar_a, avatar_b, xp):
    W, H = 1020, 730

    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)

    d.rounded_rectangle(
        (12, 12, W - 13, H - 13),
        radius=40,
        outline=LINE,
        width=2,
    )

    for x in range(82, W - 80, 13):
        d.ellipse((x, 28, x + 3, 31), fill=LINE)
        d.ellipse(
            (x, H - 32, x + 3, H - 29),
            fill=LINE,
        )

    for y in range(82, H - 80, 13):
        d.ellipse((28, y, 31, y + 3), fill=LINE)
        d.ellipse(
            (W - 32, y, W - 29, y + 3),
            fill=LINE,
        )

    for x, y in [
        (63, 63),
        (W - 64, 63),
        (63, H - 64),
        (W - 64, H - 64),
    ]:
        flower(d, x, y)

    d.text(
        (W // 2, 68),
        "our little friendship",
        font=font(43, "italic"),
        fill=MUTED,
        anchor="mm",
    )

    avatar(im, (326, 228), avatar_a, name_a, ROSE, "#B68D7B")
    avatar(im, (694, 228), avatar_b, name_b, SAGE, "#91967B")

    d = ImageDraw.Draw(im)

    heart(d, 510, 226, 60, ROSE)

    pair, pair_font = fitted(
        d,
        f"{name_a} & {name_b}",
        66,
        840,
        "serif",
    )

    d.text(
        (510, 390),
        pair,
        font=pair_font,
        fill=INK,
        anchor="mm",
    )

    level, title, fraction, current, goal = level_info(xp)

    label, label_font = fitted(
        d,
        f"LEVEL {level}  ·  {title.upper()}",
        29,
        850,
    )

    d.text(
        (510, 451),
        label,
        font=label_font,
        fill=MUTED,
        anchor="mm",
    )

    x, y, w, h = 104, 498, 812, 64

    d.rounded_rectangle(
        (x, y, x + w, y + h),
        radius=h // 2,
        fill="#E1D2BF",
        outline=LINE,
        width=2,
    )

    margin = 6

    inner_w = w - 2 * margin
    inner_h = h - 2 * margin
    fill_w = round(inner_w * fraction)

    if fill_w > 0:
        gradient = Image.new("RGB", (inner_w, inner_h))
        gd = ImageDraw.Draw(gradient)

        c1 = (186, 155, 126)
        c2 = (217, 179, 161)

        for i in range(inner_w):
            t = i / max(1, inner_w - 1)

            gd.line(
                (i, 0, i, inner_h),
                fill=tuple(
                    round(a + (b - a) * t)
                    for a, b in zip(c1, c2)
                ),
            )

        mask = Image.new("L", (inner_w, inner_h))
        md = ImageDraw.Draw(mask)

        md.rounded_rectangle(
            (0, 0, fill_w - 1, inner_h - 1),
            radius=min(inner_h // 2, fill_w // 2),
            fill=255,
        )

        im.paste(
            gradient,
            (x + margin, y + margin),
            mask,
        )

    d = ImageDraw.Draw(im)

    for i in range(10):
        center = x + margin + inner_w * (i + 0.5) / 10

        heart(
            d,
            center,
            y + h // 2,
            26,
            "#FFF1E3"
            if (i + 0.5) / 10 <= fraction
            else "#CBB59D",
        )

    progress = (
        "MAX LEVEL"
        if goal is None
        else f"{current:,} / {goal:,} XP  ·  {int(fraction * 100)}%"
    )

    d.text(
        (510, 602),
        progress,
        font=font(30),
        fill=MUTED,
        anchor="mm",
    )

    d.text(
        (510, 669),
        "growing together, one day at a time",
        font=font(30, "italic"),
        fill="#A88B73",
        anchor="mm",
    )

    output = io.BytesIO()
    im.save(output, format="PNG", optimize=True)

    return output.getvalue()


async def friendship_image(first, second, xp):
    async def read_avatar(user):
        try:
            return await asyncio.wait_for(
                user.display_avatar.with_size(256)
                .with_format("png").read(),
                timeout=8,
            )

        except (discord.HTTPException, asyncio.TimeoutError, OSError):
            return None

    one, two = await asyncio.gather(
        read_avatar(first),
        read_avatar(second),
    )

    data = await asyncio.to_thread(
        render_card,
        first.display_name,
        second.display_name,
        one,
        two,
        xp,
    )

    return discord.File(
        io.BytesIO(data),
        filename="friendship.png",
    )
