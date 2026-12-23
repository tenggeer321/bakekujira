"""采集模块产物 raw_items.json 的契约测试（供 #2 ingest 对接）。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from common.contracts import RawItems
from common.fixtures import sample_raw_items, sample_raw_items_payload


def test_valid_raw_items_passes():
    raw = sample_raw_items()
    assert len(raw.items) == 5
    assert raw.run_id == "20261223T081500Z-a1b2c3"
    assert raw.items[0].url.startswith("https://")


def test_raw_items_missing_field_is_rejected():
    payload = sample_raw_items_payload()
    payload["items"][0].pop("source_name")

    with pytest.raises(ValidationError) as excinfo:
        RawItems.model_validate(payload)

    assert "source_name" in str(excinfo.value)


def test_raw_items_rejects_non_http_url():
    payload = sample_raw_items_payload()
    payload["items"][1]["url"] = "ftp://example.com/raw"

    with pytest.raises(ValidationError) as excinfo:
        RawItems.model_validate(payload)

    assert "url" in str(excinfo.value)


def test_raw_items_rejects_empty_items():
    payload = sample_raw_items_payload()
    payload["items"] = []

    with pytest.raises(ValidationError):
        RawItems.model_validate(payload)


def test_raw_items_optional_fields_default_to_none():
    payload = sample_raw_items_payload()
    payload["items"][0].pop("published_at", None)
    payload["items"][0].pop("summary", None)

    raw = RawItems.model_validate(payload)
    assert raw.items[0].published_at is None
    assert raw.items[0].summary is None
