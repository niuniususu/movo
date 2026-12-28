"""Move legacy inline-HTML artifacts into AssetHub object storage.

Dry-run by default::

    python scripts/backfill_legacy_assets.py
    python scripts/backfill_legacy_assets.py --apply

Safe to re-run: already-migrated artifacts (with ``asset_id``) are skipped.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

_SERVICE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVICE_ROOT not in sys.path:
    sys.path.insert(0, _SERVICE_ROOT)

from app.assets.backfill import backfill_html_artifacts  # noqa: E402
from app.core.db import close_db, init_db  # noqa: E402


async def _run(limit: int, apply: bool) -> dict[str, int]:
    init_db()
    try:
        return await backfill_html_artifacts(limit=limit, apply=apply)
    finally:
        close_db()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=5000)
    parser.add_argument("--apply", action="store_true", help="write changes (default is dry-run)")
    args = parser.parse_args()
    result = asyncio.run(_run(max(1, args.limit), args.apply))
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result.get("failed") else 0


if __name__ == "__main__":
    raise SystemExit(main())
