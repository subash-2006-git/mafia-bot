"""Draws the bot's default artwork into assets/. Needs Pillow: pip install pillow

    python tools/draw_art.py
"""

import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).resolve().parent.parent / "assets"
W, H, FRAMES = 640, 360, 12
WHITE, INK = (245, 243, 255), (12, 10, 22)


def font(size):
    for name in ("seguisb.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def sky(top, bottom):
    image = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(image)
    for y in range(H):
        t = y / H
        draw.line([(0, y), (W, y)], tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    return image


def stars(draw, t, count=60):
    rng = random.Random(7)
    for _ in range(count):
        x, y, phase = rng.randrange(W), rng.randrange(H // 2), rng.random()
        r = 1 + (math.sin((t + phase) * math.tau) > 0.5)
        draw.ellipse([x - r, y - r, x + r, y + r], fill=(220, 215, 255))


def town(draw, base, colour, window=None, t=0, seed=3):
    rng = random.Random(seed)
    x = -10
    while x < W:
        width, height = rng.randrange(50, 90), rng.randrange(50, 110)
        top = base - height
        draw.rectangle([x, top, x + width, H], fill=colour)
        draw.polygon([(x - 4, top), (x + width / 2, top - 28), (x + width + 4, top)], fill=colour)
        for wx in range(x + 12, x + width - 14, 22):
            for wy in range(top + 14, base - 10, 28):
                lit = rng.random()
                if window and lit > 0.55:
                    flicker = lit > 0.95 and t > 0.5
                    if not flicker:
                        draw.rectangle([wx, wy, wx + 9, wy + 13], fill=window)
        x += width + 6


def person(draw, x, y, s, colour, hat=None):
    """A simple figure whose feet are at (x, y)."""
    draw.rounded_rectangle([x - 18 * s, y - 62 * s, x + 18 * s, y], radius=14 * s, fill=colour)
    draw.ellipse([x - 14 * s, y - 92 * s, x + 14 * s, y - 62 * s], fill=colour)
    if hat:
        draw.rectangle([x - 22 * s, y - 89 * s, x + 22 * s, y - 83 * s], fill=hat)
        draw.rounded_rectangle([x - 13 * s, y - 106 * s, x + 13 * s, y - 86 * s], radius=5 * s,
                               fill=hat)


def eyes(draw, x, y, s, t, colour=(255, 70, 70)):
    if 0.75 < t < 0.85:
        return  # a blink
    for dx in (-6, 6):
        draw.ellipse([x + (dx - 3) * s, y - 2 * s, x + (dx + 3) * s, y + 2 * s], fill=colour)


def title(draw, text, colour=WHITE):
    face = font(42)
    width = draw.textlength(text, font=face)
    draw.rectangle([0, H - 68, W, H], fill=INK)
    draw.rectangle([0, H - 68, W, H - 64], fill=colour)
    draw.text(((W - width) / 2, H - 60), text, font=face, fill=WHITE)


def wave(t, amount, phase=0.0):
    return math.sin((t + phase) * math.tau) * amount


# -- scenes: each draws one frame at time t (0..1) ---------------------------

def lobby(t):
    image = sky((40, 22, 72), (12, 10, 22))
    draw = ImageDraw.Draw(image)
    glow = 120 + wave(t, 10)
    draw.ellipse([320 - glow, 40, 320 + glow, 40 + 2 * glow], fill=(70, 46, 110))
    draw.line([(320, 0), (320, 60)], fill=INK, width=4)
    draw.polygon([(285, 90), (355, 90), (335, 58), (305, 58)], fill=(250, 204, 21))
    for i, x in enumerate((110, 215, 425, 530)):
        person(draw, x, 262 + wave(t, 3, i / 4), 1.25, INK, hat=(30, 24, 50) if i % 3 == 0 else None)
        eyes(draw, x, 262 + wave(t, 3, i / 4) - 96, 1.0, (t + i / 4) % 1, (196, 181, 253))
    draw.rounded_rectangle([80, 232, 560, 292], radius=28, fill=(88, 44, 30))
    title(draw, "WHO CAN YOU TRUST?", (139, 92, 246))
    return image


def night(t):
    image = sky((10, 8, 40), (44, 36, 90))
    draw = ImageDraw.Draw(image)
    stars(draw, t)
    draw.ellipse([466, 30, 560, 124], fill=(254, 249, 195))
    draw.ellipse([444, 18, 530, 104], fill=(19, 16, 54))
    town(draw, 290, (16, 13, 40), (250, 204, 21), t)
    for i in range(2):
        x = (t * W + i * 320) % (W + 80) - 40
        y = 70 + i * 40 + wave(t, 8, i / 2)
        flap = wave(t * 4 % 1, 8)
        draw.polygon([(x - 22, y - flap), (x, y), (x + 22, y - flap), (x, y + 7)], fill=INK)
    title(draw, "NIGHT FALLS", (99, 102, 241))
    return image


def morning(t, top, bottom, sun):
    image = sky(top, bottom)
    draw = ImageDraw.Draw(image)
    r = 70 + wave(t, 4)
    for i in range(12):
        angle = (i + t) * math.tau / 12
        draw.line([(320 + math.cos(angle) * 85, 190 + math.sin(angle) * 85),
                   (320 + math.cos(angle) * 125, 190 + math.sin(angle) * 125)], fill=sun, width=6)
    draw.ellipse([320 - r, 190 - r, 320 + r, 190 + r], fill=sun)
    return image, draw


def morning_death(t):
    image, draw = morning(t, (69, 10, 10), (190, 70, 50), (248, 113, 113))
    town(draw, 290, (40, 10, 18))
    for y, slope, shift in ((120, 40, t), (215, -34, -t)):
        draw.polygon([(0, y), (W, y + slope), (W, y + slope + 36), (0, y + 36)], fill=(250, 204, 21))
        face = font(24)
        for i in range(-1, 6):
            x = (i + shift) * 150
            draw.text((x, y + slope * x / W + 2), "DO NOT CROSS", font=face, fill=INK)
    title(draw, "SOMEONE DIDN'T WAKE UP", (220, 38, 38))
    return image


def morning_safe(t):
    image, draw = morning(t, (56, 189, 248), (254, 215, 170), (253, 224, 71))
    town(draw, 290, (30, 90, 80), (253, 230, 138))
    for i in range(3):
        x, y = 90 + i * 190 + wave(t, 20, i / 3), 60 + i % 2 * 30
        flap = wave(t * 2 % 1, 7, i / 3)
        draw.line([(x - 16, y - flap), (x, y), (x + 16, y - flap)], fill=INK, width=4)
    title(draw, "EVERYONE SURVIVED", (16, 185, 129))
    return image


def day(t):
    image = sky((251, 146, 60), (254, 215, 170))
    draw = ImageDraw.Draw(image)
    town(draw, 250, (154, 82, 50))
    draw.rectangle([0, 250, W, H], fill=(124, 62, 40))
    for i, x in enumerate((100, 200, 320, 440, 540)):
        person(draw, x, 285 + wave(t * 2 % 1, 4, i / 5), 1.05, INK)
    face = font(30)
    for i, (x, y, mark) in enumerate(((70, 90, "?"), (270, 60, "!"), (500, 100, "?!"))):
        if (t + i / 3) % 1 < 0.7:
            draw.rounded_rectangle([x, y, x + 74, y + 52], radius=18, fill=WHITE)
            draw.polygon([(x + 20, y + 50), (x + 34, y + 70), (x + 42, y + 50)], fill=WHITE)
            draw.text((x + 37 - draw.textlength(mark, font=face) / 2, y + 6), mark, font=face, fill=INK)
    title(draw, "DISCUSS", (245, 158, 11))
    return image


def vote(t):
    image = sky((124, 45, 18), (30, 14, 20))
    draw = ImageDraw.Draw(image)
    for i, x in enumerate((110, 215, 320, 425, 530)):
        lift = max(0, wave(t, 26, i / 5))
        draw.rounded_rectangle([x - 20, 150 - lift, x + 20, 300], radius=16, fill=(251, 191, 36))
        draw.rounded_rectangle([x - 26, 100 - lift, x + 26, 168 - lift], radius=20, fill=(251, 191, 36))
        for k in range(3):
            draw.line([(x - 12 + k * 12, 104 - lift), (x - 12 + k * 12, 128 - lift)],
                      fill=(180, 83, 9), width=3)
    title(draw, "CAST YOUR VOTE", (234, 88, 12))
    return image


def eliminated(t):
    image = sky((55, 65, 81), (17, 24, 39))
    draw = ImageDraw.Draw(image)
    draw.rectangle([250, 50, 390, 292], fill=(254, 240, 190))
    person(draw, 320, 290, 1.5 - 0.35 * t, INK)
    swing = 90 * (1 - min(1.0, t * 1.3))
    draw.polygon([(250, 50), (250 + 140 - swing, 50 + swing / 4), (250 + 140 - swing, 292 - swing / 4),
                  (250, 292)] if t > 0.05 else [(250, 50), (300, 62), (300, 280), (250, 292)],
                 fill=(68, 40, 30))
    draw.rectangle([236, 36, 404, 50], fill=(30, 24, 24))
    title(draw, "ELIMINATED", (107, 114, 128))
    return image


def confetti(draw, t, colours):
    rng = random.Random(11)
    for _ in range(90):
        x, start, colour = rng.randrange(W), rng.random(), rng.choice(colours)
        y = ((start + t) % 1) * (H - 60)
        draw.rectangle([x, y, x + 6, y + 11], fill=colour)


def town_wins(t):
    image = sky((6, 78, 59), (16, 185, 129))
    draw = ImageDraw.Draw(image)
    confetti(draw, t, [(250, 204, 21), (244, 114, 182), (96, 165, 250), WHITE])
    for i, x in enumerate((180, 320, 460)):
        y = 285 - max(0, wave(t * 2 % 1, 18, i / 3))
        person(draw, x, y, 1.4, INK)
        for side in (-1, 1):
            draw.line([(x + side * 20, y - 68), (x + side * 52, y - 118)], fill=INK, width=12)
    title(draw, "THE TOWN WINS", (34, 197, 94))
    return image


def mafia_wins(t):
    image = sky((127, 29, 29), (20, 6, 10))
    draw = ImageDraw.Draw(image)
    confetti(draw, t, [(120, 20, 20), (180, 40, 40)])
    for x, s in ((200, 1.3), (440, 1.3), (320, 1.9)):
        person(draw, x, 292, s, INK, hat=(40, 10, 14))
        eyes(draw, x, 292 - 75 * s, s, t)
    draw.polygon([(320, 190), (308, 204), (320, 250), (332, 204)], fill=(220, 38, 38))
    title(draw, "THE MAFIA WINS", (220, 38, 38))
    return image


def portrait(t, top, bottom, accent, name, prop):
    image = sky(top, bottom)
    draw = ImageDraw.Draw(image)
    r = 128 + wave(t, 6)
    draw.ellipse([320 - r, 150 - r, 320 + r, 150 + r], outline=accent, width=6)
    prop(draw, t)
    title(draw, name, accent)
    return image


def _mafia(draw, t):
    person(draw, 320, 296, 2.3, INK, hat=(90, 14, 20))
    eyes(draw, 320, 126, 2.0, t)


def _doctor(draw, t):
    person(draw, 250, 296, 2.0, INK)
    draw.rounded_rectangle([330, 150, 450, 250], radius=16, fill=WHITE)
    draw.arc([360, 122, 420, 180], 180, 360, fill=WHITE, width=10)
    s = 1 + wave(t, 0.12)
    draw.rectangle([390 - 11 * s, 200 - 33 * s, 390 + 11 * s, 200 + 33 * s], fill=(220, 38, 38))
    draw.rectangle([390 - 33 * s, 200 - 11 * s, 390 + 33 * s, 200 + 11 * s], fill=(220, 38, 38))


def _detective(draw, t):
    person(draw, 270, 296, 2.1, INK, hat=(30, 58, 138))
    x, y = 385 + wave(t, 26), 150 + wave(t, 14, 0.25)
    draw.line([(x + 34, y + 34), (x + 82, y + 82)], fill=(146, 100, 60), width=18)
    draw.ellipse([x - 48, y - 48, x + 48, y + 48], fill=(186, 230, 253), outline=WHITE, width=10)
    draw.arc([x - 30, y - 30, x + 30, y + 30], 190, 260, fill=WHITE, width=6)


def _civilian(draw, t):
    person(draw, 290, 296, 2.1, INK)
    draw.line([(326, 180), (392, 150)], fill=INK, width=14)
    r = 44 + wave(t * 2 % 1, 7)
    draw.ellipse([396 - r, 188 - r, 396 + r, 188 + r], fill=(146, 112, 30))
    draw.line([(396, 150), (396, 168)], fill=INK, width=4)
    draw.rounded_rectangle([378, 166, 414, 212], radius=9, fill=(253, 224, 71), outline=INK, width=5)


SCENES = {
    "lobby": lobby, "night": night, "day": day, "vote": vote,
    "morning_death": morning_death, "morning_safe": morning_safe, "eliminated": eliminated,
    "town_wins": town_wins, "mafia_wins": mafia_wins,
    "mafia": lambda t: portrait(t, (80, 10, 18), INK, (220, 38, 38), "MAFIA", _mafia),
    "doctor": lambda t: portrait(t, (13, 84, 80), INK, (20, 184, 166), "DOCTOR", _doctor),
    "detective": lambda t: portrait(t, (23, 37, 100), INK, (59, 130, 246), "DETECTIVE", _detective),
    "civilian": lambda t: portrait(t, (90, 62, 12), INK, (234, 179, 8), "CIVILIAN", _civilian),
}


def main():
    ASSETS.mkdir(exist_ok=True)
    for name, scene in SCENES.items():
        frames = [scene(i / FRAMES).quantize(128, dither=Image.Dither.NONE) for i in range(FRAMES)]
        path = ASSETS / f"{name}.gif"
        frames[0].save(path, save_all=True, append_images=frames[1:], duration=110, loop=0,
                       optimize=True)
        print(f"{path.name}: {path.stat().st_size // 1024} KB")
    sheet = Image.new("RGB", (W * 3 // 2, H * 5 // 2), INK)
    for i, scene in enumerate(SCENES.values()):
        sheet.paste(scene(0.3).resize((W // 2, H // 2)), (i % 3 * W // 2, i // 3 * H // 2))
    return sheet


if __name__ == "__main__":
    import sys
    preview = main()
    if len(sys.argv) > 1:
        preview.save(sys.argv[1])
