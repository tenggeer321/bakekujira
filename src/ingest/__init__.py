"""RSS 抓取与去重，产出 ``runs/<date>/<run_id>/raw_items.json``。

User-Agent 使用 ``rss_fetcher.DEFAULT_USER_AGENT``，可用 ``run_ingest(user_agent=...)`` 覆盖。
标题相似度阈值是 ``dedup.TITLE_SIMILARITY_THRESHOLD``（0.85，严格大于才算重复）。
热门评论的来源未定，本包不采集评论。
"""

from .dedup import TITLE_SIMILARITY_THRESHOLD, normalize_url, title_similarity
from .rss_fetcher import DEFAULT_USER_AGENT, IngestError, run_ingest

__all__ = [
    "DEFAULT_USER_AGENT",
    "IngestError",
    "TITLE_SIMILARITY_THRESHOLD",
    "normalize_url",
    "run_ingest",
    "title_similarity",
]
