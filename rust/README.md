# Gatekeeper core in Rust

The banned term matcher from the Python bot, and a new reader that finds the text in images without Tesseract. There is no Discord connection or storage yet, so the Python version is still the one to run. It uses this reader if you set `OCR_ENGINE=rust` in `.env`, by running `gatekeeper-read`, which takes an image on standard input and prints its text.

## Build

You only need Rust:

```bash
cd rust
cargo test --release
cargo run --release -- ../bannedterms.json ../test-images/should-flag/*
```

The second command shows whether each image would be flagged, like `/testdetection`.

## How the reader works

1. `src/decode.rs` decodes the image, refusing any over 50 megapixels.
2. `src/reader/finder.rs` looks for lines of text: rows of similar sized marks that are brighter or darker than what's around them. It does this at several scales, to find both small and large text.
3. `src/reader/network.rs` straightens each line and runs a small neural network on it, which gives the characters. Lines it's unsure about are dropped.

The network is `src/reader/weights.bin` (1 MB). `training/train.py` trained it from scratch in 25 minutes on an M5 Pro, using only text it draws itself in macOS fonts. It never saw the sample images or the banned terms.

## Compared with Tesseract

On an Apple M5 Pro with Tesseract 5.5.4:

| | Python bot | Rust with Tesseract | Rust with own reader |
|---|---|---|---|
| Read one image (median) | 97 ms | 59 ms | 21 ms |
| Read one image (mean) | 117 ms | 73 ms | 25 ms |
| Images per second, 2 at a time | 16 | | 79 |
| Sample images with a wrong verdict | 0 of 39 | 1 of 39 | 0 of 39 |
| Words read exactly, on 100 drawn images | | 84.7% | 96.7% |

The sample images were used while building the reader, so they flatter it. The 100 drawn images weren't, and use fonts it wasn't trained on, but they are simple. Neither says how well it does on real posts.

On 280 harder images, 40 of each kind, neither reader flagged any of the 140 harmless ones. They differ in the words read and the scams missed:

| | Own reader: words | Scams missed | Tesseract: words | Scams missed |
|---|---|---|---|---|
| Apps and websites | 98.7% | 0 of 20 | 81.8% | 1 of 20 |
| Small chat text | 97.2% | 0 of 20 | 87.9% | 4 of 20 |
| Photos of screens | 96.2% | 1 of 20 | 59.6% | 4 of 20 |
| Tilted 5 to 15 degrees | 93.7% | 2 of 20 | 29.0% | 16 of 20 |
| Reposted, low quality | 87.4% | 2 of 20 | 62.6% | 7 of 20 |
| Decorative fonts | 38.0% | 14 of 20 | 59.1% | 5 of 20 |
| Outlined text on a busy photo | 26.8% | 17 of 20 | 9.9% | 19 of 20 |

To run the comparisons you also need `pkg-config` and Tesseract 5 with its development files (`brew install tesseract pkgconf`). The first needs the Python version's virtual environment, and the others need Pillow and numpy:

```bash
python rust/bench/bench.py

python rust/training/make_test_images.py /tmp/drawn 100
cargo run --release --manifest-path rust/Cargo.toml --features tesseract --example accuracy /tmp/drawn

python rust/training/make_hard_images.py /tmp/hard
cargo run --release --manifest-path rust/Cargo.toml --features tesseract --example accuracy /tmp/hard
```

## Limits

- It only reads English letters, digits, common symbols, £ and €. Accented letters and other alphabets come out wrong or not at all.
- Outlined text, as in memes, and handwritten or decorative fonts are often misread. The network wasn't trained on them.
- AVIF and JPEG 2000 images aren't supported.
