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
from zoneinfo import ZoneInfo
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


def run_date(now: datetime | None = None, *, tzname: str | None = None) -> str:
    """运行日期（``YYYY-MM-DD``），根据配置的时区计算，`tzname` 默认为 config.yaml 的 timezone。

    业务上 ``runs/<date>/`` 是按发布时区分组的，因此必须使用配置时的时区，而不是 UTC。
    `run_id` 的时间戳仍用 UTC（跨机器唯一性），但目录日期段用配置的时区，两者不再保证同日。

    :param now: 给定的日期时刻；None 时用当前时间
    :param tzname: 用于计算日期的时区名称（如"Asia/Shanghai"）；若 `now` 无时区则必填
    :return: 形如"2024-03-20"的字符串
    :raises ValueError: 当 `now` 无时区且 `tzname` 未给，或 `tzname` 非法

    示例：run_date(datetime(2024,3,19,23,0,tzinfo=ZoneInfo("Asia/Shanghai"))) -> "2024-03-20"
    """
    moment = now or datetime.now(timezone.utc)
    
    # 若 given datetime 无时区且 tzname 未给，抛出错误
    if moment.tzinfo is None and tzname is None:
        raise ValueError("run_date(): naive datetime needs tzname argument")
    
    # 若 naive datetime 且 tzname 给了则用该时区；若 moment 已有时区保持不变
    if moment.tzinfo is None and tzname is not None:
        moment = moment.replace(tzinfo=ZoneInfo(tzname))
    
    # 确保有 timezone info
    if moment.tzinfo is None:
        raise ValueError("run_date(): datetime must have timezone info")

    return moment.astimezone(ZoneInfo(tzname or "UTC")).date().isoformat()


def run_dir(
    run_id: str | None = None,
    date: str | None = None,
    base_dir: str | Path | None = None,
    *,
    create: bool = False,
) -> Path:
    """返回（并可选创建）``runs/<date>/<run_id>/`` 目录。

    `date` 参数由调用方提供；内部调用（无显式 date 时）会按配置的时区计算。
    业务上 ``runs/<date>/`` 是按发布时区分组的，因此必须使用配置时的时区。
    """
    if date is None:
        # 默认用当前时刻和配置时区算日期
        from common.config import load_config
        cfg = load_config()
        tzname = getattr(cfg, 'timezone', 'Asia/Shanghai')
        date = run_date(tzname=tzname)
    resolved_id = run_id or generate_run_id()
    base = Path(base_dir) if base_dir else RUNS_DIR
    path = base / date / resolved_id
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
