FROM rust:1-slim-bookworm AS reader

WORKDIR /build
COPY rust/Cargo.toml rust/Cargo.lock rust/build.rs ./
COPY rust/src ./src
RUN mkdir examples && touch examples/bench.rs examples/accuracy.rs \
    && cargo build --release --locked --bin gatekeeper-read

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py database.py matcher.py bannedterms.json ./
COPY --from=reader /build/target/release/gatekeeper-read ./rust/target/release/

RUN useradd --system gatekeeper
USER gatekeeper

CMD ["python", "main.py"]
