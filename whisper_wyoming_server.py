#!/usr/bin/env python3
"""Local Wyoming ASR server for the Olive hub (port 10301).

The hub's ASR proxy (port 10300) forwards Wyoming audio events to this
server and speaks the returned transcript.

Two backends are supported, chosen with ``WHISPER_BACKEND``:

* ``faster`` - faster-whisper (CTranslate2, int8). Default on this PC:
  ``tiny`` takes ~1.2 s and ``base`` ~2 s for a 4-7 s clip, roughly half
  the old openai-whisper ``tiny`` latency, with a Silero VAD that drops
  music/TV bleed. ``small`` is more accurate but ~6.5 s, too slow here.
* ``openai`` - the original openai-whisper path (``~/.cache/whisper``).
* ``auto`` (default) - prefer faster-whisper, fall back to openai-whisper
  when faster-whisper is not installed, so a broken install never stops
  voice control.

Configuration (environment variables):
    WHISPER_HOST            listen address, default 127.0.0.1
    WHISPER_PORT            listen port, default 10301
    WHISPER_MODEL           model name, default base (multilingual)
    WHISPER_BACKEND         auto | faster | openai, default auto
    WHISPER_COMPUTE_TYPE    faster-whisper compute type, default int8
    WHISPER_VAD             faster-whisper Silero VAD, default 1
    WHISPER_LOCAL_ONLY      never call HuggingFace at startup, default 1
    WHISPER_LANGUAGE        force a language code (en, it, ...), default auto
    WHISPER_DOWNLOAD_ROOT   openai-whisper cache, default ~/.cache/whisper
    WHISPER_FASTER_ROOT     faster-whisper cache, default ~/.cache/faster-whisper
    WHISPER_PROMPT          vocabulary bias; empty disables it
    WHISPER_TIMEOUT         max seconds per transcription, default 30
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import sys
from typing import Optional

import numpy as np
from wyoming.asr import Transcribe, Transcript
from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.event import Event
from wyoming.server import AsyncEventHandler, AsyncServer

log = logging.getLogger("whisper-wyoming")

HOST = os.getenv("WHISPER_HOST", "127.0.0.1")
PORT = int(os.getenv("WHISPER_PORT", "10301"))
MODEL_NAME = os.getenv("WHISPER_MODEL", "base")
if "--model" in sys.argv:
    MODEL_NAME = sys.argv[sys.argv.index("--model") + 1]
BACKEND = os.getenv("WHISPER_BACKEND", "auto").strip().lower()
COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
VAD = os.getenv("WHISPER_VAD", "1").strip().lower() not in {"0", "false", "no", "off"}
# The models are pre-downloaded into FASTER_ROOT, so a startup check at
# HuggingFace would only add a network dependency (and delay) to voice.
LOCAL_ONLY = os.getenv("WHISPER_LOCAL_ONLY", "1").strip().lower() not in {
    "0", "false", "no", "off"}
LANGUAGE = os.getenv("WHISPER_LANGUAGE", "") or None
DOWNLOAD_ROOT = os.getenv("WHISPER_DOWNLOAD_ROOT", "")
FASTER_ROOT = os.getenv("WHISPER_FASTER_ROOT", "") or os.path.join(
    os.path.expanduser("~"), ".cache", "faster-whisper"
)
TIMEOUT = float(os.getenv("WHISPER_TIMEOUT", "30"))
# Biases the small multilingual model toward Olive's command vocabulary.
# The device always includes the wake word in the transcript.
PROMPT = os.getenv("WHISPER_PROMPT", (
    "Alexa, Olive, clone, clone mode, activate clone mode, timer, alarm, "
    "reminder, weather, radio, music, YouTube, Netflix, kitchen light, "
    "Giulia, Ricky, stop, volume. "
    "Alexa, accendi, spegni, timer, sveglia, promemoria, meteo, radio, "
    "musica, luce della cucina, ferma, volume. "
    "Set alarm for tomorrow at 8 am. Wake me up at 7 tomorrow morning. "
    "Set an alarm for 6 pm. Play Al Jazeera live on YouTube. "
    "Play any Jamaican dancehall music video on YouTube. Turn on the TV."
))

# CTranslate2 keeps mutable decoder state, so never transcribe in parallel.
TRANSCRIBE_LOCK = asyncio.Lock()


class FasterBackend:
    """faster-whisper wrapper exposing the same shape as the openai model."""

    name = "faster-whisper"

    def __init__(self, model) -> None:
        self.model = model

    def transcribe(self, audio: np.ndarray, language: Optional[str],
                   prompt: str) -> str:
        segments, _info = self.model.transcribe(
            audio,
            language=language,
            beam_size=1,
            condition_on_previous_text=False,
            initial_prompt=prompt or None,
            vad_filter=VAD,
            # 250 ms is short enough not to clip a command's first syllable.
            vad_parameters={"min_silence_duration_ms": 250} if VAD else None,
        )
        return " ".join(segment.text.strip() for segment in segments).strip()


class OpenAIBackend:
    """openai-whisper wrapper (original code path)."""

    name = "openai-whisper"

    def __init__(self, model) -> None:
        self.model = model

    def transcribe(self, audio: np.ndarray, language: Optional[str],
                   prompt: str) -> str:
        result = self.model.transcribe(
            audio,
            language=language,
            fp16=False,
            verbose=False,
            condition_on_previous_text=False,
            initial_prompt=prompt or None,
        )
        return str(result.get("text", "")).strip()


def _load_faster():
    from faster_whisper import WhisperModel

    log.info("loading faster-whisper model %r (compute=%s, cache=%s, "
             "local_only=%s)", MODEL_NAME, COMPUTE_TYPE, FASTER_ROOT,
             LOCAL_ONLY)
    model = WhisperModel(
        MODEL_NAME,
        device="cpu",
        compute_type=COMPUTE_TYPE,
        download_root=FASTER_ROOT,
        local_files_only=LOCAL_ONLY,
    )
    log.info("faster-whisper model %r ready (VAD=%s)", MODEL_NAME, VAD)
    return FasterBackend(model)


def _load_openai():
    import whisper

    kwargs = {"device": "cpu", "in_memory": True}
    if DOWNLOAD_ROOT:
        kwargs["download_root"] = DOWNLOAD_ROOT
    log.info("loading openai-whisper model %r (this happens once at startup)",
             MODEL_NAME)
    model = whisper.load_model(MODEL_NAME, **kwargs)
    log.info("openai-whisper model %r ready", MODEL_NAME)
    return OpenAIBackend(model)


def load_model():
    if BACKEND in ("auto", "faster", ""):
        try:
            return _load_faster()
        except Exception as exc:
            if BACKEND == "faster":
                raise
            log.warning(
                "faster-whisper unavailable (%s: %s); falling back to "
                "openai-whisper", type(exc).__name__, exc)
    return _load_openai()


def pcm_to_audio(data: bytes, rate: int, width: int, channels: int) -> np.ndarray:
    """Turn raw Wyoming PCM into mono float32 at Whisper's 16 kHz."""
    if width == 2:
        samples = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        samples = np.frombuffer(data, dtype="<i4").astype(np.float32) / 2147483648.0
    elif width == 1:
        samples = (np.frombuffer(data, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"unsupported audio width: {width}")

    channels = max(1, int(channels))
    if samples.size % channels:
        samples = samples[: samples.size - (samples.size % channels)]
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)

    rate = int(rate) if rate and rate > 0 else 16000
    if rate != 16000 and samples.size > 1:
        count = max(1, int(round(samples.size * 16000.0 / rate)))
        samples = np.interp(
            np.linspace(0, samples.size - 1, count),
            np.arange(samples.size),
            samples,
        ).astype(np.float32)

    return samples


class WhisperEventHandler(AsyncEventHandler):
    """One Wyoming connection: Transcribe, AudioStart+, AudioStop -> Transcript."""

    def __init__(self, reader, writer, model) -> None:
        super().__init__(reader, writer)
        self.model = model
        self.rate = 16000
        self.width = 2
        self.channels = 1
        self.language: Optional[str] = LANGUAGE
        self.chunks: list[bytes] = []

    async def handle_event(self, event: Event) -> bool:
        try:
            if Transcribe.is_type(event.type):
                request = Transcribe.from_event(event)
                if request.language:
                    self.language = request.language
                self.chunks = []
                return True

            if AudioStart.is_type(event.type):
                fmt = AudioStart.from_event(event)
                self.rate, self.width, self.channels = fmt.rate, fmt.width, fmt.channels
                self.chunks = []
                return True

            if AudioChunk.is_type(event.type):
                chunk = AudioChunk.from_event(event)
                self.chunks.append(chunk.audio)
                return True

            if AudioStop.is_type(event.type):
                text = await self._transcribe()
                await self.write_event(Transcript(text=text).event())
                self.chunks = []
                return True

            return True
        except (ConnectionError, OSError):
            return False
        except Exception:
            log.exception("failed to handle Wyoming event %s", event.type)
            return False

    async def _transcribe(self) -> str:
        if not self.chunks:
            log.warning("audio-stop without audio chunks")
            return ""
        audio = pcm_to_audio(
            b"".join(self.chunks), self.rate, self.width, self.channels
        )
        if audio.size < 400:  # less than ~25 ms: almost certainly silence
            log.info("ignoring very short audio (%d samples)", audio.size)
            return ""

        def work() -> str:
            return self.model.transcribe(audio, self.language, PROMPT)

        try:
            async with TRANSCRIBE_LOCK:
                text = await asyncio.wait_for(asyncio.to_thread(work), timeout=TIMEOUT)
        except asyncio.TimeoutError:
            log.warning("transcription timed out after %.1fs", TIMEOUT)
            return ""
        log.info("transcript (%s): %r", self.model.name, text)
        return text


async def serve() -> None:
    model = await asyncio.to_thread(load_model)
    server = AsyncServer.from_uri(f"tcp://{HOST}:{PORT}")
    handler_factory = lambda reader, writer: WhisperEventHandler(reader, writer, model)
    log.info("Wyoming ASR listening on tcp://%s:%d (backend=%s, model=%s)",
             HOST, PORT, model.name, MODEL_NAME)
    try:
        await server.run(handler_factory)
    except OSError as exc:
        log.error("cannot listen on %s:%d: %s", HOST, PORT, exc)
        raise


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [OLIVE-WHISPER] %(levelname)s: %(message)s",
    )
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        log.info("stopped")


if __name__ == "__main__":
    main()
