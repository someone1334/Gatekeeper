"""Trains the network that src/reader/ uses to read lines of text.

It learns only from text drawn here with the fonts in macOS. Neither the sample
images nor the banned terms are used. Needs torch, numpy and Pillow:
    python rust/training/train.py rust/src/reader/weights.bin [minutes]
"""

import io
import random
import re
import string
import sys
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from torch import nn

height = 32
charset = "".join(chr(code) for code in range(32, 127)) + "£€"
batchSize = 128

common = """Helvetica.ttc HelveticaNeue.ttc SFNS.ttf SFNSRounded.ttf SFNSItalic.ttf SFCompact.ttf
Arial.ttf Arial@Bold.ttf Arial@Italic.ttf Arial@Bold@Italic.ttf Arial@Black.ttf Impact.ttf
Verdana.ttf Verdana@Bold.ttf Tahoma.ttf Tahoma@Bold.ttf Avenir@Next.ttc LucidaGrande.ttc
SFNSMono.ttf Menlo.ttc Seravek.ttc PTSans.ttc Galvji.ttc""".split()
others = """Arial@Narrow.ttf Arial@Narrow@Bold.ttf Arial@Rounded@Bold.ttf AmericanTypewriter.ttc
Andale@Mono.ttf Baskerville.ttc Charter.ttc Cochin.ttc Comic@Sans@MS.ttf Comic@Sans@MS@Bold.ttf
Courier@New.ttf Courier@New@Bold.ttf DIN@Alternate@Bold.ttf DIN@Condensed@Bold.ttf Didot.ttc
Futura.ttc Georgia.ttf Georgia@Bold.ttf Georgia@Italic.ttf GillSans.ttc Iowan@Old@Style.ttc
Microsoft@Sans@Serif.ttf PTMono.ttc PTSerif.ttc Rockwell.ttc STIXTwoText.ttf SuperClarendon.ttc
Times@New@Roman.ttf Times@New@Roman@Bold.ttf Times@New@Roman@Italic.ttf Monaco.ttf Geneva.ttf
Avenir@Next@Condensed.ttc Optima.ttc Palatino.ttc NewYork.ttf MarkerFelt.ttc Chalkboard.ttc
Noteworthy.ttc""".split()
# Never trained on, to measure how well it reads fonts it hasn't seen.
heldOut = "Avenir.ttc Trebuchet@MS.ttf Trebuchet@MS@Bold.ttf Athelas.ttc Skia.ttf".split()


def fontPaths(names):
    folders = [Path("/System/Library/Fonts"), Path("/System/Library/Fonts/Supplemental")]
    names = [name.replace("@", " ") for name in names]
    return [str(d / name) for name in names for d in folders if (d / name).exists()]


def loadWords():
    import pydoc_data.topics as topics

    prose = re.findall(r"[A-Za-z][a-z']+[.,:;!?]?", " ".join(topics.topics.values()))
    dictionary = Path("/usr/share/dict/words").read_text().split()
    return prose, dictionary


class Generator:
    def __init__(self, seed, fonts=None):
        self.random = random.Random(seed)
        self.noise = np.random.default_rng(seed)
        self.common = fonts or fontPaths(common)
        self.others = fonts or fontPaths(others)
        self.prose, self.dictionary = loadWords()
        self.cache = {}

    def font(self, size):
        r = self.random
        path = r.choice(self.common if r.random() < 0.65 else self.others)
        key = (path, size, r.randrange(8))
        if key not in self.cache:
            index = 0
            if path.endswith(".ttc"):
                for index in range(key[2], -1, -1):
                    try:
                        ImageFont.truetype(path, size, index=index)
                        break
                    except OSError:
                        continue
            font = ImageFont.truetype(path, size, index=index)
            try:
                names = font.get_variation_names()
                font.set_variation_by_name(names[key[2] % len(names)])
            except OSError:
                pass
            if len(self.cache) > 600:
                self.cache.clear()
            # Some faces in a font file have no Latin letters.
            missing = bytes(font.getmask("\U0010fffe"))
            usable = all(bytes(font.getmask(c)) != missing for c in "aR5$£")
            self.cache[key] = font if usable else None
        return self.cache[key] or self.font(size)

    def token(self):
        r = self.random
        kind = r.random()
        if kind < 0.5:
            return r.choice(self.prose)
        if kind < 0.75:
            return r.choice(self.dictionary)
        if kind < 0.83:
            letters = string.ascii_letters + string.digits + "_"
            return "".join(r.choices(letters, k=r.randrange(2, 11)))
        if kind < 0.93:
            number = r.choice(
                [
                    f"{r.randrange(10 ** r.randrange(1, 7)):,}",
                    f"{r.random() * 10 ** r.randrange(1, 5):,.2f}",
                    f"{r.randrange(24)}:{r.randrange(60):02}",
                    f"20{r.randrange(100):02}-{r.randrange(13):02}-{r.randrange(32):02}",
                    f"{r.randrange(101)}%",
                    f"{r.random() * 10:.1f}{r.choice('KMB')}",
                ]
            )
            return r.choice(["", "", "$", "$", "£", "€", "+", "-", "+$", "#", "x"]) + number
        if kind < 0.97:
            word = r.choice(self.dictionary).lower()
            return r.choice([f"@{word}", f"{word}.com", f"www.{word}.net", f"#{word}", f"/{word}"])
        return "".join(r.choices(string.punctuation, k=r.randrange(1, 4)))

    def text(self):
        r = self.random
        tokens = [self.token() for _ in range(r.choice([1, 1, 2, 2, 3, 4, 5, 6]))]
        case = r.random()
        if case < 0.22:
            tokens = [token.upper() for token in tokens]
        elif case < 0.42:
            tokens = [token[:1].upper() + token[1:] for token in tokens]
        elif case < 0.5:
            # Joined names such as MrBeast.
            tokens = ["".join(t[:1].upper() + t[1:] for t in tokens[:2]), *tokens[2:]]
        return " ".join(tokens)[:44].strip()

    def background(self, size, base):
        r = self.random
        width, tall = size
        if r.random() < 0.6:
            return np.full((tall, width), base, np.float32)
        x = np.linspace(-0.5, 0.5, width, dtype=np.float32)[None]
        y = np.linspace(-0.5, 0.5, tall, dtype=np.float32)[:, None]
        return base + x * r.uniform(-50, 50) + y * r.uniform(-25, 25)

    def shapes(self, draw, box, level):
        """Icons and other marks that aren't text."""
        r = self.random
        x0, y0, x1, y1 = box
        for _ in range(r.randrange(1, 5)):
            points = [(r.uniform(x0, x1), r.uniform(y0, y1)) for _ in range(r.randrange(2, 7))]
            kind = r.randrange(3)
            if kind == 0:
                draw.line(points, level, r.randrange(1, 5))
            elif kind == 1:
                draw.polygon(points, level)
            else:
                (a, b), (c, d) = points[:2]
                corners = (min(a, c), min(b, d), max(a, c) + 1, max(b, d) + 1)
                draw.ellipse(corners, level if r.random() < 0.5 else None, level)

    def sample(self):
        r = self.random
        size = int(10 * (4.8 ** r.random()))
        font = self.font(size)
        isText = r.random() > 0.05
        text = self.text() if isText else ""
        margin = size
        left, top, right, bottom = font.getbbox(text or "Shapes")
        spacing = r.uniform(-0.03, 0.12) * size if r.random() < 0.15 else 0
        # Programs space words differently, and some fonts have narrow spaces.
        gap = font.getlength(" ") * (r.uniform(0.6, 1.5) if r.random() < 0.5 else 1)
        extra = max(0, spacing) * len(text) + gap * text.count(" ")
        width = int(right - left + extra) + 2 * margin
        tall = int(bottom - top) + 2 * margin

        mask = Image.new("L", (width, tall))
        draw = ImageDraw.Draw(mask)
        origin = (margin - left, margin - top)
        if not isText:
            self.shapes(draw, (margin, margin, width - margin, tall - margin), 255)
        else:
            x = origin[0]
            for word in text.split(" "):
                for part in word if spacing else [word]:
                    draw.text((x, origin[1]), part, 255, font)
                    x += font.getlength(part) + spacing
                x += gap
        box = mask.getbbox()
        if box is None:
            return self.sample()
        around = Image.new("L", mask.size)
        if r.random() < 0.3:
            # Lines above and below, and icons beside the text.
            draw = ImageDraw.Draw(around)
            apart = r.uniform(0.25, 0.6) * size
            other = self.text()
            otherBox = font.getbbox(other)
            draw.text((margin, box[3] + apart - otherBox[1]), other, 255, font)
            draw.text((margin, box[1] - apart - otherBox[3]), other, 255, font)
            if r.random() < 0.3:
                self.shapes(draw, (0, box[1], margin * 0.7, box[3]), 255)

        angle = r.gauss(0, 1.2) if r.random() < 0.4 else 0
        shear = r.uniform(-0.12, 0.12) if r.random() < 0.2 else 0
        if angle or shear:
            tilt = np.tan(np.radians(angle))
            matrix = (1, shear, -shear * tall / 2, tilt, 1, -tilt * width / 2)
            mask, around = (
                layer.transform(layer.size, Image.AFFINE, matrix, Image.BILINEAR)
                for layer in (mask, around)
            )
            box = mask.getbbox() or box

        # The text always ends up brighter: the reader inverts dark text.
        contrast = r.uniform(35, 255) if r.random() < 0.5 else r.uniform(120, 255)
        low = r.uniform(0, 255 - contrast)
        image = self.background(mask.size, low)
        ink = np.asarray(mask, np.float32) / 255
        if r.random() < 0.12:
            shift = max(1, size // r.randrange(8, 20))
            shadow = np.roll(ink, (shift, r.choice([0, shift])), (0, 1))
            image = image * (1 - shadow * r.uniform(0.3, 1))
        image = image + (low + contrast - image) * np.maximum(ink, np.asarray(around) / 255)
        picture = Image.fromarray(np.clip(image, 0, 255).astype(np.uint8))
        if r.random() < 0.35:
            picture = picture.filter(ImageFilter.GaussianBlur(r.uniform(0.2, 0.055 * size)))
        if r.random() < 0.35:
            buffer = io.BytesIO()
            picture.save(buffer, "JPEG", quality=r.randrange(25, 95))
            picture = Image.open(buffer)
        pixels = np.asarray(picture, np.float32)
        if r.random() < 0.25:
            pixels = pixels + self.noise.normal(0, r.uniform(1, 9), pixels.shape)

        # Cut out the line the way the reader does, a little imprecisely.
        left, top, right, bottom = box
        inkHeight = bottom - top
        pad = inkHeight / 6
        jitter = lambda: r.gauss(0, 0.045) * inkHeight  # noqa: E731
        top, bottom = top - pad + jitter(), bottom + pad + jitter()
        left, right = left - pad * r.uniform(0.3, 2), right + pad * r.uniform(0.3, 2)
        columns = round((right - left) * height / (bottom - top) * r.uniform(0.88, 1.12))
        columns = min(max(columns, 8), 640)
        picture = Image.fromarray(pixels.astype(np.float32))
        line = picture.resize(
            (columns, height),
            Image.BILINEAR,
            (max(left, 0), max(top, 0), min(right, width), min(bottom, tall)),
        )
        line = np.asarray(line)
        line = (line - line.mean()) / (line.std() + 4)
        if len(text) * 2 + 1 > columns // 2:
            return self.sample()
        return line, [charset.index(c) + 1 for c in text if c in charset]

    def batch(self, count):
        samples = [self.sample() for _ in range(count)]
        return collate(samples)


def collate(samples):
    width = max(line.shape[1] for line, _ in samples)
    images = np.stack([np.pad(x, ((0, 0), (0, width - x.shape[1])), "edge") for x, _ in samples])
    return (
        torch.from_numpy(images)[:, None],
        torch.tensor([(x.shape[1] + 1) // 2 for x, _ in samples]),
        torch.tensor([label for _, labels in samples for label in labels]),
        torch.tensor([len(labels) for _, labels in samples]),
    )


class Batches(torch.utils.data.IterableDataset):
    def __iter__(self):
        generator = Generator(1000 + torch.utils.data.get_worker_info().id)
        while True:
            # Batches of similar widths waste less work on padding.
            samples = sorted(
                (generator.sample() for _ in range(batchSize * 8)), key=lambda s: s[0].shape[1]
            )
            order = list(range(8))
            generator.random.shuffle(order)
            for i in order:
                yield collate(samples[i * batchSize : (i + 1) * batchSize])


def layer(inputs, outputs, kernel, stride=1, groups=1, padding=None):
    if padding is None:
        padding = (kernel[0] // 2, kernel[1] // 2)
    return nn.Sequential(
        nn.Conv2d(inputs, outputs, kernel, stride, padding, groups=groups, bias=False),
        nn.BatchNorm2d(outputs),
        nn.ReLU(),
    )


class Network(nn.Module):
    """Keep in step with src/reader/network.rs."""

    def __init__(self):
        super().__init__()
        self.shrink = nn.Sequential(
            layer(1, 16, (3, 3), 2),
            layer(16, 16, (3, 3), 1, 16),
            layer(16, 48, (1, 1)),
            layer(48, 48, (3, 3), (2, 1), 48),
            layer(48, 80, (1, 1)),
            layer(80, 80, (3, 3), (2, 1), 80),
            layer(80, 112, (1, 1)),
            layer(112, 176, (4, 1), padding=0),
        )
        self.context = nn.ModuleList(
            nn.Sequential(layer(176, 176, (1, 9), 1, 176), layer(176, 176, (1, 1)))
            for _ in range(4)
        )
        self.classify = nn.Conv2d(176, len(charset) + 1, 1)

    def forward(self, x):
        x = self.shrink(x)
        for block in self.context:
            x = x + block(x)
        return self.classify(x)[:, :, 0].permute(2, 0, 1)


def export(model, path):
    """Writes each layer's weights then biases, with the normalization merged in."""
    parts = []
    modules = [m for m in model.modules() if isinstance(m, (nn.Conv2d, nn.BatchNorm2d))]
    for index, module in enumerate(modules):
        if not isinstance(module, nn.Conv2d):
            continue
        weight = module.weight.detach().cpu()
        if module.bias is None:
            norm = modules[index + 1]
            scale = (norm.weight / (norm.running_var + norm.eps).sqrt()).detach().cpu()
            bias = norm.bias.detach().cpu() - norm.running_mean.cpu() * scale
            weight = weight * scale[:, None, None, None]
        else:
            bias = module.bias.detach().cpu()
        parts += [weight.numpy().ravel(), bias.numpy().ravel()]
    Path(path).write_bytes(np.concatenate(parts).astype("<f4").tobytes())


def decode(scores):
    previous, text = 0, ""
    for best in scores.argmax(1).tolist():
        if best != previous and best:
            text += charset[best - 1]
        previous = best
    return text


def errorRate(model, batches, device):
    def distance(a, b):
        row = list(range(len(b) + 1))
        for i, x in enumerate(a, 1):
            last, row[0] = row[0], i
            for j, y in enumerate(b, 1):
                last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
        return row[-1]

    model.eval()
    wrong = total = 0
    with torch.no_grad():
        for images, widths, labels, lengths in batches:
            scores = model(images.to(device)).cpu()
            start = 0
            for i, (width, length) in enumerate(zip(widths, lengths, strict=True)):
                truth = "".join(charset[c - 1] for c in labels[start : start + length])
                start += length
                wrong += distance(decode(scores[:width, i]), truth)
                total += len(truth)
    model.train()
    return wrong / total


def main():
    output = sys.argv[1]
    seconds = float(sys.argv[2]) * 60 if len(sys.argv) > 2 else 1500
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    torch.manual_seed(1)
    model = Network().to(device)
    print(sum(p.numel() for p in model.parameters()), "parameters", flush=True)
    seen = [Generator(1).batch(64) for _ in range(6)]
    unseen = [Generator(2, fontPaths(heldOut)).batch(64) for _ in range(6)]
    optimizer = torch.optim.AdamW(model.parameters(), 1e-3, weight_decay=0.01)
    loader = torch.utils.data.DataLoader(Batches(), None, num_workers=10, prefetch_factor=6)
    started = lastReport = time.time()
    running = 0
    for step, (images, widths, labels, lengths) in enumerate(loader, 1):
        progress = (time.time() - started) / seconds
        if progress >= 1:
            break
        rate = 3e-3 * min(1, step / 500) * (0.5 + 0.5 * np.cos(np.pi * progress)) + 1e-5
        for group in optimizer.param_groups:
            group["lr"] = rate
        scores = model(images.to(device)).log_softmax(2).cpu()
        loss = nn.functional.ctc_loss(scores, labels, widths, lengths, zero_infinity=True)
        optimizer.zero_grad()
        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), 5)
        optimizer.step()
        running = 0.98 * running + 0.02 * loss.item() if step > 1 else loss.item()
        if time.time() - lastReport > 60:
            lastReport = time.time()
            print(
                f"{progress:4.0%} step {step} loss {running:.3f} wrong characters: "
                f"{errorRate(model, seen, device):.2%}, "
                f"new fonts {errorRate(model, unseen, device):.2%}",
                flush=True,
            )
            export(model, output)
    model.eval()
    export(model, output)
    print(
        f"done: {errorRate(model, seen, device):.2%}, "
        f"new fonts {errorRate(model, unseen, device):.2%}"
    )


if __name__ == "__main__":
    main()
