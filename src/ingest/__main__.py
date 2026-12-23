"""采集入口。

用法::

    uv run python -m ingest --config config.yaml --date 2026-12-23
    uv run python scripts/ingest_rss.py --config config.yaml --date 2026-12-23

``--date`` 是运行日期。保留该日的前一天（配置时区 00:00 到 23:59，两端都含）。
单个源失败不会让进程失败；一个条目都写不出来、配置非法或契约校验失败时退出码为 1。
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from pydantic import ValidationError

from .rss_fetcher import IngestError, run_ingest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="抓取前一天的 RSS，去重后写入 raw_items.json")
    parser.add_argument("--config", default=None, help="config.yaml 路径，默认仓库根目录的 config.yaml")
    parser.add_argument("--date", default=None, help="运行日期 YYYY-MM-DD，默认是配置时区的今天")
    parser.add_argument("--base-dir", default=None, help="运行目录根，默认仓库 runs/")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    base_dir = Path(args.base_dir) if args.base_dir else None
    try:
        result = run_ingest(config_path=args.config, run_on=args.date, base_dir=base_dir)
    except (IngestError, FileNotFoundError, ValueError, ValidationError, OSError) as exc:
        print(f"采集失败：{exc}", file=sys.stderr)
        failed = getattr(exc, "failed_feeds", None) or []
        if failed:
            print("失败源：", file=sys.stderr)
            for item in failed:
                print(f"  {item.url} {item.error}", file=sys.stderr)
        return 1
    print(result.output_path)
    if result.failed_feeds:
        # 部分源失败不影响退出码，但要把清单打出来，方便从日志和终端两边核对。
        print(f"失败源 {len(result.failed_feeds)} 个，其余源已写入", file=sys.stderr)
        for item in result.failed_feeds:
            print(f"  {item.url} {item.error}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
