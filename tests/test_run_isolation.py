"""run_id 隔离的端到端用例：产物落在 runs/<date>/<run_id>/ 且都带 run_id。"""

from __future__ import annotations

import json

from common.contracts import AssetManifest, BriefScript
from common.fixtures import sample_brief, sample_manifest
from common.paths import generate_run_id, run_date, run_dir, write_error, write_json


def test_two_runs_do_not_share_directories(tmp_path):
    first = run_dir(generate_run_id(), run_date(), tmp_path, create=True)
    second = run_dir(generate_run_id(), run_date(), tmp_path, create=True)
    assert first != second
    assert first.is_dir()
    assert second.is_dir()


def test_products_carry_the_same_run_id(tmp_path):
    run_id = generate_run_id()
    directory = run_dir(run_id, run_date(), tmp_path, create=True)

    brief = sample_brief(run_id=run_id)
    manifest = sample_manifest(run_id=run_id)
    write_json(directory / "brief.json", brief.to_dict())
    write_json(directory / "manifest.json", manifest.to_dict())

    loaded_brief = BriefScript.from_file(directory / "brief.json")
    loaded_manifest = AssetManifest.from_file(directory / "manifest.json")
    assert loaded_brief.run_id == run_id
    assert loaded_manifest.run_id == run_id


def test_error_json_goes_into_the_run_directory(tmp_path):
    run_id = generate_run_id()
    directory = run_dir(run_id, run_date(), tmp_path, create=True)

    path = write_error(directory, run_id, "render", "ffmpeg 退出码 1")
    assert path == directory / "error.json"

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["run_id"] == run_id
    assert payload["stage"] == "render"
    assert payload["message"] == "ffmpeg 退出码 1"
