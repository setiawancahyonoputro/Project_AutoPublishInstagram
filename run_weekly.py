"""Standalone weekly execution script for Windows Task Scheduler or cron."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.pipeline import run_weekly_pipeline


def main() -> int:
    result = run_weekly_pipeline()
    print(
        json.dumps(
            {
                "edition_id": result["edition_id"],
                "edition_dir": result["edition_dir"],
                "stories_selected": result["stories_selected"],
                "slides": result["render"]["slides"],
                "publish": result["publish"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
