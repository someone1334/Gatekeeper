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

RUN useradd --system gatekeeper \
    && mkdir data \
    && chown gatekeeper data
USER gatekeeper

CMD ["python", "main.py"]
