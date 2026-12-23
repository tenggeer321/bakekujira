"""重新生成 JSON Schema 契约文件。

用法::

    uv run python scripts/export_schema.py
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from common.contracts import export_schema  # noqa: E402


if __name__ == "__main__":
    print(f"wrote {export_schema()}")
