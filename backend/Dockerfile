FROM python:3.12-slim

# Native libraries used by onnxruntime and livekit.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py config.py ./
COPY app ./app

RUN useradd --create-home appuser
USER appuser

# One worker: the signaling socket and the local scheduler live in the process.
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8001} --workers 1"]
