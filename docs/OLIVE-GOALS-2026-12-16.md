# Olive: original goals vs where we are now

Date: 2026-12-16. Everything below is local-only; no paid service was added and
no credentials left this computer. "Verified" means seen working live today or
in the existing logs; "implemented" means code and tests exist but the speaker/
TV run is still pending.

## 1. The promises that still hold

* Local hub on this PC (`8765`), dashboard `8767`, ASR `10300/10301`,
  WhatsApp bridge `3015`, Music Assistant `8095`.
* No card details, no trial sign-ups, no external deployment.
* Public repo `kyngrick/olive-hub` never gets `.env`, cookies, session
  profiles, QR images or device MACs: all are gitignored; the publish clone's
  `git ls-files` was checked today and contains none of them.
* WhatsApp is sent only after an explicit spoken "yes". Anything ambiguous
  cancels; "no" cancels before the close-thread command can eat it.
* Olive never claims an action she did not take; the cloud model's claims are
  replaced with an honest sentence.

## 2. Scorecard

| Original goal | State | Evidence | What is still missing |
| --- | --- | --- | --- |
| Answer by voice in the house | Working | LibreEcho OS 0.14.5 on the Echo; ASR -> hub -> TTS round trip in `olive_hub.err`; `/command` answers in about 1 s for local intents | Wake word is still "Alexa" (see row 11) |
| Answer honestly, no invented actions | Working | `honest_action_reply()` + `ACTION_RULES`; tests in `test_reliability_2026_12_16.py` | - |
| Remember the person and the house | Working | 8 facts, 2 notes, 11 topics in `/health`; cleaned store; survives restart; "what do you remember about me" lists them | Notes are deliberately capped (6) to keep the prompt small |
| Research (web, Wikipedia, news, weather, flights) | Working, with quotas | Wikipedia-first knowledge path; news/weather handlers; `flights` reports `daily_limit=5`, `searches_today=0`, 4 cached results | Weather/news are re-fetched every ask (cache proposal 7 below) |
| Send WhatsApp honestly | **Verified today** | Request -> confirmation ("Send ... to plus three nine ...?") -> "yes" -> `Sent on WhatsApp ... It said: ...`; bridge `sent: 1` | Real contacts still need Ricky's explicit authorisation per message; own chat is not in `/contacts` (proposal 3) |
| Music by voice on the speaker | Working | YT Music search/download/play, free catalogues, radio, autoplay queue; 6.5 s fast acknowledgement | One real song through the new "keep" path still to be heard (row 8) |
| Music on the TV | Implemented | `tv.play`/`h_tv_play`, `tests/test_tv_play.py`; ADB host `192.168.1.41`, `adb_available: true` | Not re-verified live today |
| Songs that get played are downloaded/kept | Implemented + unit-tested | `music_library.keep()` copies into `music_library/`, indexes `music_index.json`; `/yt/<id>` falls back to the kept file; playback checks the library before downloading | A real playback run to confirm the copy on disk |
| Named playlists, Giulia's favourites | Implemented + live CRUD | `playlist.create/add/show/list/play`, `music.favourite`; "Giulia's Favourites" and "Road Trip" created live; empty-play replies are honest | Adding songs by name and playing them needs a real song |
| Timers/alarms/reminders audible and spoken | Working | Two timers fired; device fetched `/timer-tone.wav`; `delivery kind=timer ok=True`; reminders announce their label | Whether the new chime sounds right is Ricky's call |
| Camera on the TV | Partial | `camera.py` page and Tuya HLS route exist; `/health` shows `camera.configured: true`, `cached: false`; no `CAMERA_*` keys in `.env` and no `cloudplus_live` module | Camera account values; live stream needs the credentials |
| Custom wake word | Blocked by firmware | `libreecho-openapi.json`: bundled model is Alexa-only; `PUT /wake-word` accepts only `Alexa`/`alexa`; 0.14.6 OTA failed twice and was rolled back | Either a working 0.14.6 OTA or an approved root-SSH experiment |
| No false wake-ups, no answering herself | Tuned | Echo/announcement guard, `source="api"` exemption for `/command`, `STRICT_START_INTENTS`, ASR-noise rejection | Ongoing: new aliases must be checked against ordinary sentences |
| Rockscan uses the existing `iot_scan` | Working | `network.rockscan` calls `iot_scan`; no third-party scanner | - |
| Pleasant timer chime | Done, pending ears | `olive-timer.wav` (mellow G5-E5-C5), original kept in `data/backups/` | Confirmation that it is the sound Ricky wants |

## 3. What today added

1. WhatsApp bridge unstuck with the elevated repair (no new QR), headless by
   default, and a full confirmed send to Ricky's own number.
2. Message capitalisation preserved (the router used to lower-case the body).
3. `music_library.py`: keep played tracks, permanent index, named playlists.
4. Seven new intents (create/add/show/list/play/remove/delete playlist,
   favourite, library list/play) placed before the genre-playlist intent so
   they are not misread.
5. Autoplay queue carries title/artist, so automatically played tracks are
   kept and can be favourited.
6. Playback prefers the kept file over a fresh download.
7. `tools/make_giulia_playlist.py`; "Giulia's Favourites" created.
8. `tests/test_music_library.py` (27 tests). Suite: **141 passed**.

## 4. Efficiency and robustness: what I would do next

Order is impact first, then effort. Nothing here needs a paid service.

### P0 - cheap, visible wins

1. **Prefetch the next track (S).** The autoplay worker only starts
   downloading after two idle polls, so there is a several-second silence
   between tracks. Start `download(pos+1)` as soon as the current track starts
   and keep one ready file. Expected: near-gapless queue, less idle polling.
2. **Single-flight downloads (S).** Asking for a song that is already queued
   can download the same video twice. A per-video lock in `ytmusic_source`
   returns the in-flight result instead.
3. **WhatsApp contacts cache + "message myself" (S).** `/contacts` has a 45 s
   timeout and excludes your own chat. Cache the contact list for five
   minutes and map "message myself/me" to `/me`'s `number@c.us`. Faster
   confirms and a safe self-test target by voice.
4. **Bridge watchdog backoff (S).** During the locked-profile fault the hub
   relaunched the bridge every 135 s all night. One preflight lock check, then
   retries at 30 s, 2 min, 10 min, then stop and report on `/health`.
5. **Storage guard for the library (S).** `/music-health` already exists;
   add a size report and a warning at a chosen cap (for example 5 GB) before
   the disk fills with MP3s.

### P1 - reliability and answer quality

6. **Cache web lookups (S/M).** Weather, news and knowledge answers are
   fetched on every ask. A 5-10 minute TTL per topic (already the pattern for
   flights) cuts latency and provider load; follow-up questions reuse it.
7. **No-match audit (S).** Log every utterance that reaches the LLM with no
   intent hit. A weekly review of that list is the cheapest way to find
   missing aliases and new hijacks, instead of guessing patterns.
8. **Intent tables per module (M).** `olive_hub.py` is ~8k lines and intent
   order is global; a broad pattern added in one area can silently steal
   another area's command (the playlist/shopping case today). Move music,
   WhatsApp, TV and memory intents into their own modules with local order and
   shared tests.
9. **Health history (S).** Persist `/health` samples and flag flapping
   (bridge, speaker, Music Assistant). Today's fault was visible only by
   reading logs after the fact.
10. **Prompt budget by intent (M).** Cap `max_tokens` for short answers
    (time, weather, status) and keep the full budget for research. Less
    waiting, no change in quality where it matters.

### P2 - hygiene

11. **CI for the non-live tests (S).** 138 tests run in about 6 s; a GitHub
    Action on push would catch intent regressions before they reach the
    speaker.
12. **Token rotation tool (S).** `HUB_TOKEN` and the bridge token are local
    but long-lived. A small script that rotates both, updates `.env` and
    restarts the hub/bridge makes rotation painless after any suspicion.
13. **Monthly memory clean-up (S).** `tools/clean_memory.py` exists; schedule
    it as a dry run and review the output, rather than waiting for ASR noise
    to pile up again.

## 5. Questions that only Ricky can answer

1. Does the new timer chime sound right, or should it be softer/shorter?
2. Which one song should we play to confirm the library copy (speaker or TV)?
3. Is "Giulia's Favourites" the name she wants, and does she want a second
   playlist of her own?
4. Are the camera account values available (`CAMERA_EMAIL`, `CAMERA_PASSWORD`,
   `CAMERA_COUNTRY=IT`, `CAMERA_PHONE=39`)?
5. For the wake word: approve the root-SSH experiment on 0.14.5, or wait for
   the next OTA?
