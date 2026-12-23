"""假数据样例，用于 Schema 校验与离线测试。

这里的所有内容都是手写的占位数据，**不来自任何真实 RSS 或外部 API**。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .contracts import (
    AssetManifest,
    BriefScript,
    ManifestItem,
    NewsItem,
    RawItems,
)

SAMPLE_RUN_ID = "20261223T081500Z-a1b2c3"
SAMPLE_DATE = "2026-12-23"
SAMPLE_TIMEZONE = "Asia/Shanghai"

_SAMPLE_ITEMS: list[dict[str, Any]] = [
    {
        "title": "示例新闻一：央行开展逆回购操作",
        "narration": "示例新闻一的口播稿，用于离线校验数据契约，不含任何真实市场信息。",
        "image_keywords": ["city skyline", "central bank"],
        "source_name": "示例财经媒体",
        "source_url": "https://example.com/news/1",
        "published_at": "2026-12-23T08:15:00+08:00",
        "summary": "示例摘要一。",
        "image_urls": ["https://example.com/images/1.jpg"],
    },
    {
        "title": "示例新闻二：新能源销量创新高",
        "narration": "示例新闻二的口播稿，用于离线校验数据契约，不含任何真实市场信息。",
        "image_keywords": ["electric car", "charging station"],
        "source_name": "示例财经媒体",
        "source_url": "https://example.com/news/2",
        "published_at": "2026-12-23T08:20:00+08:00",
    },
    {
        "title": "示例新闻三：半导体行业景气度回升",
        "narration": "示例新闻三的口播稿，用于离线校验数据契约，不含任何真实市场信息。",
        "image_keywords": ["semiconductor wafer", "chip"],
        "source_name": "示例科技媒体",
        "source_url": "https://example.com/news/3",
    },
    {
        "title": "示例新闻四：黄金价格窄幅震荡",
        "narration": "示例新闻四的口播稿，用于离线校验数据契约，不含任何真实市场信息。",
        "image_keywords": ["gold bars", "trading screen"],
        "source_name": "示例市场媒体",
        "source_url": "https://example.com/news/4",
    },
    {
        "title": "示例新闻五：航运运价指数回落",
        "narration": "示例新闻五的口播稿，用于离线校验数据契约，不含任何真实市场信息。",
        "image_keywords": ["container ship", "port"],
        "source_name": "示例行业媒体",
        "source_url": "https://example.com/news/5",
    },
]


def sample_news_items() -> list[dict[str, Any]]:
    """返回 5 条假新闻条目（深拷贝，可安全修改）。"""
    import copy

    return copy.deepcopy(_SAMPLE_ITEMS)


def sample_brief_payload(
    run_id: str = SAMPLE_RUN_ID,
    date: str = SAMPLE_DATE,
    timezone_name: str = SAMPLE_TIMEZONE,
) -> dict[str, Any]:
    """构造合法的 BriefScript 原始字典。"""
    return {
        "run_id": run_id,
        "date": date,
        "timezone": timezone_name,
        "news_count": len(_SAMPLE_ITEMS),
        "items": sample_news_items(),
    }


def sample_brief(
    run_id: str = SAMPLE_RUN_ID,
    date: str = SAMPLE_DATE,
    timezone_name: str = SAMPLE_TIMEZONE,
) -> BriefScript:
    """构造合法的 BriefScript 模型。"""
    return BriefScript.model_validate(
        sample_brief_payload(run_id=run_id, date=date, timezone_name=timezone_name)
    )


def sample_manifest_payload(
    run_id: str = SAMPLE_RUN_ID,
    date: str = SAMPLE_DATE,
    timezone_name: str = SAMPLE_TIMEZONE,
) -> dict[str, Any]:
    """构造合法的 AssetManifest 原始字典。"""
    items = []
    for index in range(len(_SAMPLE_ITEMS)):
        items.append(
            {
                "audio_path": f"runs/{date}/{run_id}/audio/{index + 1}.mp3",
                "audio_duration_sec": 18.5 + index,
                "subtitle_path": f"runs/{date}/{run_id}/subtitle/{index + 1}.srt",
                "image_paths": [
                    f"runs/{date}/{run_id}/images/{index + 1}_a.jpg",
                    f"runs/{date}/{run_id}/images/{index + 1}_b.jpg",
                ],
                "card_path": f"runs/{date}/{run_id}/cards/{index + 1}.jpg",
            }
        )
    total = round(sum(item["audio_duration_sec"] for item in items), 2)
    return {
        "run_id": run_id,
        "date": date,
        "timezone": timezone_name,
        "total_duration_sec": total,
        "items": items,
    }


def sample_manifest(
    run_id: str = SAMPLE_RUN_ID,
    date: str = SAMPLE_DATE,
    timezone_name: str = SAMPLE_TIMEZONE,
) -> AssetManifest:
    """构造合法的 AssetManifest 模型。"""
    return AssetManifest.model_validate(
        sample_manifest_payload(run_id=run_id, date=date, timezone_name=timezone_name)
    )


def sample_raw_items_payload(
    run_id: str = SAMPLE_RUN_ID,
    date: str = SAMPLE_DATE,
    timezone_name: str = SAMPLE_TIMEZONE,
) -> dict[str, Any]:
    """构造合法的 RawItems 原始字典（采集模块产物格式）。"""
    return {
        "run_id": run_id,
        "date": date,
        "timezone": timezone_name,
        "items": [
            {
                "title": f"原始条目 {index + 1}",
                "url": f"https://example.com/raw/{index + 1}",
                "source_name": "示例财经媒体",
                "published_at": "2026-12-23T08:15:00+08:00",
                "summary": f"原始条目 {index + 1} 的摘要。",
            }
            for index in range(len(_SAMPLE_ITEMS))
        ],
    }


def sample_raw_items(
    run_id: str = SAMPLE_RUN_ID,
    date: str = SAMPLE_DATE,
    timezone_name: str = SAMPLE_TIMEZONE,
) -> RawItems:
    """构造合法的 RawItems 模型。"""
    return RawItems.model_validate(
        sample_raw_items_payload(run_id=run_id, date=date, timezone_name=timezone_name)
    )


def sample_models() -> tuple[BriefScript, AssetManifest]:
    """返回 (BriefScript, AssetManifest) 假数据模型。"""
    return sample_brief(), sample_manifest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_sample_run(runs_dir: str | Path) -> Path:
    """用假数据生成 ``runs/test/manifest.json``（同时落一份 brief.json）。

    返回 manifest.json 的路径。
    """
    from .paths import write_json

    base = Path(runs_dir)
    brief = sample_brief()
    manifest = sample_manifest()

    write_json(base / "test" / "brief.json", brief.to_dict())
    manifest_path = write_json(base / "test" / "manifest.json", manifest.to_dict())
    return manifest_path


def main() -> None:
    """命令行入口：生成 runs/test/manifest.json。"""
    from .paths import RUNS_DIR

    path = write_sample_run(RUNS_DIR)
    print(f"wrote {path}")


if __name__ == "__main__":  # pragma: no cover
    main()


__all__ = [
    "ManifestItem",
    "NewsItem",
    "RawItems",
    "SAMPLE_DATE",
    "SAMPLE_RUN_ID",
    "SAMPLE_TIMEZONE",
    "sample_brief",
    "sample_brief_payload",
    "sample_manifest",
    "sample_manifest_payload",
    "sample_models",
    "sample_news_items",
    "sample_raw_items",
    "sample_raw_items_payload",
    "write_sample_run",
]
