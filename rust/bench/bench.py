"""Compares the Python and Rust versions on the images in test-images/.

Run it from the Python version's virtual environment, on an idle computer:
    python rust/bench/bench.py [rounds]
"""

import json
import random
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))

import main as bot  # noqa: E402

images = sorted(path for path in (root / "test-images").rglob("*.*") if path.is_file())
images = [path for path in images if not path.name.startswith(".")]


class RustSide:
    def __init__(self):
        manifest = ["--manifest-path", str(root / "rust/Cargo.toml")]
        subprocess.run(
            ["cargo", "build", "--release", "--quiet", "--example", "bench"]
            + ["--features", "tesseract", *manifest],
            check=True,
        )
        self.process = subprocess.Popen(
            [root / "rust/target/release/examples/bench"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        self.loadTimes = json.loads(self.process.stdout.readline())

    def ask(self, kind, value):
        self.process.stdin.write(json.dumps({kind: value}) + "\n")
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())


def timed(function, *arguments):
    started = time.perf_counter()
    result = function(*arguments)
    return time.perf_counter() - started, result


def pythonCheck(text):
    result = bot.termMatcher.check(text)
    return [result.strong, result.weak, result.action, result.flagged]


def randomTexts(count):
    """Texts made of whole, broken up and spaced out terms, and odd characters."""
    source = random.Random(1)
    matcher = bot.termMatcher
    terms = [*matcher.strong, *matcher.weak, *matcher.action]
    fillers = [*" \n\t\f\x1c\x85\u00a0\u200b_-.,!9²½éß", "İ", "Σ", "\u0301", "語", "up", "s"]

    def piece():
        term = source.choice(terms)
        kind = source.randrange(6)
        if kind == 0:
            term = term.replace(" ", "")
        elif kind == 1:
            term = source.choice([" ", "\n", "  ", "\x1f"]).join(term.replace(" ", ""))
        elif kind == 2:
            term = term[: source.randrange(1, len(term) + 1)]
        elif kind == 3:
            term = term.upper()
        elif kind == 4:
            term = term.replace(" ", source.choice(["  ", "\n", "\x1d", "-"]))
        return term + "".join(source.choices(fillers, k=source.randrange(3)))

    return [
        "".join(piece() for _ in range(source.randrange(1, 9))) for _ in range(count)
    ]


def main():
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    rust = RustSide()

    times = {"python": {}, "tesseract": {}, "read": {}}
    texts = {}
    wrong = {name: [] for name in times}
    # The versions take turns, so that a slow moment doesn't hit only one.
    for _ in range(rounds):
        for path in images:
            data = path.read_bytes()
            seconds, text = timed(bot.extractText, data)
            times["python"].setdefault(path, []).append(seconds)
            texts["python", path] = text
            for name in ("tesseract", "read"):
                answer = rust.ask(name, str(path))
                times[name].setdefault(path, []).append(answer["seconds"])
                texts[name, path] = answer["text"]
    for (name, path), text in texts.items():
        if pythonCheck(text)[3] != (path.parent.name == "should-flag"):
            wrong[name].append(path.name)

    print(f"Reading one image ({len(images)} images, {rounds} rounds, in ms)")
    print(f"  {'':22}{'median':>8}{'mean':>8}{'slowest':>9}")
    for name, label in (
        ("python", "Python bot"),
        ("tesseract", "Rust with Tesseract"),
        ("read", "Rust with own reader"),
    ):
        perImage = [statistics.median(values) * 1000 for values in times[name].values()]
        print(
            f"  {label:22}{statistics.median(perImage):8.1f}"
            f"{statistics.mean(perImage):8.1f}{max(perImage):9.1f}"
        )
    print("\nWrong verdicts")
    for name, names in wrong.items():
        print(f"  {name}: {len(names)} of {len(images)} {', '.join(names)}")

    data = [path.read_bytes() for path in images]
    paths = [str(path) for path in images]
    pythonBatch, rustBatch = [], []
    with ThreadPoolExecutor(2) as pool:
        for _ in range(rounds):
            pythonBatch.append(timed(lambda: list(pool.map(bot.extractText, data)))[0])
            rustBatch.append(rust.ask("batch", paths)["seconds"])
    print("\nImages per second with 2 at a time")
    print(f"  Python {len(images) / statistics.median(pythonBatch):.1f}")
    print(f"  Rust   {len(images) / statistics.median(rustBatch):.1f}")

    realTexts = [texts["python", path] for path in images]
    repeats = 100

    def checkAll():
        for _ in range(repeats):
            for text in realTexts:
                bot.termMatcher.check(text)

    checks = repeats * len(realTexts)
    pythonMatch = statistics.median(timed(checkAll)[0] for _ in range(5)) / checks
    rustMatch = (
        statistics.median(
            rust.ask("time", [realTexts, repeats])["seconds"] for _ in range(5)
        )
        / checks
    )
    print("\nMatching the text of one image (in µs)")
    print(f"  Python {pythonMatch * 1e6:.1f}")
    print(f"  Rust   {rustMatch * 1e6:.1f}")

    print("\nLoading once at startup (Rust, in ms)")
    print(f"  Banned terms {rust.loadTimes['matcherLoad'] * 1000:.1f}")
    print(f"  Own reader   {rust.loadTimes['readerLoad'] * 1000:.1f}")

    samples = realTexts + randomTexts(20_000)
    different = [
        text
        for text, answer in zip(samples, rust.ask("check", samples), strict=True)
        if pythonCheck(text) != answer
    ]
    print(f"\nMatcher results that differ: {len(different)} of {len(samples)} texts")
    for text in different[:5]:
        print(f"    {text!r}")


if __name__ == "__main__":
    main()
