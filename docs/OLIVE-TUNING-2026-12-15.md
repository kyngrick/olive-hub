# Olive tuning, WhatsApp repair and music/TV routing — 2026-12-15

Everything below was implemented in this working copy. "Verified" means an
automated test or a live check against the running hub; "needs you" means it
cannot be completed from this session.

## 1. Why she sometimes answered and sometimes said nothing

Three separate causes were found in `olive_hub.err` and the code:

1. **`knowledge` was a dead end.** The intent matches `what is / how do /
   tell me about / where is`. When DuckDuckGo + Wikipedia had no article it
   answered *"I couldn't find an answer to that."* even for questions the LLM
   handles well ("how do I reset my router").
2. **Broad patterns fired inside sentences.** `facts.remember` caught
   "for real, tell me what i like", `routine.goodmorning` caught "tell me how
   do i say good morning", `ha.state` caught "…when she is taking off",
   `network.rockscan` caught "giulia is not a new device", and the radio
   fallbacks caught "play giulia. let's see if you see it".
3. **Slow turns outlived the speaker's patience.** Both LLM models shared a
   30 s timeout each (up to 60 s per turn) and a YouTube Music download could
   block for 90 s. LibreEcho gives up waiting, so the answer never played.

## 2. Changes by file

### `olive_hub.py`

| Change | Why | Rollback |
|---|---|---|
| `STRICT_START_INTENTS`, `_LEADING_FILLER`, `Intent.match_at_start()`, `match_command_intents()` | Commands with broad patterns must start the utterance; wake words and "please/can you" are stripped for that check. | Delete the set and call `intent.match(clean)` in the loop. |
| `play_tail()` | A "play …" tail longer than 6 words or containing `.;!?` is a sentence, not a station/song. | Remove the length/punctuation guard. |
| `facts.list` patterns + likes branch | "what do i like", "tell me what i like", "cosa mi piace" now read stored `likes *` facts. | Drop the patterns and the branch. |
| `h_knowledge` returns `None` on a miss | The router falls through to the LLM instead of apologising. `Router._run` now propagates `None`. | Restore the failure reply. |
| `Knowledge.lookup` searches Wikipedia first (`w/api.php?list=search`) then fetches the summary | Whole questions are not article titles; this makes "capital of France" find "Paris". | Revert to the single slug lookup. |
| LLM budget: 24 s total, first model capped at 12 s | Guarantees the fallback model gets a chance and the turn ends inside the speaker's window. | Use `settings.llm_timeout` for both attempts. |
| `alert_tone_url()` appends `?v=<mtime>` | The speaker caches stream URLs; a regenerated WAV needs a new URL to be heard. | Remove the query string. |
| `_play_yt_tracks` timeout 90 s → 60 s, warnings logged | Failing fast lets the next source play; silent `debug` logs hid the cause. | Restore 90 s and debug logging. |
| `play_music_query()` extracted; song search in the `play …` fallback | "play bohemian rhapsody" now searches YouTube Music → free catalogues → Music Assistant → YouTube on TV instead of only radio stations. | Remove the `song_like` branch. |
| `h_tv_play()` resolves songs | "play … on the TV" opens the video in the TV's YouTube app instead of failing to cast a radio station. | Restore the radio-only body. |
| `_wa_deliver()` honest states + number normalisation; `whatsapp_watchdog()` | See section 3. | Remove the watchdog task. |

### `whatsapp.py`

* `start_bridge()` launches `start-whatsapp-bridge.ps1` detached.
* `restart()` posts `/restart`, waits 2 s, relaunches the bridge (so the
  replacement runs at the hub's privilege level and can be managed later).

### `whatsapp-bridge/server.js`

* `initialize()` failures now set `status: "error"` instead of pretending to
  be `starting` forever.
* New token-protected `POST /restart` exits the process so a fresh bridge can
  start.

### `fix-whatsapp-bridge.ps1` (new, must run elevated)

Stops the process listening on the bridge port, stops Chromium children using
the bridge profile, clears `Singleton*` / `DevToolsActivePort` /
`CrashpadMetrics-active.pma`, starts a fresh bridge and waits up to 150 s for
`/health`. It re-launches itself with UAC if not elevated, and logs to
`fix-whatsapp-bridge.log`.

### `tools/make_alert_tones.py` (new)

Reproducible alert tones. The timer was a repeated 1046 Hz triple beep at 46 %
peak; it is now a mellow G5-E5-C5 mallet chime at 32 % peak, repeated every
5 s. The alarm tone (880/660 Hz) is unchanged.

Backup: `data/backups/olive-timer-2026-12-15-original.wav`.

Regenerate: `python tools/make_alert_tones.py` (timer only) or `--alarm` /
`--both`.

## 3. WhatsApp pipeline

Request → construction → confirmed send:

1. `h_whatsapp_send` extracts the contact and body (`wa_message_from`),
   asking a follow-up question when either is missing.
2. `_wa_deliver` queries `/health` first. An unreachable bridge, `qr`,
   `starting` or `error` state now produces a truthful reply instead of a
   false "sent". The stuck-browser hint points at `fix-whatsapp-bridge.ps1`.
3. Bare numbers are normalised to `<digits>@c.us` before sending.
4. The reply says "Sent" only when the bridge returns a message id, otherwise
   "Queued".
5. A watchdog checks `/health` every 45 s; after 3 consecutive non-ready
   checks it calls `POST /restart` and relaunches the bridge. It never
   restarts while the status is `qr` or `auth_failure` (the user must scan).

Live state on 2026-12-15: the running bridge is an **old** process (PID 24332,
elevated) stuck at `starting` with `The browser is already running for …
session9\session-olive-hub`; it has no `/restart` endpoint (404). It cannot be
stopped from this session (`Access denied`).

**Needs you:** right-click `fix-whatsapp-bridge.ps1` → *Run as administrator*
(or run the command in section 6). Expect `status=ready`; scan a QR only if it
reports `qr`.

## 4. Evaluation: memory, conversation, research, wake word

### Memory

* Facts and notes persist in `personal_facts.json` / `memory.json`; the
  dashboard API exposes read/write/delete (`/api/v1/memory`).
* The 2-minute conversation is absorbed into memory when it expires, so a new
  thread keeps topics; `facts.list` now answers likes directly.
* Limitation: recall is exact-key ("what's my *wife's* name"); paraphrase
  without the key still falls through to the LLM, which sees the same memory
  text as context, so it can usually still answer.

### Conversation

* Guards in place: ASR noise filter, echo-of-last-reply detector, "don't
  answer while announcing", follow-up windows that do not repeat "I'm
  listening", and the new strict-start guard.
* Remaining limitation: the follow-up window is time-based (2.5 s delay); a
  very slow speaker start can still open the mic onto its own tail, which the
  echo guard then discards silently.

### Research

* Two free sources: DuckDuckGo Instant Answer, then Wikipedia search +
  summary. No API keys, no paid search.
* Fixed: whole-question lookups now search Wikipedia; a miss goes to the LLM
  instead of a dead-end apology.
* Limitation: no live web/news scraping. "Latest news" questions rely on the
  LLM's knowledge and the news intent, not on a search engine.

### Wake word (no change made)

Evidence is unchanged from `EXPANSION-AND-AUDIT-PLAN-2026-11-24.md`:

* LibreEcho 0.14.5 runs `libreecho-waked` with `alexa_v0.1.onnx`; `set_word`
  accepts only `Alexa`/`alexa`, and `GET /api/v1/wake-word/models` returns 404.
* Custom uploads exist only on 0.14.6+ (`PUT /api/v1/wake-word/model`, chunked
  file upload, commit). 0.14.6 OTA failed twice and was rolled back, so the
  feature is not reachable today.
* A filesystem-staged model under `/data/libreecho/wakeword-models/<name>/`
  plus `/data/libreecho/config/wake-model` is the only experimental route; it
  needs a root SSH session, a backup, and training clips (positives for
  "Olive"/"Hey Olive", negatives including music and TV). The project itself
  says on-device detection of a newly trained word is unverified.

Recommendation: keep "Alexa" until 0.14.6 installs cleanly; do not write to the
signed wakeword feature payload.

## 5. Tests

New files:

* `tests/test_intent_precision.py` — 23 checks: the five observed misroutes,
  real commands still routing, `play_tail` sentence rejection, and every
  WhatsApp delivery branch (unreachable, stuck, qr, sent with id, queued,
  send error, bare-number normalisation).
* `tests/test_tv_play.py` — station → cast, song → YouTube on the TV,
  unresolvable video → honest reply.
* `tests/test_knowledge.py` — hit trimmed to two sentences, miss returns
  `None`, router propagates `None`, handler errors still answer, instant
  answer preferred.

Result: **87 passed** with:

```
.venv\Scripts\python.exe -m pytest tests -q --ignore=tests/test_api.py \
  --ignore=tests/test_intents.py --ignore=tests/test_voice_api.py \
  --ignore=tests/test_voice_intents.py --ignore=tests/test_voice_time.py
```

`tests/test_research.py` (and the ignored files) import the retired
`src/olive` prototype, whose `olive.devices` module does not exist; they fail
at import both before and after this work. The live hub uses `olive_hub.py`,
not `src/olive`.

## 6. Verified live

* Hub restarted 2026-12-15 19:49 (new code). `/health` returns `ok` with
  `llm_model=qwen/qwen3.8-27b`.
* `GET /timer-tone.wav?v=1` → 200, 960044 bytes (the new chime).
* A typed turn `how do i reset my router` logged:
  `intent=knowledge` → `knowledge miss … leaving it to the LLM` →
  `llm qwen/qwen3.8-27b answered in 0.4s` → a spoken answer. Previously this
  turn answered "I couldn't find an answer to that."

Commands used:

```powershell
# repair the WhatsApp bridge (elevated)
powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Geggais and Rick\Documents\Codex\olive_assist_v2\fix-whatsapp-bridge.ps1"

# tests
cd "C:\Users\Geggais and Rick\Documents\Codex\olive_assist_v2"
.\.venv\Scripts\python.exe -m pytest tests -q --ignore=tests/test_api.py `
  --ignore=tests/test_intents.py --ignore=tests/test_voice_api.py `
  --ignore=tests/test_voice_intents.py --ignore=tests/test_voice_time.py
```

## 7. Still open

* **WhatsApp**: run the repair script, confirm `/health` says `ready`, then
  authorise one self-chat test message.
* **Music**: "play <song>" needs a live trial on the speaker to confirm the
  YouTube Music download path; if the first track takes over ~12 s the reply
  may arrive after the speaker stops listening. Failure now logs a warning.
* **Camera**: the CloudPlus P2P harness is vendored and its login plumbing is
  verified (fake credentials return the cloud's `1018`), but live video needs
  `CAMERA_EMAIL`, `CAMERA_PASSWORD`, `CAMERA_COUNTRY=IT`, `CAMERA_PHONE=39`
  in `.env`. Logging in from the PC can invalidate the phone app session.
* **Wake word**: blocked on a working 0.14.6 install (see section 4).
