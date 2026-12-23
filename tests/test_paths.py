"""run_id 生成与运行目录隔离测试。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from common.paths import (
    generate_run_id,
    read_json,
    run_date,
    run_dir,
    write_error,
    write_json,
)

RUN_ID_RE = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{6}$")


def test_generate_run_id_format():
    run_id = generate_run_id()
    assert RUN_ID_RE.match(run_id), run_id


def test_generate_run_id_uses_given_moment():
    moment = datetime(2026, 12, 23, 8, 15, 0, tzinfo=timezone.utc)
    run_id = generate_run_id(moment)
    assert run_id.startswith("20261223T081500Z-")


def test_generate_run_id_is_unique():
    ids = {generate_run_id() for _ in range(50)}
    assert len(ids) == 50


def test_run_date_matches_run_id_prefix():
    moment = datetime(2026, 12, 23, 8, 15, 0, tzinfo=timezone.utc)
    assert run_date(moment) == "2026-12-23"
    assert generate_run_id(moment).startswith("20261223T081500Z")


def test_run_dir_layout(tmp_path):
    path = run_dir("20261223T081500Z-a1b2c3", "2026-12-23", tmp_path)
    assert path == tmp_path / "2026-12-23" / "20261223T081500Z-a1b2c3"


def test_run_dir_can_be_created(tmp_path):
    path = run_dir("20261223T081500Z-a1b2c3", "2026-12-23", tmp_path, create=True)
    assert path.is_dir()


def test_run_dir_defaults_to_runs_dir():
    path = run_dir("20261223T081500Z-a1b2c3", "2026-12-23")
    assert path.parent.name == "2026-12-23"
    assert path.parent.parent.name == "runs"


def test_error_json_contains_required_fields(tmp_path):
    path = write_error(tmp_path, "20261223T081500Z-a1b2c3", "ingest", "抓取失败")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["run_id"] == "20261223T081500Z-a1b2c3"
    assert payload["stage"] == "ingest"
    assert payload["message"] == "抓取失败"
    assert path.name == "error.json"


def test_error_json_accepts_detail(tmp_path):
    path = write_error(tmp_path, "rid", "tts", "boom", detail="stack")
    payload = read_json(path)
    assert payload["detail"] == "stack"


def test_write_json_keeps_chinese(tmp_path):
    path = write_json(tmp_path / "a.json", {"标题": "测试"})
    assert "标题" in path.read_text(encoding="utf-8")
    assert read_json(path)["标题"] == "测试"
