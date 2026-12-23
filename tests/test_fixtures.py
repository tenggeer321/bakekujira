"""假数据与 JSON Schema 契约测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from common.contracts import (
    SCHEMA_PATH,
    AssetManifest,
    BriefScript,
    build_schema,
)
from common.fixtures import (
    sample_brief,
    sample_brief_payload,
    sample_manifest,
    sample_manifest_payload,
    write_sample_run,
)
from common.paths import REPO_ROOT


def test_sample_brief_is_valid():
    brief = sample_brief()
    assert len(brief.items) == 5


def test_sample_manifest_is_valid():
    manifest = sample_manifest()
    assert len(manifest.items) == 5
    assert manifest.total_duration_sec > 0


def test_sample_payloads_match_models():
    assert BriefScript.model_validate(sample_brief_payload()) == sample_brief()
    assert AssetManifest.model_validate(sample_manifest_payload()) == sample_manifest()


def test_sample_brief_items_are_independent_copies():
    payload = sample_brief_payload()
    payload["items"][0]["title"] = "改过的标题"
    assert sample_brief_payload()["items"][0]["title"] != "改过的标题"


def test_write_sample_run_creates_manifest(tmp_path):
    path = write_sample_run(tmp_path)
    assert path == tmp_path / "test" / "manifest.json"
    assert path.exists()

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["run_id"] == "20261223T081500Z-a1b2c3"
    assert len(payload["items"]) == 5
    # 生成的产物本身必须能通过契约校验
    manifest = AssetManifest.model_validate(payload)
    assert len(manifest.items) == 5


def test_schema_file_exists_and_parses():
    assert SCHEMA_PATH.exists()
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert "BriefScript" in schema["$defs"]
    assert "AssetManifest" in schema["$defs"]


def test_schema_file_is_up_to_date():
    """仓库里的 schema 文件必须与当前模型一致。"""
    stored = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert stored == build_schema()


def test_schema_declares_required_fields():
    schema = build_schema()
    brief_required = schema["$defs"]["BriefScript"]["required"]
    assert "run_id" in brief_required
    assert "items" in brief_required
    # news_count 有默认值 5，因此不出现在 required 里，但默认值必须是 5
    assert schema["$defs"]["BriefScript"]["properties"]["news_count"]["default"] == 5

    item_required = schema["$defs"]["BriefScript"]["$defs"]["NewsItem"]["required"]
    for field in ("title", "narration", "image_keywords", "source_name", "source_url"):
        assert field in item_required


def test_schema_items_length_is_five():
    schema = build_schema()
    items = schema["$defs"]["BriefScript"]["properties"]["items"]
    assert items["minItems"] == 5
    assert items["maxItems"] == 5


def test_schema_rejects_short_manifest():
    payload = sample_manifest_payload()
    payload["items"] = payload["items"][:2]
    with pytest.raises(ValidationError):
        AssetManifest.model_validate(payload)


def test_env_example_is_tracked():
    assert (Path(REPO_ROOT) / ".env.example").exists()
