#!/usr/bin/env python3
"""Run the LAN scanner off the voice turn and stage newly found devices.

iot_scan.py has its own argparse and calls asyncio.run(), so it must run as a
subprocess.  Staged rows in iot_pending.json deliberately have blank id/key:
IotRegistry ignores those until you paste a real local key.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SCAN_SCRIPT = os.path.join(BASE_DIR, "iot_scan.py")
REPORT = os.path.join(BASE_DIR, "iot_devices.json")
PENDING = os.path.join(BASE_DIR, "iot_pending.json")
DEFAULT_SUBNET = "192.168.1.0/24"


def _load(path: str) -> dict | list:
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return json.load(handle)
    except Exception:
        return {} if path == REPORT else []


def _atomic(path: str, data) -> None:
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".olive-iot-", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except Exception:
            pass
        raise


async def run_scan(subnet: str = DEFAULT_SUBNET, timeout_sec: float = 45.0) -> dict:
    cmd = [sys.executable, SCAN_SCRIPT, "--subnet", subnet,
           "--timeout", "0.35", "--out", REPORT]
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=BASE_DIR,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
    if proc.returncode not in (0, 1):
        raise RuntimeError(err.decode("utf-8", "replace")[-300:])
    data = _load(REPORT)
    if not isinstance(data, dict) or not data.get("devices"):
        raise RuntimeError("scanner produced no device list")
    return data


def known_ips() -> set[str]:
    ips: set[str] = set()
    for path in (REPORT, PENDING):
        data = _load(path)
        if isinstance(data, dict):
            for row in data.get("devices", []):
                if row.get("ip"):
                    ips.add(str(row["ip"]))
        elif isinstance(data, list):
            for row in data:
                if row.get("ip"):
                    ips.add(str(row["ip"]))
    keys = os.path.join(BASE_DIR, "iot_keys.json")
    data = _load(keys)
    rows = data.get("devices", []) if isinstance(data, dict) else data
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("ip"):
            ips.add(str(row["ip"]))
    return ips


def new_since(previous: dict, current: dict, known: set[str] | None = None) -> list[dict]:
    known = known if known is not None else known_ips()
    old = {str(d.get("ip")) for d in (previous or {}).get("devices", [])
           if isinstance(d, dict)}
    found = []
    for row in current.get("devices", []):
        if not isinstance(row, dict) or not row.get("ip"):
            continue
        ip = str(row["ip"])
        if ip in old or ip in known:
            continue
        if (row.get("protocols") or row.get("controllable")) and not str(row.get("name", "")).lower().startswith("starlink"):
            found.append(row)
    return found


def stage(new: list[dict]) -> int:
    rows = _load(PENDING)
    if not isinstance(rows, list):
        rows = []
    existing = {str(r.get("ip")) for r in rows if isinstance(r, dict)}
    added = 0
    for device in new:
        ip = str(device.get("ip") or "")
        if not ip or ip in existing:
            continue
        protocols = device.get("protocols") or []
        rows.append({
            "name": device.get("name") or f"new device {ip}",
            "aliases": [],
            "ip": ip,
            "id": "",
            "key": "",
            "version": "3.4",
            "kind": "bulb" if any(p in protocols for p in ("tuya", "yeelight", "wiz"))
                    else "unknown",
            "protocol": ", ".join(protocols),
            "mac": device.get("mac", ""),
            "vendor": device.get("vendor", ""),
            "detail": device.get("detail", ""),
            "discovered_at": time.time(),
        })
        existing.add(ip)
        added += 1
    if added:
        _atomic(PENDING, rows)
    return added
