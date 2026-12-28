"""抓取前一天 RSS 并写入 raw_items.json。不在这里实现逻辑。

用法::

    uv run python scripts/ingest_rss.py --config config.yaml --date 2026-12-23
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from ingest.__main__ import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
