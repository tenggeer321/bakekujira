"""公共库：数据契约、配置加载、运行目录与假数据。"""

from .contracts import (
    NEWS_COUNT,
    AssetManifest,
    BriefScript,
    ManifestItem,
    NewsItem,
    RawItem,
    RawItems,
)
from .paths import run_date

__all__ = [
    "NEWS_COUNT",
    "AssetManifest",
    "BriefScript",
    "ManifestItem",
    "NewsItem",
    "RawItem",
    "RawItems",
    "run_date",
]
