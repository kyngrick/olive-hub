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

## 8. 2026-12-16 — live-log faults fixed

Everything below came from `olive_hub.err` or a live `/command` probe, not from
a synthetic scenario.

### 8.1 A bare "no" closed the conversation instead of cancelling

`CLOSE_COMMAND` (which reads "no" as "end the thread") was checked before the
pending `whatsapp.confirm` question. Live: the confirmation for "ciao" was
answered "no" and Olive replied "Okay." while the message stayed pending.

Fix: `Router.resolve_confirmation()` runs first in both `Router.route()` and
`answer()`. It only fires for `CONFIRM_FIRST_KINDS` (`whatsapp.confirm`,
`whatsapp`) and only when the utterance is a bare `BARE_YES`/`BARE_NO`
(`yes`, `no`, `nope`, `no thanks`, `si`, ...). Closing the thread now also
clears `ctx.pending`.

Live after restart:

```
> send a whatsapp to 393331234567 saying ciao
  "Send "ciao" to three nine, ... on WhatsApp?"
> no
  "Okay, I won't send it."
> yes   (second attempt)
  "WhatsApp isn't connected yet (starting). The bridge browser is stuck;
   run fix-whatsapp-bridge.ps1 as administrator on the computer."
```

### 8.2 API commands were dropped while Olive was speaking

`/command` returned **404** for "who won the 2022 football world cup" because
the echo guard saw the previous answer still playing and discarded the turn.
That guard exists to stop the mic hearing Olive's own voice; text posted by a
script never comes from the mic.

Fix: `answer(text, source="voice")`; `/command` passes `source="api"` and skips
the noise/echo/announcing checks. The same question now answers "Argentina won
the 2022 FIFA World Cup."

### 8.3 "remember that my favourite colour is blue" was not answerable

`note.add` matched `^remember ...` first and stored a note; `facts.recall`
only searched facts, so "what is my favourite colour" said "nothing stored".

Fixes:

* `note.add` no longer claims "remember ..."; `facts.remember` accepts
  `^\s*(?:remember|keep in mind|ricorda)\b` and stores a fact when the body
  looks like "my X is Y", otherwise a note.
* `PermanentMemory.recall()` also searches notes (all query words present).
* `PermanentMemory._key()` folds en-GB/en-US spellings (`colour`/`color`,
  `favourite`/`favorite`, ...).

Live: "I'll remember that your favourite colour is blue." → "You told me:
blue." (still correct after a hub restart).

### 8.4 ASR noise was stored as permanent "facts"

`olive_memory.json` held entries that were then injected into every LLM prompt:

```
punch = nice!
likes that sense message to julia = that sense message to julia
likes you = you
likes her = her
likes her in italian? = her in italian?
notes: "you are given or should be nearly halfway to effortless. So ..."
       "all of those monetisation strategies ... We am in Troy"
```

Fixes:

* `memory._fact_ok()` refuses facts with more than 5 key words, generic
  pronoun values, questions, ASR noise phrases, repeated words or a
  non-text-heavy value. `remember()` returns `False` and Olive says
  "I didn't catch that clearly, so I didn't save it."
* `memory._note_ok()` refuses second-person assistant echoes ("you are ..."),
  notes longer than 16 words, noise phrases and half-captured repeats
  ("Giulia's birthday. Giulia's birthday is").
* `PermanentMemory._load()` filters bad facts/notes already on disk.
* The LLM prompt now injects at most 6 notes and 3 topics (was 8 and 6).
* New `tools/clean_memory.py` — dry run by default, `--apply` rewrites with a
  timestamped backup in `data/backups/`; `--drop <keys>` for curated removals.
  Used once: 5 facts, 3 notes and 1 topic removed
  (`data/backups/olive_memory-2026-12-16-095157.json`).

Live: "what do you remember about me" now lists birthday, name, user name,
timezone, favourite music, collaborator, speaker, favourite colour and "that I
love Giulia"; "what do I like" answers with the stored favourite music/colour.

### 8.5 Timer chime verified end to end

Two timers (10 s and 45 s) fired during this session; the device fetched
`GET /timer-tone.wav?v=1797360219` repeatedly (real playback, not a cache miss)
and the hub logged `delivery ... kind=timer ok=True` for both. Whether the new
mallet chime *sounds* better still needs Ricky's ears.

### 8.6 Tests

`tests/test_reliability_2026_12_16.py` is now 30 regressions (was 13);
suite total **114 passed** (same six legacy `src/olive` files ignored).

### 8.7 Still open (unchanged)

* WhatsApp live send: bridge profile still locked by the elevated PID 24332;
  run `fix-whatsapp-bridge.ps1` elevated, confirm `/health` = `ready`, then
  authorise one test message.
* Camera live video: needs the four `CAMERA_*` values and the
  `cloudplus_live` module.
* Wake word: still blocked by LibreEcho OS 0.14.5 (section 4).

## 9. Music library, playlists and WhatsApp verified (2026-12-16, later)

### 9.1 WhatsApp bridge: locked profile, then a real send

The bridge kept reporting `The browser is already running for
...\session9\session-olive-hub`. The lock was held by the Chromium group that
the old elevated bridge started at 10:09; a non-elevated process cannot stop
it. `fix-whatsapp-bridge.ps1` was run elevated: it stopped the whole group,
cleared `DevToolsActivePort`/`CrashpadMetrics-active.pma`, restarted the bridge
headless and reported `/health` = `ready` without a new QR scan.

`start-whatsapp-bridge.ps1` now defaults to `BRIDGE_HEADLESS=1`. A headed
Chrome launched from a detached, windowless process exits at once with
`Failed to launch the browser process: Code: 0`; set `OLIVE_BRIDGE_HEADED=1`
only for a manual desktop start.

End-to-end send through the hub, not the bridge directly:

```
request  send a whatsapp message to +39 3xx xxx xxxx saying ...
reply    Send "olive test successful, ..." to plus three nine, ... on WhatsApp?
confirm  yes
reply    Sent on WhatsApp to plus three nine, ... It said: olive test successful, ...
bridge   {"ok":true,"status":"ready","sent":1}
```

"Sent" appears only because the bridge returned a message id.

The message body used to arrive lower-cased: the router matches intents against
`normalise()` (which lowercases) and the handler read the captured group from
that lower-cased copy. `h_whatsapp_send()` now re-runs the same pattern on the
original text when a body was captured, so capitalisation survives.

### 9.2 Songs that play are kept

`music_library.py` (new) copies each track that actually starts playing from
the 7-day `yt_cache` into `music_library/` and records it in
`music_index.json`. `yt_proxy_route` serves a kept file when the cache copy has
been pruned, and `_yt_play_worker` / `_yt_autoplay_worker` check the library
before downloading, so replaying a kept song needs no network. Writes are
atomic and the library is gitignored (local media, not source).

The autoplay queue now stores `{videoId, title, artist}` instead of bare ids,
so tracks that start automatically are kept and can be favourited too.

### 9.3 Named playlists by voice

`music_playlists.json` holds named lists; `music_library.py` provides
create/add/remove/delete/ensure_favourites/summary. New intents, ordered before
`music.playlist` so "create a playlist called Giulia" is not read as a genre:

| Say | Intent |
| --- | --- |
| create / make a playlist called <name> | `playlist.create` |
| add this song [to <name>] | `playlist.add` |
| add <song> to <name> playlist | `playlist.add` |
| add this to my favourites | `playlist.add` (Favourites) |
| favourite this song | `music.favourite` |
| play [my] <name> playlist | `playlist.play` |
| what's in [my] <name> playlist | `playlist.show` |
| what playlists do I have | `playlist.list` |
| remove <song> from <name> playlist | `playlist.remove` |
| delete <name> playlist | `playlist.delete` |
| what songs have you downloaded | `library.list` |
| play <song> from the library | `library.play` |

"Play my favourites" prefers the named Favourites playlist and falls back to
YouTube's liked songs only when the playlist is empty. "Add milk to the
shopping list" still reaches `shopping.add` (the playlist patterns require
"song/track", "playlist" or "favourites").

Live via `/command` after a hub restart:

```
create a playlist called road trip   -> Created the playlist Road Trip.
what playlists do I have             -> Giulia's Favourites (0 tracks), Road Trip (0 tracks)
what's in my Giulia's favourites ... -> Giulia's Favourites is empty.
play my Giulia's favourites playlist -> Giulia's Favourites is empty. Add songs ...
add this song to road trip           -> Nothing is playing yet. Play a song, then say ...
```

`Giulia's Favourites` was created with
`tools/make_giulia_playlist.py`; the tool also takes a name argument for more
playlists.

### 9.4 Tests

New `tests/test_music_library.py`: 27 tests covering file-name safety,
keep/index, search, playlist lifecycle (create/add/remove/delete), voice-phrase
routing (including that shopping and knowledge questions are not hijacked) and
the handlers. Suite total **141 passed** (six legacy `src/olive` files still
ignored).

### 9.5 Still open

* Hear one real song play through the new path to confirm the copy into
  `music_library/` (the mechanism is unit-tested; the speaker run is pending).
* Camera live video and the custom wake word are unchanged from 8.7.

