from __future__ import annotations

import asyncio
import hmac
import io
import os
import subprocess
import wave
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from starlette.responses import Response

from piper_tts import PiperVoice, SynthesisConfig

MODEL_PATH = Path(os.getenv("PIPER_MODEL_PATH", "/models/ru_RU-dmitri-medium.onnx"))
API_KEY = os.getenv("VOICE_API_KEY", "")
VOICE_NAME = os.getenv("PIPER_VOICE_NAME", "ru_RU-dmitri-medium")
MAX_TEXT_LENGTH = int(os.getenv("MAX_TEXT_LENGTH", "2500"))
MAX_CONCURRENT_SYNTHESIS = max(1, int(os.getenv("MAX_CONCURRENT_SYNTHESIS", "1")))

voice: PiperVoice | None = None
synthesis_slots = asyncio.Semaphore(MAX_CONCURRENT_SYNTHESIS)


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2500)
    voice: str | None = None


def require_key(authorization: str | None) -> None:
    if not API_KEY:
        raise HTTPException(status_code=503, detail="voice service is not configured")
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied, API_KEY):
        raise HTTPException(status_code=401, detail="unauthorized")


def synthesize_mp3(text: str) -> bytes:
    if voice is None:
        raise RuntimeError("voice model is not loaded")

    wav_buffer = io.BytesIO()
    config = SynthesisConfig(
        volume=1.0,
        length_scale=0.96,
        noise_scale=0.5,
        noise_w_scale=0.333,
        normalize_audio=True,
        sentence_silence=0.12,
    )
    with wave.open(wav_buffer, "wb") as wav_file:
        voice.synthesize_wav(text, wav_file, syn_config=config)

    result = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "wav", "-i", "pipe:0",
            "-vn", "-codec:a", "libmp3lame", "-b:a", "64k",
            "-ar", "22050", "-ac", "1", "-f", "mp3", "pipe:1",
        ],
        input=wav_buffer.getvalue(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=45,
        check=False,
    )
    if result.returncode != 0 or not result.stdout:
        detail = result.stderr.decode("utf-8", errors="replace")[-500:]
        raise RuntimeError(f"MP3 encoding failed: {detail}")
    return result.stdout


@asynccontextmanager
async def lifespan(_: FastAPI):
    global voice
    if len(API_KEY) < 32:
        raise RuntimeError("VOICE_API_KEY must contain at least 32 characters")
    if not MODEL_PATH.is_file():
        raise RuntimeError(f"Piper model not found: {MODEL_PATH}")
    voice = await asyncio.to_thread(PiperVoice.load, str(MODEL_PATH))
    yield
    voice = None


app = FastAPI(title="Kumar Voice Server", version="1.0.0", lifespan=lifespan)


@app.get("/health")
async def health():
    return {"ok": voice is not None, "engine": "piper", "voice": VOICE_NAME}


@app.get("/v1/voices")
async def voices(authorization: str | None = Header(default=None)):
    require_key(authorization)
    return {
        "default": VOICE_NAME,
        "voices": [
            {"id": "ru_RU-dmitri-medium", "language": "ru-RU", "label": "Dmitri, Russian male"},
        ],
    }


@app.post("/v1/tts")
async def tts(
    payload: TTSRequest,
    authorization: str | None = Header(default=None),
):
    require_key(authorization)
    text = " ".join(payload.text.split()).strip()
    if not text:
        raise HTTPException(status_code=400, detail="empty text")
    if len(text) > MAX_TEXT_LENGTH:
        raise HTTPException(status_code=413, detail="text too long")
    if payload.voice and payload.voice != VOICE_NAME:
        raise HTTPException(status_code=400, detail="unsupported voice")

    try:
        await asyncio.wait_for(synthesis_slots.acquire(), timeout=20)
    except TimeoutError:
        raise HTTPException(status_code=429, detail="voice queue is busy")

    try:
        audio = await asyncio.to_thread(synthesize_mp3, text)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="synthesis failed") from exc
    finally:
        synthesis_slots.release()

    return Response(
        content=audio,
        media_type="audio/mpeg",
        headers={
            "Cache-Control": "no-store",
            "X-Kumar-Voice": VOICE_NAME,
        },
    )
