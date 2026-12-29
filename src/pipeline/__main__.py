"""流水线 CLI 入口。

用法::

    uv run python -m pipeline --config config.yaml --output-dir runs/ --date 2026-12-28
    uv run python -m pipeline --dry-run

``--dry-run`` 只打印阶段计划与依赖检查结论，不落盘、不联网。
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

try:
    from pipeline.runner import (
        SKIP_NOT_IMPLEMENTED,
        STATUS_OK,
        STATUS_PLANNED,
        STAGE_ORDER,
        PipelineResult,
        run_pipeline,
    )
except ImportError:  # pragma: no cover - 以 `python -m src.pipeline` 方式运行时的兜底
    from src.pipeline.runner import (
        SKIP_NOT_IMPLEMENTED,
        STATUS_OK,
        STATUS_PLANNED,
        STAGE_ORDER,
        PipelineResult,
        run_pipeline,
    )

logger = logging.getLogger("pipeline.cli")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="财经新闻流水线引擎")
    parser.add_argument("--config", default=None, help="config.yaml 路径，默认仓库根目录的 config.yaml")
    parser.add_argument("--output-dir", default=None, help="运行目录根，默认仓库 runs/")
    parser.add_argument("--date", default=None, help="运行日期 YYYY-MM-DD，默认是配置时区的今天")
    parser.add_argument("--dry-run", action="store_true", help="只输出阶段计划与依赖检查结论，不落盘、不联网")
    return parser


def _print_plan(result: PipelineResult) -> None:
    print("=== 阶段计划（dry-run，不落盘、不联网）===")
    print(f"日期：{result.date}")
    print(f"运行 ID：{result.run_id}")
    print(f"输出目录：{result.run_dir}")
    print("阶段顺序：" + " → ".join(STAGE_ORDER))
    for item in result.stages:
        if item.status == STATUS_PLANNED and not item.reason:
            print(f"  - {item.stage}：将执行")
        else:
            print(f"  - {item.stage}：{item.reason}" + (f"（{item.message}）" if item.message else ""))


def _print_summary(result: PipelineResult) -> None:
    print("=== 流水线执行结果 ===")
    print(f"运行 ID：{result.run_id}")
    print(f"日期：{result.date}")
    print(f"运行目录：{result.run_dir}")
    for item in result.stages:
        if item.status == STATUS_OK:
            print(f"  - {item.stage}：完成" + (f" → {item.artifact}" if item.artifact else ""))
        else:
            print(f"  - {item.stage}：{item.reason or item.message}")
    if result.log_path:
        print(f"留痕文件：{result.log_path}")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    try:
        result = run_pipeline(
            config_path=args.config,
            output_dir=args.output_dir,
            run_on=args.date,
            dry_run=args.dry_run,
        )
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"流水线失败：{exc}", file=sys.stderr)
        return 1

    if result.dry_run:
        _print_plan(result)
        return 0

    _print_summary(result)
    return 0 if result.success else 1


if __name__ == "__main__":
    raise SystemExit(main())
