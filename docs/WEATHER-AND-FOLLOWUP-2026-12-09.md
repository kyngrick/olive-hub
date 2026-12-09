# Weather location, 7-day forecast and follow-up close — 9 Dec 2026

## 1. Weather "where I am"
- "weather where am I" was captured by the `location` intent (before `weather`
  in the router) and replied with coordinates. The `weather` intent is now
  registered before `location`, with extra patterns for
  "how's the weather where here/outside".
- City extraction now strips time/context tails ("for the next 7 days",
  "where I am", "here", "near me", "this week", "for today/tomorrow") and
  rejects non-places ("I am", "am I", "the next 7 days", "7 days", "for", ...)
  via `_weather_city()`. When no real city is found, the configured lat/lon
  (home location) is used.

## 2. Seven-day forecast
`Weather.forecast(city, italian, days=7)` fetches Open-Meteo daily data and
speaks a compact concise summary: `7-day forecast for San Vincenzo in Celsius:
Wed 6 to 12; Thu 5 to 14; Fri 7 to 15, 55% rain; ...`. Rain chance is only
mentioned at 40% or above, to keep replies speakable.

`h_weather` switches to the forecast path on "forecast", "next 7 days",
"seven day", "this week", "previsioni". Single-day "weather" replies are
unchanged.

## 3. Follow-up listening audit and close phrases
- Found that "no thanks", "nothing else", "no more" and "nothing now thanks"
  were not STOP_COMMAND and not in the close set, so they fell to the LLM and
  could trigger another listening window.
- Added `CLOSE_COMMAND` and a top-level check in `Router.route()` plus the
  same check in `answer()`. All close phrases now drain the conversation into
  memory (if enabled), cancel any queued mic window and return "Okay."
- `Context.close_follow_up()` cancels `follow_up_task`, clears
  `follow_up_window`, `follow_up_depth`, pending and last_intent. `/reset`
  now uses it too.
- A second consecutive empty/wake-only ASR turn now closes the chain instead
  of speaking "I'm listening" again and reopening the mic.

## Verification — live, 9 Dec 2026
- "weather where am I" / "what is the weather where I am" → local weather.
- "weather forecast" / "what is the weather forecast for the next 7 days" →
  7-day forecast; "weather in Rome" → current weather in Rome; "where am i"
  still gives the location report.
- "nothing now thanks", "nothing for now thanks", "no thanks", "nothing else",
  "no more", "that's all" → `close` / "Okay." (no LLM round-trip).
- 12/12 tests pass; hub healthy; speaker stopped afterwards.
