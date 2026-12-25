FROM python:3.12-slim

# Native libraries used by onnxruntime and livekit.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Sentence splitting for speech. Without this the voice library downloads it at startup.
RUN python -m nltk.downloader -d /usr/local/share/nltk_data punkt_tab \
    && python -c "import nltk; nltk.data.find('tokenizers/punkt_tab')"

COPY main.py config.py ./
COPY app ./app
COPY migrations ./migrations

# /data holds the SQLite database: mount a volume there to keep it.
RUN useradd --create-home appuser && mkdir /data && chown appuser /data
USER appuser

# One worker: the signaling socket and the local scheduler live in the process.
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8001} --workers 1"]
