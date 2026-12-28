"""Draws a set of screenshots with known text, to compare readers on images that
weren't used while building them. Uses fonts that train.py doesn't train on.
    python rust/training/make_test_images.py <new folder> [count]
"""

import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

r = random.Random(77)
fonts = [
    ("/System/Library/Fonts/Avenir.ttc", 0),
    ("/System/Library/Fonts/Supplemental/Trebuchet MS.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Trebuchet MS Bold.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Athelas.ttc", 0),
    ("/System/Library/Fonts/Supplemental/Skia.ttf", 0),
]
scam = """MrBeast is giving away $5,000 to fans
Kai Cenat casino event is live
Claim your free crypto bonus today
Enter code LUCKY77 for free spins
Withdraw instantly to your wallet
Deposit $20 and receive $400 back
Your account balance: $3,184.20
Free Nitro for one year
Get 15% rakeback every week
Withdrawal successful: 0.45 BTC
Connect wallet to receive the airdrop
Sign up and claim your reward
Bitcoin jackpot ends in 2 hours""".split("\n")
normal = """Meeting moved to 3:30 in the library
Can someone review my pull request?
The new map looks amazing tonight
Total for two tickets: $38.50
Weather: 14 degrees and light rain
Remember to water the plants on Friday
Patch 4.12 fixes the audio bug
Who wants to play ranked later?
Chapter 7 covers the French Revolution
Bake at 180 for 25 minutes
Train leaves from platform 9
Happy birthday Joanna, see you soon
Battery at 64%, two hours left
My keyboard finally arrived today
Section B is due before the holidays""".split("\n")


def wrapped(draw, text, font, width):
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if draw.textlength(longer, font) > width and lines[-1]:
            lines.append(word)
        else:
            lines[-1] = longer
    return lines


def draw_image(isScam):
    width, height = r.choice([(720, 1280), (1280, 720), (1000, 700), (900, 900)])
    dark = r.random() < 0.5
    shade = r.randrange(0, 50) if dark else r.randrange(215, 256)
    back = tuple(min(255, max(0, shade + r.randrange(-12, 13))) for _ in range(3))
    ink = (235, 238, 245) if dark else (25, 28, 40)
    image = Image.new("RGB", (width, height), back)
    draw = ImageDraw.Draw(image)
    path, index = r.choice(fonts)
    size = r.choice([15, 18, 22, 27, 34])
    lines = r.sample(scam, 5) + r.sample(normal, 1) if isScam else r.sample(normal, 6)
    y, text = r.randrange(20, 60), []
    for number, line in enumerate(lines):
        font = ImageFont.truetype(path, size * 2 if number == 0 else size, index=index)
        pieces = wrapped(draw, line, font, width - 160)
        tall = int(font.size * 1.3)
        if y + tall * len(pieces) + 40 > height:
            break
        style = r.random()
        x = r.randrange(24, 100)
        colour = ink
        if style < 0.3:
            box = tuple(r.randrange(20, 150) for _ in range(3))
            right = x + max(draw.textlength(piece, font) for piece in pieces) + 14
            draw.rounded_rectangle((x - 14, y - 9, right, y + tall * len(pieces) + 9), 9, box)
            colour = "white"
        elif style < 0.45:
            draw.ellipse((x, y, x + tall, y + tall), tuple(r.randrange(60, 220) for _ in "rgb"))
            x += tall + 12
        for piece in pieces:
            draw.text((x, y), piece, colour, font)
            text.append(piece)
            y += tall
        y += r.randrange(20, 50)
    damage = r.random()
    if damage < 0.2:
        image = image.rotate(r.uniform(-4, 4), Image.BICUBIC, True, fillcolor=back)
    elif damage < 0.35:
        image = image.filter(ImageFilter.GaussianBlur(size / 25))
    elif damage < 0.5:
        image = image.resize((width * 2 // 3, height * 2 // 3), Image.LANCZOS)
    return image, " ".join(text)


def main():
    folder = Path(sys.argv[1])
    folder.mkdir()
    truth = {}
    for number in range(int(sys.argv[2]) if len(sys.argv) > 2 else 60):
        image, text = draw_image(number % 2 == 0)
        name = f"{number:03}.{'jpg' if r.random() < 0.5 else 'png'}"
        image.save(folder / name, quality=r.randrange(35, 95))
        truth[name] = text
    (folder / "truth.json").write_text(json.dumps(truth, indent=1))


main()
