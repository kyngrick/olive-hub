#!/usr/bin/env python3
"""Clean ASR noise out of Olive's permanent memory.

The store accumulated entries like ``your punch is nice!`` and
``your likes that sense message to julia is ...`` from misheard sentences.
Those facts and notes are injected into every LLM prompt, which is part of
why Olive sometimes answers with something unrelated.

Usage (from the olive_assist_v2 folder):

    .venv\\Scripts\\python.exe tools\\clean_memory.py            # dry run
    .venv\\Scripts\\python.exe tools\\clean_memory.py --apply    # rewrite

The dry run prints every fact/note/topic it would drop. ``--apply`` first
copies the current file to ``data/backups/`` so it can be restored.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from typing import Any

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from memory import _fact_ok, _note_ok  # noqa: E402

MEMORY_FILE = os.path.join(BASE, "olive_memory.json")
BACKUP_DIR = os.path.join(BASE, "data", "backups")


def load(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8-sig") as handle:
        return json.load(handle)


def plan(data: dict[str, Any], extra_drop: tuple[str, ...] = ()
         ) -> tuple[dict[str, Any], list[str], list[str], list[str]]:
    facts = data.get("facts") or {}
    extra = {k.strip().lower() for k in extra_drop if k.strip()}
    keep_facts: dict[str, Any] = {}
    dropped_facts: list[str] = []
    for key, entry in facts.items():
        value = entry.get("value") if isinstance(entry, dict) else entry
        if str(key).strip().lower() in extra:
            dropped_facts.append(f"{key} = {value} (requested)")
        elif _fact_ok(str(key), str(value or "")):
            keep_facts[key] = entry
        else:
            dropped_facts.append(f"{key} = {value}")

    notes = data.get("notes") or []
    keep_notes = [n for n in notes if isinstance(n, dict) and _note_ok(n.get("text", ""))]
    dropped_notes = [str(n.get("text")) for n in notes
                     if not (isinstance(n, dict) and _note_ok(n.get("text", "")))]

    topics = data.get("topics") or []
    keep_topics = [t for t in topics if isinstance(t, dict) and _note_ok(t.get("text", ""))]
    dropped_topics = [str(t.get("text")) for t in topics
                      if not (isinstance(t, dict) and _note_ok(t.get("text", "")))]

    cleaned = dict(data)
    cleaned["facts"] = keep_facts
    cleaned["notes"] = keep_notes
    cleaned["topics"] = keep_topics
    return cleaned, dropped_facts, dropped_notes, dropped_topics


def report(title: str, items: list[str]) -> None:
    print(f"\n{title}: {len(items)}")
    for item in items:
        print("  - " + item[:140])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="rewrite olive_memory.json (a backup is kept)")
    parser.add_argument("--drop", default="",
                        help="extra fact keys to remove, comma separated")
    parser.add_argument("--file", default=MEMORY_FILE)
    args = parser.parse_args()

    if not os.path.isfile(args.file):
        print(f"No memory file at {args.file}")
        return 1

    data = load(args.file)
    cleaned, dropped_facts, dropped_notes, dropped_topics = plan(
        data, tuple(args.drop.split(",")) if args.drop else ())
    report("Facts to drop", dropped_facts)
    report("Notes to drop", dropped_notes)
    report("Topics to drop", dropped_topics)
    total = len(dropped_facts) + len(dropped_notes) + len(dropped_topics)
    print(f"\nKept: {len(cleaned['facts'])} facts, {len(cleaned['notes'])} notes, "
          f"{len(cleaned['topics'])} topics. Drop: {total}.")

    if not args.apply:
        print("\nDry run only. Re-run with --apply to rewrite the file.")
        return 0
    if not total:
        print("Nothing to change.")
        return 0

    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d-%H%M%S")
    backup = os.path.join(BACKUP_DIR, f"olive_memory-{stamp}.json")
    shutil.copy2(args.file, backup)
    cleaned["updated_at"] = time.time()
    tmp = args.file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(cleaned, handle, indent=2, ensure_ascii=False)
    os.replace(tmp, args.file)
    print(f"\nWrote {args.file}\nBackup: {backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
