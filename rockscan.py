#!/usr/bin/env python3
"""Rockscan: remember every Wi-Fi/LAN device and report the ones that are new.

This is deliberately a thin layer on top of ``iot_scan.py``:

* a fast ICMP ping sweep makes every active host answer ARP, so phones,
  laptops, TVs and printers show up even when they expose no IoT port;
* the ARP cache gives IP -> MAC, which is the stable identity;
* the last smart-home report (``iot_devices.json``) supplies friendly
  names, protocols and vendors for the devices it already knows;
* ``rockscan_devices.json`` is the baseline.  Anything whose MAC/IP is not
  in it is "new".

Nothing leaves the local network and no admin rights are needed.

    .\\venv\\Scripts\\python.exe rockscan.py
    .\\venv\\Scripts\\python.exe rockscan.py --json
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import ipaddress
import json
import os
import socket
import sys
import tempfile
import time
from typing import Any, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(BASE_DIR, "rockscan_devices.json")
IOT_REPORT = os.path.join(BASE_DIR, "iot_devices.json")
DEFAULT_TIMEOUT_MS = 350
DEFAULT_CONCURRENCY = 48

# Small, conservative supplement to iot_scan.OUI_VENDORS.  Only prefixes we
# are confident about, so a wrong vendor is never guessed.
EXTRA_OUI = {
    "b8:27:eb": "Raspberry Pi",
    "dc:a6:32": "Raspberry Pi",
    "e4:5f:01": "Raspberry Pi",
    "3c:22:fb": "Apple",
    "f0:18:98": "Apple",
    "a4:83:e7": "Apple",
    "8c:77:12": "Samsung",
    "3c:5a:b4": "Google",
    "44:65:0d": "Amazon",
    "5c:aa:fd": "Sonos",
    "3c:97:0e": "Intel",
    "00:e0:4c": "Realtek",
    "b0:a7:37": "Roku",
    "98:b6:e9": "Nintendo",
    "00:1a:79": "Amazon",
}


def _load(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return json.load(handle)
    except Exception:
        return default


def _atomic(path: str, data: Any) -> None:
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".rockscan-", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        with contextlib.suppress(Exception):
            os.unlink(tmp)
        raise


def primary_subnet() -> str:
    """The /24 behind the default route (the home Wi-Fi), not WSL/VirtualBox."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
        finally:
            sock.close()
        return ip.rsplit(".", 1)[0] + ".0/24"
    except Exception:
        return "192.168.1.0/24"


def _hosts(subnet: str) -> list[str]:
    try:
        network = ipaddress.ip_network(subnet, strict=False)
    except Exception:
        return []
    if network.num_addresses > 1024:
        network = ipaddress.ip_network(subnet.rsplit(".", 1)[0] + ".0/24", strict=False)
    return [str(host) for host in network.hosts()]


def _own_ips(subnet: str) -> set[str]:
    """This machine's own addresses on that subnet (never "new devices")."""
    own: set[str] = set()
    try:
        import ifaddr  # shipped with zeroconf

        for adapter in ifaddr.get_adapters():
            for ip in adapter.ips:
                if isinstance(ip.ip, str) and ip.ip.startswith(subnet.rsplit(".", 1)[0] + "."):
                    own.add(ip.ip)
    except Exception:
        pass
    if not own:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.connect(("8.8.8.8", 80))
                own.add(sock.getsockname()[0])
            finally:
                sock.close()
        except Exception:
            pass
    return own


async def _ping(ip: str, timeout_ms: int) -> None:
    if os.name == "nt":
        args = ["ping", "-n", "1", "-w", str(timeout_ms), "-4", ip]
    else:
        args = ["ping", "-c", "1", "-W", str(max(1, timeout_ms // 1000)), ip]
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await asyncio.wait_for(proc.wait(), timeout=timeout_ms / 1000 + 1.5)
    except Exception:
        if proc is not None and proc.returncode is None:
            with contextlib.suppress(Exception):
                proc.kill()
    finally:
        if proc is not None and proc.returncode is None:
            with contextlib.suppress(Exception):
                await proc.wait()


async def ping_sweep(hosts: list[str], timeout_ms: int = DEFAULT_TIMEOUT_MS,
                     concurrency: int = DEFAULT_CONCURRENCY) -> None:
    """Ping every host so the OS fills its ARP/neighbour table.

    A blocked ICMP reply is fine: the ARP request is sent first, so the
    switch/phone still shows up in ``arp -a``.
    """
    semaphore = asyncio.Semaphore(concurrency)

    async def one(ip: str) -> None:
        async with semaphore:
            await _ping(ip, timeout_ms)

    await asyncio.gather(*(one(ip) for ip in hosts))


def _iot_details() -> dict[str, dict[str, Any]]:
    """Names/protocols from the last smart-home scan, keyed by IP."""
    data = _load(IOT_REPORT, {})
    details: dict[str, dict[str, Any]] = {}
    for row in (data or {}).get("devices", []):
        if isinstance(row, dict) and row.get("ip"):
            details[str(row["ip"])] = {
                "name": row.get("name") or "",
                "vendor": row.get("vendor") or "",
                "protocols": row.get("protocols") or [],
            }
    return details


def _vendor(mac: str, fallback: str = "") -> str:
    if fallback:
        return fallback
    if not mac:
        return ""
    prefix = mac[:8].lower()
    if prefix in EXTRA_OUI:
        return EXTRA_OUI[prefix]
    try:
        import iot_scan

        return iot_scan.vendor_for(mac)
    except Exception:
        return ""


async def _hostname(ip: str) -> str:
    try:
        name, _aliases, _addresses = await asyncio.wait_for(
            asyncio.to_thread(socket.gethostbyaddr, ip), timeout=1.2)
        return (name or "").split(".")[0]
    except Exception:
        return ""


def _key(ip: str, mac: str) -> str:
    # MAC is the identity; fall back to the IP when the neighbour entry has
    # no usable hardware address.
    if mac and len(mac) == 17 and not mac.startswith("(incomplete"):
        return mac.lower()
    return "ip:" + ip


def _sort_ip(row: dict[str, Any]) -> tuple:
    try:
        return tuple(int(part) for part in str(row.get("ip", "")).split("."))
    except Exception:
        return (999, 999, 999, 999)


async def _scan_async(subnet: Optional[str], timeout_ms: int,
                      lookup_names: bool) -> dict[str, Any]:
    import iot_scan

    subnet = subnet or primary_subnet()
    hosts = _hosts(subnet)
    if not hosts:
        raise RuntimeError(f"cannot expand subnet {subnet}")
    own = _own_ips(subnet)

    started = time.time()
    await ping_sweep(hosts, timeout_ms=timeout_ms)

    arp = iot_scan.arp_table()
    details = _iot_details()
    store = _load(STORE, {})
    if not isinstance(store, dict) or not isinstance(store.get("devices"), list):
        store = {"version": 1, "devices": []}
    known: dict[str, dict[str, Any]] = {
        str(row.get("key")): row for row in store["devices"] if isinstance(row, dict)}

    scan_time = time.time()
    rows: list[dict[str, Any]] = []
    new_rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    superseded: set[str] = set()

    for ip, mac in arp.items():
        if ip in own or ip not in hosts:
            continue
        key = _key(ip, mac)
        if key in seen:
            continue
        seen.add(key)
        extra = details.get(ip, {})
        previous = known.get(key) or known.get("ip:" + ip)
        row = {
            "key": key,
            "ip": ip,
            "mac": mac,
            "vendor": _vendor(mac, str(extra.get("vendor") or "")),
            "name": str(extra.get("name") or ""),
            "protocols": list(extra.get("protocols") or []),
            "first_seen": float(previous.get("first_seen") or scan_time) if previous else scan_time,
            "last_seen": scan_time,
            "seen": int(previous.get("seen") or 0) + 1 if previous else 1,
        }
        if previous and previous.get("name") and not row["name"]:
            row["name"] = str(previous["name"])
        # The device may have moved to a new DHCP lease; keep the MAC key and
        # drop the old IP-keyed row so it is not listed twice.
        old_key = str(previous.get("key") or "") if previous else ""
        if old_key and old_key != key:
            superseded.add(old_key)
        if previous is None:
            new_rows.append(row)
        rows.append(row)

    # Friendly names only for devices that just appeared (bounded work).
    if lookup_names and new_rows:
        names = await asyncio.gather(*(_hostname(row["ip"]) for row in new_rows[:10]))
        for row, name in zip(new_rows, names):
            if name and not row["name"]:
                row["name"] = name

    rows.sort(key=_sort_ip)
    new_rows.sort(key=_sort_ip)
    previous_keys = {str(row.get("key")) for row in store["devices"] if isinstance(row, dict)}
    # Keep entries that were not seen this time so a device that sleeps for a
    # few minutes is not announced as new when it wakes up again.
    roster = {row["key"]: row for row in store["devices"]
              if isinstance(row, dict) and str(row.get("key")) not in superseded}
    for row in rows:
        roster[row["key"]] = row

    store.update({
        "version": 1,
        "updated_at": scan_time,
        "last_scan_at": scan_time,
        "last_new": [row["key"] for row in new_rows],
        "last_seen": [row["key"] for row in rows],
        "subnet": subnet,
        "scans": int(store.get("scans") or 0) + 1,
        "devices": sorted(roster.values(), key=_sort_ip),
    })
    _atomic(STORE, store)

    for row in new_rows:
        row["recent"] = True
        row["first_seen_iso"] = time.strftime("%Y-%m-%d %H:%M:%S",
                                              time.localtime(row["first_seen"]))
    return {
        "ok": True,
        "subnet": subnet,
        "scanned_at": scan_time,
        "duration_s": round(scan_time - started, 2),
        "total": len(rows),
        "new": new_rows,
        "new_count": len(new_rows),
        "devices": rows,
        # Nothing is "new" when the roster had to be seeded from scratch.
        "seeded": not previous_keys,
    }


def scan(subnet: Optional[str] = None, timeout_ms: int = DEFAULT_TIMEOUT_MS,
         lookup_names: bool = True) -> dict[str, Any]:
    """Run one Rockscan pass synchronously (safe to call from a worker thread)."""
    return asyncio.run(_scan_async(subnet, timeout_ms, lookup_names))


def roster() -> dict[str, Any]:
    """Everything Rockscan remembers, without touching the network."""
    store = _load(STORE, {})
    if not isinstance(store, dict):
        return {"devices": [], "updated_at": 0, "scans": 0}
    store.setdefault("devices", [])
    store["devices"].sort(key=_sort_ip)
    return store


def main() -> int:
    parser = argparse.ArgumentParser(description="Find new Wi-Fi/LAN devices")
    parser.add_argument("--subnet", default="", help="CIDR (default: home subnet)")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_MS,
                        help="ping timeout in milliseconds")
    parser.add_argument("--no-names", action="store_true", help="skip reverse DNS")
    parser.add_argument("--json", action="store_true", help="print the raw result")
    args = parser.parse_args()
    result = scan(args.subnet or None, args.timeout, not args.no_names)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    print(f"Rockscan: {result['total']} device(s) on {result['subnet']} "
          f"in {result['duration_s']}s")
    if result["seeded"]:
        print("Baseline saved; nothing is new on the first run.")
    elif result["new"]:
        print(f"\n{result['new_count']} new device(s):")
        for row in result["new"]:
            label = row.get("name") or row.get("vendor") or "unknown"
            print(f"  {row['ip']:<15} {label:<24} {row.get('mac') or ''}")
    else:
        print("Nothing new since the last scan.")
    print(f"\nJSON: {STORE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
