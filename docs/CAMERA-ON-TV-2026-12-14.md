# Camera on the bedroom TV — 2026-12-14

Goal: show the CloudPlus / AI-Link IP camera (192.168.1.213) on the bedroom TV
(192.168.1.41) without any paid service.

## What the camera actually is

| Check | Result |
|---|---|
| MAC OUI `4C:31:2D` | Sichuan AI-Link Technology Co., Ltd. (Tuya OEM) — **not** Foscam |
| Firmware | `3.4.1.20230413` |
| TCP 554 / 80 / 8000 / 8080 / 88 / 8001 / 5000 / 6668 / 37777 / 9000 | all closed |
| UDP 3702 (ONVIF discovery), 6666/6667 (Tuya P2P) | no reply |
| App | CloudPlus `com.langshixing.cloudhome` (Shenzhen Yuebao), no cast button |
| App "DEVICE PLATFORM b406b" | internal platform/build id of the white-label app; not a model or product key |

So the device has no local streaming surface at all: no RTSP, no ONVIF, no HTTP.
The only free stream is the Tuya cloud one (`/v1.0/devices/{id}/stream/actions/allocate`
returns a short-lived HLS playlist), which requires linking the CloudPlus account
to the existing (already configured) free Tuya IoT Platform project.

## What was built

`camera.py` — a small, token-free page for the TV:

| Route | Purpose |
|---|---|
| `GET /camera` | full-screen player page (black background, no chrome) |
| `GET /camera/hls.js` | locally vendored hls.js 1.5.17 (414 KB, no CDN at runtime) |
| `GET /camera/stream` | `{"url": "...", "type": "hls"}`, or `{"error": "..."}` with 503 |

Behaviour:

* `CAMERA_STREAM_URL` (or the existing `OLIVE_CAMERA_URL`) wins if set.
* Otherwise the hub asks Tuya for a fresh HLS session, matching the device by
  `CAMERA_NAME` (or a pinned `CAMERA_DEVICE_ID`). The allocated URL is cached
  for 4 minutes so page reloads do not burn the project's API quota.
* Failures are returned as readable text (spoken by the assistant) instead of a
  blank TV page.
* The page silently reloads with a fresh URL when HLS playback stalls for 20 s,
  so an expiring Tuya session does not leave a frozen picture.

Hub wiring in `olive_hub.py`:

* new settings `camera_stream_url`, `camera_name`, `camera_device_id`;
* `Camera` registered on the existing hub app (same port 8765, so the existing
  firewall rules already cover it);
* `/camera*` added to the auth-middleware exemptions — the TV browser cannot
  send `X-Olive-Token`. Same trade-off as the existing `/yt/` proxy: LAN only,
  never expose the hub publicly;
* `/health` now reports `camera: {configured, page, cached, error}`;
* two intents, declared **before** `tv.play`/`tv.stop` so they are not shadowed:

| Intent | Example |
|---|---|
| `camera.show` | "show the camera on the TV", "mostra la telecamera sulla tv" |
| `camera.hide` | "close the camera on the TV" |

`camera.show` resolves the stream first, then launches
`http://<hub>:8765/camera` in `com.homwee.pango.browser` with
`tv.adb_view_url()` (which wakes the TV if needed). The TV has no VLC, so the
browser is the player.

## Verification

Implemented and unit-tested (25 tests pass: 18 existing regressions + 7 new):

* static URL wins over the Tuya path;
* Tuya allocate is cached (one API call for two page loads);
* no matching device → `No Tuya device matched 'camera'. Linked devices: none.`;
* Tuya refusal → the cloud message is surfaced (`permission denied`);
* page, `hls.js` and `/camera/stream` served correctly through aiohttp;
* intent regexes match the English/Italian phrasings and do not match
  "turn the tv on" or "play radio italia on the tv";
* intent order keeps `camera.hide` ahead of the generic `tv.stop`.

Verified live on the running hub:

```
GET /camera         200   3,010 bytes
GET /camera/hls.js  200  413,952 bytes
GET /camera/stream  503  "No Tuya device matched 'camera'. Linked devices: none."
```

Not yet verified: actual video on the TV screen. The public-HLS dry run could
not be completed — the TV was in use (Netflix held focus) and the scratch port
8771 has no firewall rule, while 8765 does. The remaining step is the Tuya
account link, then re-running the `camera.show` smoke test.

## Configuration

```
# .env — nothing to add for the Tuya path
CAMERA_NAME=Camera            # must match the device name in CloudPlus
# CAMERA_DEVICE_ID=           # optional pin
# CAMERA_STREAM_URL=          # optional fixed HLS/MP4 URL
```

Linking (free, no plan needed):

1. iot.tuya.com → Cloud → Development → the existing project → Devices →
   Link Tuya App Account → Add App Account → show the QR.
2. In CloudPlus, scan that QR (account/profile → scan).
3. `python tuya_setup.py` lists the linked devices; note the camera's name.

## Rollback

* `camera.py`, `static/hls.min.js`, `tests/test_camera_page.py` are additive;
  delete them and revert the `olive_hub.py` hunks (settings, import, intent
  block, `/camera` route line, auth exemption) to return to the previous state.
* No schema, schedule or device state is touched; `.env` gained only commented
  example lines. Backup taken before the change: `.env.bak-camera-*`.
* Unlinking the Tuya app account is done from the same IoT project page.
