FROM python:3.12-bookworm AS build

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    CMAKE_BUILD_PARALLEL_LEVEL=2

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake ninja-build git pkg-config \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PIPER_MODEL_PATH=/models/ru_RU-dmitri-medium.onnx \
    PIPER_VOICE_NAME=ru_RU-dmitri-medium

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg curl libstdc++6 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /install /usr/local
WORKDIR /app
COPY app.py .

RUN mkdir -p /models && \
    python -m piper_tts.download_voices ru_RU-dmitri-medium --data-dir /models && \
    test -s /models/ru_RU-dmitri-medium.onnx && \
    test -s /models/ru_RU-dmitri-medium.onnx.json

EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
