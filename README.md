# Gatekeeper

A Discord bot that removes scam images. It reads the text in posted images with OCR (Tesseract or a built-in Rust reader), deletes messages that look like scams, and can kick or ban repeat offenders.

## How it works

For every image posted in a server, including forwarded ones, Gatekeeper:

1. Reads the text in the image and checks it against `bannedterms.json`.
2. Deletes the message if it matches.
3. Posts a notice in your detection channel and sends the author a warning by DM.
4. Saves the detection, then kicks or bans the author if they've reached your limit.

Messages from bots and webhooks are ignored. Images over 25 MB or 50 megapixels are skipped, only the first frame of a GIF is read, and images that are only linked aren't scanned.

## Commands

All of them need the Administrator permission.

| Command | Description |
|---|---|
| `/setdetectionchannel channel` | Where notices are posted. Until it's set, they go to the channel the image was in. |
| `/setaction action threshold` | Delete only, kick or ban once a user has `threshold` detections in this server. Until it's set, messages are only deleted. |
| `/testdetection image` | Shows whether an image would be flagged, which terms matched and the text found. Only you see the reply, and nothing is deleted or saved. |

OCR and word lists make mistakes. Start with delete only, and use a threshold above 1 for kicks and bans.

## Setup

### 1. Create the bot

1. Create an application in the [Discord Developer Portal](https://discord.com/developers/applications).
2. Under **Bot**, copy the token and turn on **Message Content Intent**.
3. Under **OAuth2 → URL Generator**, pick the `bot` and `applications.commands` scopes and these permissions: View Channels, Send Messages, Send Messages in Threads, Manage Messages, Kick Members, Ban Members.
4. Open the generated URL to invite it. To kick or ban someone, the bot's role must be above theirs.

### 2. Configure it

```bash
cp .env.example .env   # set DISCORD_BOT_TOKEN
```

| Variable | Required | Description |
|---|---|---|
| `DISCORD_BOT_TOKEN` | yes | Your bot's token |
| `MONGODB_URI` | no | Store detections and settings in MongoDB |
| `MONGODB_DB` | no | MongoDB database name. Default: `gatekeeper` |
| `OCR_ENGINE` | no | What reads the images: `tesseract` or `rust`. Default: `tesseract` |

Without `MONGODB_URI`, no database is used. Detection counts and server settings are kept in memory, so they reset when the bot restarts and you need to run `/setdetectionchannel` and `/setaction` again.

The `rust` engine is this project's own reader. It's faster and reads most screenshots and photos of screens better, but is worse at decorative fonts and outlined text, only reads English, and can't open AVIF or JPEG 2000 images. See [the comparison](rust/README.md#compared-with-tesseract). Restart the bot after changing the engine. With Docker, create the container again, because it only reads `.env` when it's created.

### 3. Run it

With Docker (the image includes both engines):

```bash
docker build -t gatekeeper .
docker run -d --name gatekeeper --env-file .env gatekeeper
```

Without Docker, you need Python 3.12+ and, for the default engine, [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html) on your `PATH`:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

For `OCR_ENGINE=rust` you don't need Tesseract. Install [Rust](https://rustup.rs) and build the reader before starting the bot, and again whenever its code changes:

```bash
cargo build --release --manifest-path rust/Cargo.toml
```

## Banned terms

Edit `bannedterms.json` and restart the bot (rebuild the image if you use Docker). Use `/testdetection` to check the result.

- `strong`: one match is enough, even inside a longer word. Use it for names that rarely come up in your server.
- `weak`: ordinary words that scams use. They match at the start of a word, so `beat` matches "beats" but not "upbeat".
- `weakThreshold`: how many different weak terms must appear in the same image.
- `action`: wording that speaks to the reader, like "your", "sign up" or "promo code". Weak terms only count if at least one of these is also in the image, so most news about crypto or scams isn't removed. Leave the list empty to turn this off.

Matching ignores case, and spaces are optional: `mr beast` also matches "MrBeast".

## Stored data

Without MongoDB, only detection counts per user and server are kept, in memory.

With MongoDB, each detection stores the user's ID and name, the server and channel, the message text, all text read from the image, the attachment's URL and filename, the matched terms and the time. Images themselves aren't stored, and neither is anything about messages that aren't flagged.

Records are kept until you delete them, from the `flaggedmessages` collection. Notices also show how many detections a user has across every server your bot is in. If you run the bot for other people, tell them about this.

## Tests

The tests need the packages from `requirements.txt`, so run them in the virtual environment from [Run it](#3-run-it):

```bash
source .venv/bin/activate
python -m unittest
```

If you see `ModuleNotFoundError: No module named 'discord'`, the virtual environment isn't active or the packages aren't installed in it.

Some tests are skipped unless you set them up:

- The Tesseract test needs Tesseract on your `PATH`.
- The Rust reader tests need the reader to be built.
- The MongoDB tests need `TEST_MONGODB_URI`. They use a temporary database and delete it afterwards.

`test-images/` has sample images to try with `/testdetection`, sorted by whether they should be flagged. The unit tests don't use them.

## License

MIT. See [LICENSE](LICENSE).
