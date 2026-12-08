#!/usr/bin/env python3
"""Cache Antigravity `/usage` model quota output for the status line.

Usage:
  pbpaste | python3 agy-quota-cache.py
  python3 agy-quota-cache.py usage-output.txt
"""
import argparse
import re
import sys
import time
from pathlib import Path

from status import (
    QUOTA_CACHE_FILE, STATUS_STATE_FILE, normalize_model_name, quota_scope,
    SNAPSHOT_VERSION, read_json_file, write_json_atomic,
)


def parse_usage(text: str) -> dict:
    models = {}
    current = None

    for raw_line in text.splitlines():
        line = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", raw_line).strip()
        if not line:
            continue

        header = re.match(r"^([A-Za-z][A-Za-z0-9 ._-]+(?:\([^)]*\))?)\s*$", line)
        if header and "quota" not in line.lower() and "available" not in line.lower():
            current = " ".join(header.group(1).split())
            continue

        pct = re.search(r"(\d{1,3})\s*%", line)
        if current and pct:
            remaining = max(0, min(100, int(pct.group(1))))
            entry = {
                "name": current,
                "remaining_percentage": remaining,
                "source": "/usage",
            }
            refresh = re.search(r"refreshes\s+in\s+(.+)$", line, re.IGNORECASE)
            if refresh:
                entry["refreshes_in"] = refresh.group(1).strip()
            models[normalize_model_name(current)] = entry
            continue

        if current and "quota available" in line.lower():
            models.setdefault(
                normalize_model_name(current),
                {
                    "name": current,
                    "remaining_percentage": 100,
                    "source": "/usage",
                },
            )

    return models


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--email", help="account that produced the copied /usage output")
    parser.add_argument("--plan", help="subscription plan for that account")
    args = parser.parse_args()
    text = args.file.read_text(encoding="utf-8-sig") if args.file else sys.stdin.read().lstrip("\ufeff")
    models = parse_usage(text)
    if not models:
        print("No /usage model quota rows found.", file=sys.stderr)
        return 1
    scope = quota_scope(read_json_file(STATUS_STATE_FILE))
    if args.email is not None:
        if scope["email"].casefold() != args.email.strip().casefold():
            scope["plan_tier"] = ""
        scope["email"] = args.email.strip()
    if args.plan is not None:
        scope["plan_tier"] = args.plan.strip()
    if not scope["email"]:
        parser.error("Use --email to identify the account for this snapshot.")
    write_json_atomic(QUOTA_CACHE_FILE, {
        "snapshot_version": SNAPSHOT_VERSION, "timestamp": time.time(), "scope": scope, "models": models,
    })
    print(f"Cached {len(models)} model quota entries to {QUOTA_CACHE_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
