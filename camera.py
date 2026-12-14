"""Live camera page for the bedroom TV.

The camera at 192.168.1.213 is a Tuya/AI-Link IPC: it listens on no local
port and answers no ONVIF/RTSP probe, so the only free stream is the Tuya
cloud one. Tuya hands back a short-lived HLS playlist. The TV browser cannot
play m3u8 on its own, so the hub serves a small page that uses a locally
vendored hls.js (static/hls.min.js).

Configuration (.env):

    CAMERA_STREAM_URL=   # optional fixed HLS/MP4 URL; skips the Tuya API
    CAMERA_NAME=Camera   # Tuya device name used when CAMERA_STREAM_URL is empty
    CAMERA_DEVICE_ID=    # optional: pin the Tuya device instead of name matching

Routes (registered by olive_hub.py, no token: the TV browser has no way to
send one, so these are LAN-open by design):

    GET /camera        the player page
    GET /camera/hls.js the vendored player
    GET /camera/stream {"url": "...", "type": "hls"} or {"error": "..."}
"""

from __future__ import annotations

import asyncio
import html
import logging
import os
import socket
import time
from typing import Any, Optional

log = logging.getLogger("olive.camera")

HERE = os.path.dirname(os.path.abspath(__file__))
HLS_JS = os.path.join(HERE, "static", "hls.min.js")

# Tuya meters allocate calls per project/minute; a page reload should not
# burn one, and the allocated playlist stays valid for a few minutes.
ALLOCATE_TTL = 240.0


class CameraUnavailable(Exception):
    """Raised when no stream URL can be produced (no config, no device)."""


def lan_ip() -> str:
    """Best-effort LAN address of this machine (no packets are sent)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


class Camera:
    """Resolves a playable stream URL and serves the TV page."""

    def __init__(self, settings, tuya: Any = None, port: Optional[int] = None) -> None:
        self.settings = settings
        self.tuya = tuya
        self.port = int(port or getattr(settings, "hub_port", 8765) or 8765)
        self._url = ""
        self._url_at = 0.0
        self.last_error = ""

    # -- address ---------------------------------------------------------
    @property
    def page_url(self) -> str:
        return f"http://{lan_ip()}:{self.port}/camera"

    # -- stream ----------------------------------------------------------
    def _static_url(self) -> str:
        return str(getattr(self.settings, "camera_stream_url", "") or "").strip()

    async def _tuya_url(self) -> str:
        if self.tuya is None or not getattr(self.tuya, "enabled", False):
            raise CameraUnavailable(
                "No stream configured. Set CAMERA_STREAM_URL, or link the "
                "camera to the Tuya IoT project and set CAMERA_NAME."
            )
        device_id = str(getattr(self.settings, "camera_device_id", "") or "").strip()
        if not device_id:
            name = str(getattr(self.settings, "camera_name", "") or "camera").strip()
            device = await self.tuya.resolve(name)
            if not device:
                devices = await self.tuya.devices()
                names = ", ".join(str(d.get("name") or "?") for d in devices[:12])
                raise CameraUnavailable(
                    f"No Tuya device matched {name!r}. Linked devices: "
                    f"{names or 'none'}."
                )
            device_id = str(device.get("id") or "")
        if not device_id:
            raise CameraUnavailable("Tuya device has no id")

        def allocate() -> Any:
            return self.tuya._client().cloudrequest(  # noqa: SLF001 - shared client
                f"/v1.0/devices/{device_id}/stream/actions/allocate",
                action="POST",
                post={"type": "hls"},
            )

        try:
            raw = await asyncio.to_thread(allocate)
        except Exception as exc:
            raise CameraUnavailable(f"Tuya stream request failed: {exc}") from exc
        if not isinstance(raw, dict):
            raise CameraUnavailable("Unexpected Tuya stream response")
        if raw.get("success") is False or raw.get("code") not in (None, 0, "0"):
            detail = raw.get("msg") or raw.get("code") or "unknown error"
            raise CameraUnavailable(f"Tuya refused the stream: {detail}")
        result = raw.get("result") if isinstance(raw.get("result"), dict) else raw
        url = str((result or {}).get("url") or "").strip()
        if not url:
            raise CameraUnavailable("Tuya returned no stream URL")
        return url

    async def stream_url(self, refresh: bool = False) -> str:
        """Return a playable URL, cached briefly to spare the Tuya quota."""
        static = self._static_url()
        if static:
            return static
        if (not refresh) and self._url and (time.monotonic() - self._url_at) < ALLOCATE_TTL:
            return self._url
        url = await self._tuya_url()
        self._url, self._url_at = url, time.monotonic()
        return url

    # -- routes ----------------------------------------------------------
    def page_html(self) -> str:
        name = html.escape(str(getattr(self.settings, "camera_name", "") or "Camera"))
        return _PAGE.replace("{{NAME}}", name)

    async def page(self, _request) -> Any:
        from aiohttp import web

        return web.Response(
            text=self.page_html(),
            content_type="text/html",
            headers={"Cache-Control": "no-store"},
        )

    async def hls(self, _request) -> Any:
        from aiohttp import web

        try:
            with open(HLS_JS, "rb") as handle:
                body = handle.read()
        except OSError:
            return web.Response(status=404, text="hls.js missing")
        return web.Response(body=body, content_type="application/javascript",
                            headers={"Cache-Control": "max-age=86400"})

    async def stream(self, request) -> Any:
        from aiohttp import web

        refresh = request.query.get("refresh") in ("1", "true", "yes")
        try:
            url = await self.stream_url(refresh=refresh)
        except CameraUnavailable as exc:
            self.last_error = str(exc)
            log.warning("camera: %s", exc)
            return web.json_response({"error": str(exc)}, status=503)
        except Exception as exc:  # noqa: BLE001 - never break the page
            self.last_error = f"unexpected: {exc}"
            log.exception("camera stream failed")
            return web.json_response({"error": "stream failed"}, status=500)
        kind = "hls" if "m3u8" in url.lower() else "video"
        log.info("camera: serving %s stream to %s", kind,
                 getattr(request, "remote", "?"))
        return web.json_response({"url": url, "type": kind},
                                 headers={"Cache-Control": "no-store"})

    def status(self) -> dict[str, Any]:
        return {
            "configured": bool(self._static_url() or getattr(self.tuya, "enabled", False)),
            "page": self.page_url,
            "cached": bool(self._url),
            "error": self.last_error,
        }

    def register(self, app) -> None:
        app.router.add_get("/camera", self.page)
        app.router.add_get("/camera/hls.js", self.hls)
        app.router.add_get("/camera/stream", self.stream)


_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{NAME}}</title>
<style>
  html,body{margin:0;height:100%;background:#000;overflow:hidden;cursor:none}
  video{width:100%;height:100%;object-fit:contain;background:#000}
  #msg{position:fixed;inset:0;display:flex;align-items:center;justify-content:center;
       flex-direction:column;gap:.6em;color:#ddd;font:500 28px/1.4 system-ui,sans-serif;
       text-align:center;padding:2em;cursor:default}
  #msg small{font-size:18px;color:#888;font-weight:400}
</style>
</head>
<body>
<video id="v" autoplay muted playsinline></video>
<div id="msg">Connecting&hellip;<small>{{NAME}}</small></div>
<script src="/camera/hls.js"></script>
<script>
(function () {
  var v = document.getElementById('v');
  var box = document.getElementById('msg');
  var player = null, lastTick = 0, lastTime = 0;

  function show(text, sub) {
    box.style.display = 'flex';
    box.innerHTML = text + (sub ? '<small>' + sub + '</small>' : '');
  }
  function hide() { box.style.display = 'none'; }

  function start(url) {
    stop();
    if (window.Hls && Hls.isSupported()) {
      player = new Hls({ lowLatencyMode: false, liveSyncDurationCount: 3,
                         manifestLoadingMaxRetry: 4, fragLoadingMaxRetry: 6 });
      player.on(Hls.Events.ERROR, function (_e, data) {
        if (data && data.fatal) { show('Reconnecting&hellip;', 'stream interrupted'); load(); }
      });
      player.loadSource(url);
      player.attachMedia(v);
      hide();
      return;
    }
    if (v.canPlayType('application/vnd.apple.mpegurl') || url.indexOf('.mp4') > -1) {
      v.src = url;
      hide();
      return;
    }
    show('This player cannot show the stream', 'HLS is not supported');
  }

  function stop() {
    if (player) { try { player.destroy(); } catch (e) {} player = null; }
    try { v.removeAttribute('src'); v.load(); } catch (e) {}
  }

  function load() {
    show('Connecting&hellip;', '{{NAME}}');
    fetch('/camera/stream', { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (!data || !data.url) {
          show('Camera unavailable', (data && data.error) ? data.error : 'no stream');
          setTimeout(load, 15000);
          return;
        }
        start(data.url);
      })
      .catch(function () {
        show('Hub unreachable', 'will retry');
        setTimeout(load, 10000);
      });
  }

  // Live HLS can stall on a flaky Wi-Fi link; reload with a fresh URL when
  // playback has not advanced for a while.
  setInterval(function () {
    var t = v.currentTime;
    if (!v.paused && t > 0 && t !== lastTime) { lastTime = t; lastTick = Date.now(); return; }
    if (!lastTick) { lastTick = Date.now(); return; }
    if (Date.now() - lastTick > 20000) { lastTick = Date.now(); load(); }
  }, 3000);

  v.addEventListener('click', function () { load(); });
  load();
})();
</script>
</body>
</html>
"""
