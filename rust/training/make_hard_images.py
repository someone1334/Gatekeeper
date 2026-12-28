"""Draws harder test images of several kinds, with wording and fonts that
neither train.py nor make_test_images.py use.
    python rust/training/make_hard_images.py <new folder> [images of each kind]
"""

import io
import json
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

r = random.Random(2024)
noise = np.random.default_rng(2024)
system = "/System/Library/Fonts/"
extra = system + "Supplemental/"
plain = [
    system + "Kohinoor.ttc",
    system + "AppleSDGothicNeo.ttc",
    system + "Hiragino Sans GB.ttc",
    extra + "Thonburi.ttc",
    extra + "SukhumvitSet.ttc",
    extra + "Marion.ttc",
    extra + "Hoefler Text.ttc",
    extra + "Bodoni 72.ttc",
]
decorative = [
    extra + "Chalkduster.ttf",
    extra + "Bradley Hand Bold.ttf",
    extra + "SignPainter.ttc",
    extra + "Phosphate.ttc",
    extra + "Copperplate.ttc",
    extra + "Krungthep.ttf",
    extra + "Luminari.ttf",
    extra + "BigCaslon.ttf",
]
plain, decorative = ([p for p in fonts if Path(p).exists()] for fonts in (plain, decorative))

scams = """MrBeast crypto event|First 500 people get $1,000|Tap the link in my bio
Kai Cenat Casino|New players get 200 free spins|Use code KAI200 at checkout
Free Nitro gift|Someone sent you a present|Accept within 24 hours
Withdrawal success|+4,150.00 USDT|Sent to TX9f...k2Lm
25% daily rakeback|VIP members only|Play smarter with us
Podamax official|Double every coin you send|Trusted by 90,000 people
Claim your airdrop|Connect wallet to continue|Reward: 850 USDT
Casino welcome bonus|Register and deposit $10|Withdraw winnings any time
Your balance: 2.41 BTC|Enter code to claim|Bonus expires tonight
Elon Musk giveaway|Send bitcoin to this address|We return double as a reward
You won the jackpot|Claim now with promo code MAX|Casino payout in minutes""".split("\n")
normal = """Science fair results|First place goes to Amelia|Posters stay up until June
Bus 42 is delayed|Expect a wait of 15 minutes|Sorry for the trouble
Season finale tonight|Everyone meet at 8:15 PM|Bring snacks and drinks
Bank holiday hours|Open from 10 to 4 on Monday|Closed all day Tuesday
Bitcoin drops 6%|Analysts blame weak demand|Ethereum also lower
Guitar lessons|Beginners welcome, $30 an hour|Call Marcus after school
Server update 2.8|Fixed voice chat crashing|Added three new emotes
Library reminder|Two books are due back soon|Renew them at the front desk
Boss defeated|Reward: 1,200 gold coins|New sword unlocked
Lost cat near Mill Road|Grey with white paws|Answers to Biscuit
Marathon training plan|Week 6: run 18 miles|Rest day on Sunday""".split("\n")


def load(path, size):
    return ImageFont.truetype(path, size)


def colour(low, high):
    return tuple(r.randrange(low, high) for _ in range(3))


def scenery(width, height):
    """A blurry, uneven background, like an out of focus photo."""
    small = noise.uniform(20, 235, (r.randrange(4, 9), r.randrange(4, 9), 3)).astype(np.uint8)
    image = np.asarray(Image.fromarray(small).resize((width, height), Image.BICUBIC), np.float32)
    grain = noise.normal(0, r.uniform(2, 9), (height, width, 1))
    return Image.fromarray(np.clip(image + grain, 0, 255).astype(np.uint8))


def gradient(width, height, a, b):
    t = np.linspace(0, 1, width)[None, :, None] * 0.5 + np.linspace(0, 1, height)[:, None, None] * 0.5
    return Image.fromarray((np.array(a) * (1 - t) + np.array(b) * t).astype(np.uint8))


def app(lines, fonts=plain):
    """An app or website with a header, cards and buttons."""
    width, height = r.choice([(780, 1100), (1200, 760), (1000, 800)])
    dark = r.random() < 0.6
    low, high = (0, 60) if dark else (205, 256)
    image = gradient(width, height, colour(low, high), colour(low, high))
    draw = ImageDraw.Draw(image)
    ink = colour(225, 256) if dark else colour(0, 50)
    path = r.choice(fonts)
    size = r.randrange(17, 30)
    x, y = r.randrange(30, 90), r.randrange(30, 90)
    draw.text((x, y), lines[0], ink, load(path, size * 2))
    y += size * 3 + 20
    for line in lines[1:]:
        font = load(path, size)
        right = x + draw.textlength(line, font)
        style = r.randrange(3)
        fill = ink
        if style:
            box = colour(20, 140) if style == 1 else colour(170, 250)
            draw.rounded_rectangle((x - 16, y - 10, right + 16, y + size * 1.4 + 8), 10, box)
            fill = "white" if style == 1 else "black"
        draw.text((x, y), line, fill, font)
        y += size * 3
    for _ in range(4):
        left, size = r.randrange(width - 120), r.randrange(40, 110)
        top = r.randrange(int(y), max(int(y) + 1, height - 50))
        draw.rounded_rectangle((left, top, left + size, top + size), 12, colour(40, 220))
    return image


def chat(lines):
    """Small text next to profile pictures."""
    image = Image.new("RGB", (r.randrange(560, 900), 360), r.choice([(49, 51, 56), (255, 255, 255), (0, 0, 0)]))
    dark = image.getpixel((0, 0))[0] < 100
    draw = ImageDraw.Draw(image)
    font = load(r.choice(plain[:5]), r.randrange(12, 16))
    y = 20
    for line in lines:
        draw.ellipse((16, y, 52, y + 36), colour(60, 220))
        draw.text((66, y + 9), line, colour(200, 240) if dark else colour(20, 70), font)
        y += 58
    return image


def meme(lines):
    """Large outlined text on top of a photo."""
    width, height = r.choice([(800, 800), (1000, 700), (720, 960)])
    image = scenery(width, height)
    draw = ImageDraw.Draw(image)
    path = r.choice(plain)
    y = r.randrange(20, 60)
    for line in lines:
        size = r.randrange(38, 64)
        while draw.textlength(line, load(path, size)) > width - 60:
            size -= 2
        font = load(path, size)
        x = (width - draw.textlength(line, font)) / 2
        draw.text((x, y), line, "white", font, stroke_width=max(2, size // 14), stroke_fill="black")
        y += size * 1.3 + r.randrange(20, 140)
    return image


def photo(lines):
    """A photo of a screen, taken at an angle."""
    screen = app(lines)
    width, height = screen.size
    lean = lambda size: r.uniform(-0.07, 0.07) * size  # noqa: E731
    corners = [(0, 0), (width, 0), (width, height), (0, height)]
    source = [(x + lean(width), y + lean(height)) for x, y in corners]
    rows, target = [], []
    for (x, y), (u, v) in zip(corners, source, strict=True):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        target += [u, v]
    matrix = np.linalg.solve(np.array(rows, float), np.array(target, float))
    image = screen.transform(screen.size, Image.PERSPECTIVE, matrix, Image.BICUBIC, fillcolor=(60, 52, 45))
    image = image.filter(ImageFilter.GaussianBlur(r.uniform(0.5, 1.3)))
    pixels = np.asarray(image, np.float32)
    light = np.linspace(r.uniform(0.5, 1), r.uniform(0.5, 1), width)[None, :, None]
    pixels = pixels * light + r.uniform(5, 35) + noise.normal(0, r.uniform(2, 8), pixels.shape)
    return Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8))


def reposted(lines):
    """Shrunk and compressed several times."""
    image = app(lines)
    for _ in range(3):
        scale = r.uniform(0.8, 0.95)
        image = image.resize((int(image.width * scale), int(image.height * scale)), Image.BILINEAR)
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=r.randrange(18, 45))
        image = Image.open(buffer).convert("RGB")
    return image


def fancy(lines):
    """A poster in a decorative font."""
    return app(lines, decorative)


def tilted(lines):
    image = app(lines)
    angle = r.choice([-1, 1]) * r.uniform(5, 15)
    return image.rotate(angle, Image.BICUBIC, True, fillcolor=image.getpixel((2, 2)))


def main():
    folder = Path(sys.argv[1])
    folder.mkdir()
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    truth = {}
    for kind in (app, chat, meme, photo, reposted, fancy, tilted):
        for number in range(count):
            lines = r.choice(scams if number % 2 == 0 else normal).split("|")
            name = f"{kind.__name__}-{number:03}.{r.choice(['jpg', 'png'])}"
            kind(lines).save(folder / name, quality=r.randrange(60, 95))
            truth[name] = "\n".join(lines)
    (folder / "truth.json").write_text(json.dumps(truth, indent=1))


main()
