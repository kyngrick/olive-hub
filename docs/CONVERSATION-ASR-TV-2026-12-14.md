# Conversation, TV wake and local ASR — 2026-12-14

Changes were made after reviewing `olive_hub.err` and reproducing each fault
live. Everything below is local-only; no paid service, no firmware change.

## 1. Music duck was never restored (crash)

**Symptom.** After a spoken answer the music stayed quiet, and the hub logged
`Task exception ... NameError("name 'speech' is not defined")`.

**Cause.** The nested `restore_music()` in `chat()` called `speech`, a name
that only exists outside that function.

**Fix.** `olive_hub.py` now calls `await ctx.speech.restore_duck(...)`.
`restore_duck()` also logs the exception type and repr when a restore fails,
instead of an empty message.

**Verified.** With music playing, a device-style turn ducked `10 -> 8`,
answered, and logged `music volume restored after command: 10`.

## 2. TV discovery on this LAN (mDNS is filtered)

**Symptom.** `tv.status` took 15 s and reported no device; `tv.on` took
22–95 s. The Starlink router plus range extender drops multicast, so
`pychromecast` mDNS discovery never returns even though cast ports are open.

**Fix.**
- `Settings.tv_cast_host` (env `TV_CAST_HOST`) supplies one or more direct
  cast addresses. It defaults to `TV_ADB_HOST`, so an existing setup works
  without new configuration.
- `tv.py::_known_hosts()` parses IPv4 addresses from a comma/space list and
  passes them to `pychromecast.get_chromecasts(known_hosts=...)`.
- Cast status is only awaited when it has not already arrived.
- `tv_cache_seconds` default raised from 60 s to 300 s; repeated status
  calls are served from cache.
- ADB connection probes were shortened (two 4 s attempts, then give up).

**Verified.** First `tv.status` 12.2 s (discovery), later calls 0.1 s. Direct
discovery returns `Bedroom TV` in about 5 s.

## 3. `tv.on` claimed success while the screen stayed asleep

**Symptom.** After standby, `tv.on` sometimes answered "Turned on the TV with
Wake-on-LAN" in under 2 s while `dumpsys power` still said `Asleep`.

**Cause.** ADB keeps answering while the panel sleeps, so the old
`_wait_awake()` treated "ADB is connected" as "the TV is on". A sleeping
Android TV can also take ~14 s to answer a remote key, which the old 12 s
`adb` timeout abandoned.

**Fix.**
- New `_wakefulness()` reads `mWakefulness=` from `dumpsys power`.
- `_wait_awake()` only returns true for `Awake` (or when the state is
  genuinely unreadable), never for `Asleep`.
- `power_on()` sends `KEYCODE_WAKEUP` with a 20 s timeout, then verifies
  wakefulness; it tries `KEYCODE_POWER`, HDMI-CEC cast wake, and Wake-on-LAN
  in turn, and reports success only after the panel is actually awake.
- If nothing wakes the panel the reply is truthful instead of optimistic.

**Verified.** From `mWakefulness=Asleep`, `tv.on` via `/command` took 3.7 s,
returned "Turned on the TV.", and the TV reported `Awake` afterwards.

## 4. Announcement and logging robustness

- `Speech.say()` retries transient connection refusals (3 attempts, 0.8 s /
  1.8 s backoff). Timeouts are not retried and stay inside the caller budget.
- `write_sse()` catches speaker disconnects; a new aiohttp log filter drops
  the harmless `ClientConnectionResetError` tracebacks when LibreEcho gives
  up on a slow stream.
- Media outros transcribed by Whisper (for example "... thanks for
  watching!") are rejected by `is_noise_transcript()`, which now uses
  `search()` and matches mid-line YouTube/radio phrases.

## 5. Local ASR: faster-whisper replaces openai-whisper

The old server ran openai-whisper `tiny` (~3 s per 4–7 s clip on this CPU).
`whisper_wyoming_server.py` now supports two backends and prefers
faster-whisper (CTranslate2, int8) with a Silero VAD.

Benchmarks on three real clips (4–7 s):

| backend | model | latency |
| --- | --- | --- |
| faster-whisper | tiny | 1.1–1.8 s |
| faster-whisper | base | 1.9–2.1 s |
| faster-whisper | small | 6.4–7.2 s |
| openai-whisper | tiny | ~3 s |

`base` is the default: roughly twice as fast as the previous setup and more
accurate (for example "It's lovely." instead of "is lovely."). `small` is
too slow for conversational use here.

Configuration (all optional):

| variable | default | meaning |
| --- | --- | --- |
| `WHISPER_MODEL` | `base` | model name; `tiny` is faster, `small` slower |
| `WHISPER_BACKEND` | `auto` | `auto`, `faster`, or `openai` |
| `WHISPER_COMPUTE_TYPE` | `int8` | CTranslate2 compute type |
| `WHISPER_VAD` | `1` | Silero VAD drops music/TV bleed |
| `WHISPER_LOCAL_ONLY` | `1` | never call HuggingFace at startup |
| `WHISPER_FASTER_ROOT` | `~/.cache/faster-whisper` | model cache |

Install (already done in the project venv):

```powershell
.\.venv\Scripts\python.exe -m pip install faster-whisper
```

If faster-whisper is missing, `auto` falls back to openai-whisper, so voice
control keeps working. Models are read from the local cache; startup makes no
network request. The launcher `start-whisper-detached.ps1` now defaults to
`base` and passes the chosen model to the detached child.

**Verified.** Startup loads `base` in ~1.2 s. Through the hub proxy
(`10300`), real WAV clips transcribe in 1.1–1.3 s, and a full turn ducked
music, transcribed, answered and restored the volume.

## Rollback

- ASR: set `WHISPER_BACKEND=openai` (or uninstall faster-whisper) and restart
  the hub. The original openai-whisper path is unchanged.
- Model: set `WHISPER_MODEL=tiny` for the old latency/accuracy profile.
- TV: the new fields are optional. Remove `TV_CAST_HOST` to return to mDNS
  discovery, and set `TV_CACHE_SECONDS=60` for the old cache lifetime.
- Code: revert this commit; `olive_hub.py`, `tv.py`,
  `whisper_wyoming_server.py` and `start-whisper-detached.ps1` are the only
  runtime files changed.

No device MAC addresses, tokens, cookies or credentials are included in this
change. The regression tests use TEST-NET addresses.
