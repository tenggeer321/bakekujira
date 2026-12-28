"""URL 归一化与标题相似度去重。

相似度是纯函数，调用方可以注入别的实现或阈值。去重保留最先出现的一条。
"""

from __future__ import annotations

import difflib
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

#: 归一化标题的 SequenceMatcher 相似度大于该值则视为重复。等于阈值不合并。
TITLE_SIMILARITY_THRESHOLD = 0.85

SimilarityFn = Callable[[str, str], float]

# utm_* 用前缀匹配；其余是常见跟踪参数的全名（大小写不敏感）。
_TRACKING_EXACT = frozenset(
    {
        "spm",
        "spm_id_from",
        "ref",
        "referrer",
        "fbclid",
        "gclid",
        "gclsrc",
        "dclid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "yclid",
        "msclkid",
        "_ga",
        "_gl",
        "scm",
    }
)


def _is_tracking_param(key: str) -> bool:
    lowered = key.lower()
    return lowered.startswith("utm_") or lowered in _TRACKING_EXACT


def normalize_url(url: str) -> str:
    """归一化 URL，供去重比较。

    去掉 utm_* / spm / ref 等跟踪参数和 fragment，scheme 与 host 小写，
    去掉默认端口和尾部斜杠。剩下的查询参数按 key、value 排序，避免仅顺序不同被当成两条。
    """
    raw = url.strip()
    parsed = urlsplit(raw)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        # 非 HTTP 链接无法按站点规则归一化，只去掉 fragment，避免去重阶段抛错。
        return raw.split("#", 1)[0]

    try:
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return raw.split("#", 1)[0]
    if not host:
        return raw.split("#", 1)[0]

    host = host.lower()
    if ":" in host:
        host = f"[{host}]"
    netloc = host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    if parsed.username:
        user = parsed.username
        if parsed.password:
            user = f"{user}:{parsed.password}"
        netloc = f"{user}@{netloc}"

    path = parsed.path or ""
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    if path == "/":
        path = ""

    filtered: list[tuple[str, str]] = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        if _is_tracking_param(key):
            continue
        filtered.append((key, value))
    filtered.sort()
    query = urlencode(filtered, doseq=True)
    return urlunsplit((scheme, netloc, path, query, ""))


def normalize_title(title: str) -> str:
    """去标点与空白，并做大小写、全角半角统一。"""
    text = unicodedata.normalize("NFKC", title).casefold()
    kept: list[str] = []
    for char in text:
        category = unicodedata.category(char)
        if category.startswith(("P", "Z")) or char.isspace():
            continue
        kept.append(char)
    return "".join(kept)


def _bigrams(text: str) -> set[str]:
    """相邻两字的集合；长度不足 2 时用整串自身作为一个单元。"""
    if len(text) < 2:
        return {text}
    return {text[index : index + 2] for index in range(len(text) - 1)}


def _bigram_dice(left: str, right: str) -> float:
    """相邻二字（bigram）的 Sørensen–Dice 系数。

    中文短标题改一两个字（"收涨"改"收跌"、"起点"改"终点"）在顺序相似度里
    几乎看不出来，但 bigram 集合已经变了，这个度量能把它们区分开；
    长标题里个别字词的小差异仍能保持在高位，不会把真重复拆开。
    """
    a = _bigrams(left)
    b = _bigrams(right)
    total = len(a) + len(b)
    if not total:
        return 0.0
    return 2 * len(a & b) / total


def title_similarity(left: str, right: str) -> float:
    """归一化后的标题相似度，范围 [0, 1]。

    纯函数：不读配置、不访问网络。归一化后为空的标题不参与比较，返回 0。

    取两个度量的较小值：
    - 顺序相似度（difflib）：识别"只差标点/空格/全角半角"的同一句话。
    - bigram Dice：识别"同前缀不同实体"（"边界起点应保留" vs "边界终点应保留"）。

    只用顺序相似度时，短中文标题改一个字就能到 0.85 以上被误判成同一条新闻。
    """
    a = normalize_title(left)
    b = normalize_title(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return min(difflib.SequenceMatcher(None, a, b).ratio(), _bigram_dice(a, b))


def dedupe_items(
    items: Sequence[Mapping[str, Any]],
    *,
    similarity: SimilarityFn = title_similarity,
    threshold: float = TITLE_SIMILARITY_THRESHOLD,
) -> list[dict[str, Any]]:
    """按 URL、再按标题相似度去重，保留最先出现的一条。

    ``similarity(a, b) > threshold`` 才判为重复。等于阈值的两条都保留。
    """
    if not 0.0 <= threshold <= 1.0:
        raise ValueError(f"标题相似度阈值必须在 0 到 1 之间，当前为 {threshold}")

    kept: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    kept_titles: list[str] = []
    for item in items:
        url_key = normalize_url(str(item["url"]))
        if url_key in seen_urls:
            # 归一化后 URL 相同：保留先出现的那条，后面的直接丢掉。
            continue
        title = str(item["title"])
        if any(similarity(title, previous) > threshold for previous in kept_titles):
            # 与已保留标题相似度超过阈值：同样只留第一条。
            continue
        seen_urls.add(url_key)
        kept_titles.append(title)
        kept.append(dict(item))
    return kept


__all__ = [
    "TITLE_SIMILARITY_THRESHOLD",
    "dedupe_items",
    "normalize_title",
    "normalize_url",
    "title_similarity",
]
