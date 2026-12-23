"""run_id 生成与运行目录隔离。

目录布局::

    runs/<date>/<run_id>/

``run_id`` 形如 ``20261223T081500Z-a1b2c3``（UTC 时间戳 + 6 位随机后缀）。
所有模块产物都写在该目录内，JSON 里必须带 ``run_id``，互相之间只通过文件通信。
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

#: 仓库根目录（src/common/paths.py -> src/common -> src -> <repo>）
REPO_ROOT = Path(__file__).resolve().parents[2]

#: 运行产物根目录
RUNS_DIR = REPO_ROOT / "runs"

#: run_id 中的随机后缀长度
RANDOM_SUFFIX_LENGTH = 6

RUN_ID_FORMAT = "%Y%m%dT%H%M%SZ"


def generate_run_id(now: datetime | None = None) -> str:
    """生成形如 ``20261223T081500Z-a1b2c3`` 的 run_id。"""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    stamp = moment.astimezone(timezone.utc).strftime(RUN_ID_FORMAT)
    suffix = secrets.token_hex(RANDOM_SUFFIX_LENGTH // 2)
    return f"{stamp}-{suffix}"


def run_date(now: datetime | None = None) -> str:
    """运行日期（``YYYY-MM-DD``），按 UTC 计算，与 run_id 时间戳保持一致。"""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d")


def run_dir(
    run_id: str | None = None,
    date: str | None = None,
    base_dir: str | Path | None = None,
    *,
    create: bool = False,
) -> Path:
    """返回（并可选创建）``runs/<date>/<run_id>/`` 目录。"""
    resolved_id = run_id or generate_run_id()
    resolved_date = date or run_date()
    base = Path(base_dir) if base_dir else RUNS_DIR
    path = base / resolved_date / resolved_id
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def write_json(path: str | Path, payload: Any) -> Path:
    """写 JSON 文件（UTF-8、保留中文）。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def read_json(path: str | Path) -> Any:
    """读 JSON 文件。"""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_error(
    directory: str | Path,
    run_id: str,
    stage: str,
    message: str,
    *,
    detail: str | None = None,
) -> Path:
    """写入 ``error.json``，至少包含 run_id / stage / message。"""
    payload: dict[str, Any] = {
        "run_id": run_id,
        "stage": stage,
        "message": message,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if detail:
        payload["detail"] = detail
    return write_json(Path(directory) / "error.json", payload)


__all__ = [
    "RANDOM_SUFFIX_LENGTH",
    "REPO_ROOT",
    "RUNS_DIR",
    "generate_run_id",
    "read_json",
    "run_date",
    "run_dir",
    "write_error",
    "write_json",
]
