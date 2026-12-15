#!/usr/bin/env python3
"""Generate the two alert tones served by the hub.

The speaker plays these over its radio player, so they must be plain 16 kHz
mono 16-bit WAV with no encoder delay and a clean, click-free envelope.

    python tools/make_alert_tones.py            # only olive-timer.wav
    python tools/make_alert_tones.py --alarm    # only olive-alert.wav
    python tools/make_alert_tones.py --both     # both files

Design (2026-12-15): the old timer tone was a repeated 1046 Hz triple beep,
which was harsh at the boosted alert volume. The timer is now a mellow
mallet "ding-dong" arpeggio (G5-E5-C5) with a soft attack and long decay;
the alarm stays a two-note 880/660 Hz alert, because that one is meant to
wake the room up.
"""
from __future__ import annotations

import argparse
import math
import struct
import wave
from pathlib import Path

RATE = 16000
DURATION = 30.0
ROOT = Path(__file__).resolve().parent.parent


def _envelope(t: float, attack: float, tau: float) -> float:
    """Raised-cosine attack, exponential decay: no clicks, no square edges."""
    if t < 0 or t > 6 * tau + attack:
        return 0.0
    a = 1.0 if t >= attack else 0.5 - 0.5 * math.cos(math.pi * t / attack)
    return a * math.exp(-t / tau)


def _bell(freq: float, seconds: float, peak: float) -> list[float]:
    """A mallet-ish tone: fundamental plus two quiet partials."""
    out: list[float] = []
    attack = 0.006
    tau = max(0.18, seconds / 3.2)
    for i in range(int(seconds * RATE)):
        t = i / RATE
        env = _envelope(t, attack, tau)
        sample = (math.sin(2 * math.pi * freq * t)
                  + 0.32 * math.sin(2 * math.pi * freq * 2.0 * t)
                  + 0.12 * math.sin(2 * math.pi * freq * 3.01 * t))
        out.append(peak * env * sample / 1.44)
    return out


def _silence(seconds: float) -> list[float]:
    return [0.0] * max(0, int(seconds * RATE))


def _mix_at(track: list[float], samples: list[float], at: float) -> None:
    start = int(at * RATE)
    end = min(len(track), start + len(samples))
    for i in range(max(0, start), end):
        track[i] += samples[i - start]


def timer_tone() -> list[float]:
    """A soft three-note chime, repeated every five seconds."""
    track = [0.0] * int(DURATION * RATE)
    phrase = 5.0
    notes = [(784.0, 0.00), (659.26, 0.45), (523.25, 0.90)]  # G5, E5, C5
    for repeat in range(int(DURATION / phrase)):
        base = repeat * phrase
        for freq, offset in notes:
            _mix_at(track, _bell(freq, 1.6, 0.30), base + offset)
    return track


def alarm_tone() -> list[float]:
    """The existing two-tone 880/660 Hz alarm, kept recognisable."""
    track = [0.0] * int(DURATION * RATE)
    period = 2.0
    for repeat in range(int(DURATION / period)):
        base = repeat * period
        _mix_at(track, _bell(880.0, 0.9, 0.34), base)
        _mix_at(track, _bell(660.0, 0.9, 0.34), base + 0.7)
    return track


def write_wav(path: Path, track: list[float]) -> None:
    peak = max((abs(value) for value in track), default=0.0)
    gain = min(1.0, 0.32 / peak) if peak else 1.0
    frames = bytearray()
    for value in track:
        frames += struct.pack("<h", int(max(-1.0, min(1.0, value * gain)) * 32767))
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(bytes(frames))
    print(f"wrote {path.name}: {len(track) / RATE:.1f}s peak={int(0.32 * 32767)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alarm", action="store_true", help="only olive-alert.wav")
    parser.add_argument("--both", action="store_true", help="regenerate both files")
    args = parser.parse_args()
    if args.both:
        write_wav(ROOT / "olive-timer.wav", timer_tone())
        write_wav(ROOT / "olive-alert.wav", alarm_tone())
    elif args.alarm:
        write_wav(ROOT / "olive-alert.wav", alarm_tone())
    else:
        write_wav(ROOT / "olive-timer.wav", timer_tone())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
