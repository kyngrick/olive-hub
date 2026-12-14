# Vendored browser assets

| File | Version | Source | License |
|---|---|---|---|
| `hls.min.js` | 1.5.17 | `https://cdn.jsdelivr.net/npm/hls.js@1.5.17/dist/hls.min.js` | Apache-2.0 |

`hls.min.js` lets the TV browser play the camera's HLS playlist. It is served
locally by the hub (`GET /camera/hls.js`) so playback never depends on a CDN.
To update it, download a newer build to this path and bump the version above,
then re-run `tests/test_camera_page.py`.
