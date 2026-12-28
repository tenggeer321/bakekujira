"""BriefScript / AssetManifest 数据契约测试。"""

from __future__ import annotations

import copy
import json

import pytest
from pydantic import ValidationError

from common.contracts import (
    NEWS_COUNT,
    AssetManifest,
    BriefScript,
    ManifestItem,
    NewsItem,
)
from common.fixtures import (
    sample_brief,
    sample_brief_payload,
    sample_manifest,
    sample_manifest_payload,
)


def _payload() -> dict:
    return sample_brief_payload()


# --------------------------------------------------------------------------- #
# 合法数据
# --------------------------------------------------------------------------- #


def test_valid_briefscript_passes():
    brief = sample_brief()
    assert brief.news_count == NEWS_COUNT == 5
    assert len(brief.items) == 5
    assert brief.run_id == "20261223T081500Z-a1b2c3"
    assert brief.timezone == "Asia/Shanghai"


def test_valid_assetmanifest_passes():
    manifest = sample_manifest()
    assert len(manifest.items) == 5
    assert manifest.total_duration_sec > 0
    assert all(item.audio_duration_sec > 0 for item in manifest.items)


def test_brief_items_share_the_same_count_constant():
    """AssetManifest 的条目数校验用的是同一个常量。"""
    assert len(sample_brief().items) == len(sample_manifest().items) == NEWS_COUNT


def test_manifest_can_be_written_to_disk(tmp_path):
    manifest = sample_manifest()
    path = tmp_path / "manifest.json"
    manifest.dump_json(path)

    assert path.exists()
    loaded = AssetManifest.from_file(path)
    assert loaded == manifest
    assert loaded.run_id == manifest.run_id


def test_brief_round_trips_through_json():
    brief = sample_brief()
    restored = BriefScript.from_json(brief.dump_json())
    assert restored == brief


# --------------------------------------------------------------------------- #
# 缺字段
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("missing_field", ["narration", "source_url", "title", "source_name"])
def test_missing_required_item_field_is_rejected(missing_field):
    payload = _payload()
    payload["items"][0].pop(missing_field)

    with pytest.raises(ValidationError) as excinfo:
        BriefScript.model_validate(payload)

    message = str(excinfo.value)
    assert missing_field in message
    assert "items" in message


def test_missing_top_level_field_is_rejected():
    payload = _payload()
    payload.pop("run_id")

    with pytest.raises(ValidationError) as excinfo:
        BriefScript.model_validate(payload)

    assert "run_id" in str(excinfo.value)


def test_missing_manifest_item_field_is_rejected():
    payload = sample_manifest_payload()
    payload["items"][2].pop("subtitle_path")

    with pytest.raises(ValidationError) as excinfo:
        AssetManifest.model_validate(payload)

    assert "subtitle_path" in str(excinfo.value)


def test_empty_string_is_rejected():
    payload = _payload()
    payload["items"][0]["title"] = ""

    with pytest.raises(ValidationError) as excinfo:
        BriefScript.model_validate(payload)

    assert "title" in str(excinfo.value)


def test_empty_image_keywords_is_rejected():
    payload = _payload()
    payload["items"][0]["image_keywords"] = []

    with pytest.raises(ValidationError) as excinfo:
        BriefScript.model_validate(payload)

    assert "image_keywords" in str(excinfo.value)


# --------------------------------------------------------------------------- #
# 条数校验
# --------------------------------------------------------------------------- #


def test_more_than_five_items_is_rejected():
    payload = _payload()
    extra = copy.deepcopy(payload["items"][0])
    extra["title"] = "多余的第 6 条"
    extra["source_url"] = "https://example.com/news/6"
    payload["items"].append(extra)

    with pytest.raises(ValidationError) as excinfo:
        BriefScript.model_validate(payload)

    assert "items" in str(excinfo.value)


def test_fewer_than_five_items_is_rejected():
    payload = _payload()
    payload["items"] = payload["items"][:4]

    with pytest.raises(ValidationError) as excinfo:
        BriefScript.model_validate(payload)

    assert "items" in str(excinfo.value)


def test_manifest_with_wrong_item_count_is_rejected():
    payload = sample_manifest_payload()
    payload["items"] = payload["items"][:3]

    with pytest.raises(ValidationError) as excinfo:
        AssetManifest.model_validate(payload)

    assert "items" in str(excinfo.value)


def test_news_count_must_match_item_count():
    payload = _payload()
    payload["news_count"] = 4

    with pytest.raises(ValidationError):
        BriefScript.model_validate(payload)


# --------------------------------------------------------------------------- #
# URL 校验
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "bad_url",
    [
        "ftp://example.com/news",
        "file:///etc/passwd",
        "example.com/news",
        "javascript:alert(1)",
        "//example.com/news",
    ],
)
def test_non_http_source_url_is_rejected(bad_url):
    payload = _payload()
    payload["items"][0]["source_url"] = bad_url

    with pytest.raises(ValidationError) as excinfo:
        BriefScript.model_validate(payload)

    assert "source_url" in str(excinfo.value)


@pytest.mark.parametrize("good_url", ["http://example.com/news", "https://example.com/news?a=1"])
def test_http_source_url_is_accepted(good_url):
    payload = _payload()
    payload["items"][0]["source_url"] = good_url
    brief = BriefScript.model_validate(payload)
    assert brief.items[0].source_url == good_url


def test_manifest_audio_duration_must_be_positive():
    payload = sample_manifest_payload()
    payload["items"][0]["audio_duration_sec"] = 0

    with pytest.raises(ValidationError) as excinfo:
        AssetManifest.model_validate(payload)

    assert "audio_duration_sec" in str(excinfo.value)


# --------------------------------------------------------------------------- #
# 其他字段
# --------------------------------------------------------------------------- #


def test_optional_fields_default_to_none_or_empty():
    item = NewsItem(
        title="t",
        narration="n",
        image_keywords=["k"],
        source_name="s",
        source_url="https://example.com",
    )
    assert item.published_at is None
    assert item.summary is None
    assert item.image_urls == []


def test_published_at_accepts_iso_string():
    payload = _payload()
    payload["items"][0]["published_at"] = "2026-12-23T08:15:00+08:00"
    brief = BriefScript.model_validate(payload)
    assert brief.items[0].published_at is not None
    assert brief.items[0].published_at.year == 2026


def test_invalid_timezone_is_rejected():
    payload = _payload()
    payload["timezone"] = "Not/AZone"

    with pytest.raises(ValidationError) as excinfo:
        BriefScript.model_validate(payload)

    assert "timezone" in str(excinfo.value)


def test_manifest_item_requires_card_path():
    payload = sample_manifest_payload()
    payload["items"][0]["card_path"] = ""

    with pytest.raises(ValidationError) as excinfo:
        AssetManifest.model_validate(payload)

    assert "card_path" in str(excinfo.value)


def test_manifest_item_image_paths_may_be_empty_list():
    payload = sample_manifest_payload()
    payload["items"][0]["image_paths"] = []
    manifest = AssetManifest.model_validate(payload)
    assert manifest.items[0].image_paths == []


def test_manifest_item_type_is_reusable():
    item = ManifestItem(
        audio_path="a.mp3",
        audio_duration_sec=1.5,
        subtitle_path="a.srt",
        image_paths=["a.jpg"],
        card_path="card.jpg",
    )
    assert item.audio_duration_sec == 1.5
