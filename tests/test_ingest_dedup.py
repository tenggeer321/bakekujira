"""URL 归一化与标题相似度去重。不访问网络。"""

from __future__ import annotations

import pytest

from ingest.dedup import (
    TITLE_SIMILARITY_THRESHOLD,
    dedupe_items,
    normalize_title,
    normalize_url,
    title_similarity,
)


def test_normalize_url_strips_tracking_fragment_case_and_slash():
    left = normalize_url("HTTPS://Example.COM/news/start/?utm_source=rss&id=1#top")
    right = normalize_url("https://example.com/news/start?ref=home&UTM_MEDIUM=a&id=1")
    assert left == "https://example.com/news/start?id=1"
    assert left == right


def test_normalize_url_sorts_remaining_query_and_drops_default_port():
    assert normalize_url("https://example.com:443/a?b=1&a=2") == normalize_url(
        "https://example.com/a/?a=2&b=1"
    )
    assert normalize_url("http://example.com:80/a/") == "http://example.com/a"
    assert normalize_url("https://example.com:8443/a") == "https://example.com:8443/a"


def test_normalize_url_keeps_non_http_without_raising():
    assert normalize_url("ftp://example.com/a#x") == "ftp://example.com/a"


def test_title_similarity_folds_case_width_punctuation_and_space():
    assert normalize_title("Ａ股　收涨！") == normalize_title("a股收涨")
    assert title_similarity("Ａ股　收涨！", "a股收涨") == 1.0
    assert title_similarity("Hello, World", "hello world") == 1.0
    assert title_similarity("!!!", "???") == 0.0


def test_title_similarity_is_pure_and_default_threshold_is_085():
    assert TITLE_SIMILARITY_THRESHOLD == 0.85
    assert title_similarity("航运指数回落", "航运指数回落") == title_similarity("航运指数回落", "航运指数回落")


def test_short_chinese_titles_differing_by_one_char_are_not_duplicates():
    """短中文标题只差一个字也算不同新闻：不能再被顺序相似度误判成重复。

    "边界起点应保留" vs "边界终点应保留" 的 SequenceMatcher 比例是 0.857，
    高于 0.85 阈值，单用顺序相似度会把后者当重复剔掉。
    """
    assert title_similarity("边界起点应保留", "边界终点应保留") <= TITLE_SIMILARITY_THRESHOLD
    # 只差标点的同一句话仍然判重
    assert title_similarity("边界终点应保留", "边界终点应保留！") > TITLE_SIMILARITY_THRESHOLD
    # 长标题里个别字的差异仍算重复，不因换度量而漏掉真重复
    assert (
        title_similarity("美联储宣布降息25个基点", "美联储宣布降息25个基点。") > TITLE_SIMILARITY_THRESHOLD
    )


def test_dedupe_keeps_titles_differing_by_one_char():
    items = [
        {"title": "边界起点应保留", "url": "https://example.com/a"},
        {"title": "边界终点应保留", "url": "https://example.com/b"},
        {"title": "边界终点应保留！", "url": "https://example.com/c"},
    ]
    kept = dedupe_items(items)
    assert [item["title"] for item in kept] == ["边界起点应保留", "边界终点应保留"]


def test_dedupe_keeps_first_url_and_similar_title():
    items = [
        {"title": "边界终点应保留", "url": "https://EXAMPLE.com/a/?utm_source=x", "n": 1},
        {"title": "链接重复但标题不同", "url": "https://example.com/a#frag", "n": 2},
        {"title": "边界终点应保留！", "url": "https://example.com/b", "n": 3},
        {"title": "完全不同的另一则新闻", "url": "https://example.com/c", "n": 4},
    ]
    kept = dedupe_items(items)
    assert [item["n"] for item in kept] == [1, 4]
    assert kept[0]["title"] == "边界终点应保留"


def test_similarity_threshold_is_strictly_greater():
    items = [
        {"title": "甲", "url": "https://example.com/1"},
        {"title": "乙", "url": "https://example.com/2"},
    ]

    def at_threshold(left: str, right: str) -> float:
        return 0.85

    def above_threshold(left: str, right: str) -> float:
        return 0.8500001

    assert len(dedupe_items(items, similarity=at_threshold, threshold=0.85)) == 2
    assert len(dedupe_items(items, similarity=above_threshold, threshold=0.85)) == 1


def test_custom_similarity_is_used():
    items = [
        {"title": "甲甲甲", "url": "https://example.com/1"},
        {"title": "甲甲乙", "url": "https://example.com/2"},
        {"title": "乙乙乙", "url": "https://example.com/3"},
    ]

    def same_prefix(left: str, right: str) -> float:
        return 1.0 if left[:1] == right[:1] else 0.0

    kept = dedupe_items(items, similarity=same_prefix, threshold=0.85)
    assert [item["url"] for item in kept] == ["https://example.com/1", "https://example.com/3"]


def test_threshold_out_of_range_is_rejected():
    with pytest.raises(ValueError):
        dedupe_items([], threshold=1.1)
