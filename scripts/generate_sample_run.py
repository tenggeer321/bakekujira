"""用假数据生成示例运行产物 ``runs/test/manifest.json``。

不联网、不调用任何外部 API。

用法::

    uv run python scripts/generate_sample_run.py
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from common.fixtures import write_sample_run  # noqa: E402
from common.paths import RUNS_DIR  # noqa: E402


if __name__ == "__main__":
    print(f"wrote {write_sample_run(RUNS_DIR)}")
