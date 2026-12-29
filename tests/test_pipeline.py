"""Issue #5：流水线编排用例。

覆盖：阶段顺序、未实现跳过且留痕、开关关闭跳过、上游缺失跳过、
dry-run 不产生文件、阶段间走文件而非内存。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from common.paths import write_json
from pipeline.runner import (
    PIPELINE_LOG_NAME,
    SKIP_DISABLED,
    SKIP_NOT_IMPLEMENTED,
    SKIP_UPSTREAM_MISSING,
    STAGE_ORDER,
    STATUS_FAILED,
    STATUS_OK,
    STATUS_PLANNED,
    STATUS_SKIPPED,
    PipelineResult,
    default_handlers,
    plan_pipeline,
    resolve_run_date,
    run_pipeline,
)


# --------------------------------------------------------------------------- helpers


def _write_config(tmp_path: Path, *, enabled: dict[str, bool] | None = None) -> Path:
    """写一份最小可用的 config.yaml。"""
    config = {
        "rss": {"feeds": ["https://example.com/rss.xml"]},
        "timezone": "Asia/Shanghai",
        "target_resolution": "1080x1920",
        "news_count": 5,
        "enabled": {
            "ingest": True,
            "digest": True,
            "media": True,
            "tts": True,
            "render": True,
            "pipeline": True,
        },
    }
    if enabled:
        config["enabled"].update(enabled)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    return path


def _raw_items_payload(run_id: str, date: str) -> dict:
    return {
        "run_id": run_id,
        "date": date,
        "timezone": "Asia/Shanghai",
        "items": [
            {
                "title": f"标题 {index}",
                "url": f"https://example.com/news/{index}",
                "source_name": "示例财经",
                "summary": "摘要内容",
            }
            for index in range(5)
        ],
    }


def _brief_payload(run_id: str, date: str) -> dict:
    return {
        "run_id": run_id,
        "date": date,
        "timezone": "Asia/Shanghai",
        "news_count": 5,
        "items": [
            {
                "title": f"标题 {index}",
                "url": f"https://example.com/news/{index}",
                "source_name": "示例财经",
                "narration": f"第{index}条口播内容。今天市场继续波动。",
                "order": index,
            }
            for index in range(5)
        ],
    }


class _Recorder:
    """记录每个阶段被调用的顺序，并按阶段写文件。"""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def ingest(self, run_dir: Path) -> Path:
        self.calls.append("ingest")
        output = run_dir / "raw_items.json"
        write_json(output, _raw_items_payload(output.parent.name, "2026-12-28"))
        return output

    def digest(self, run_dir: Path) -> Path:
        self.calls.append("digest")
        # 上游产物只能从磁盘读：证明阶段之间是文件通信，不是内存传递。
        raw = json.loads((run_dir / "raw_items.json").read_text(encoding="utf-8"))
        output = run_dir / "brief.json"
        write_json(output, _brief_payload(raw["run_id"], raw["date"]))
        return output

    def media(self, run_dir: Path) -> Path:
        self.calls.append("media")
        output = run_dir / "manifest.json"
        write_json(output, {"run_id": run_dir.name, "date": "2026-12-28", "items": []})
        return output

    def tts(self, run_dir: Path) -> Path:
        self.calls.append("tts")
        brief = json.loads((run_dir / "brief.json").read_text(encoding="utf-8"))
        output = run_dir / "audio.wav"
        output.write_bytes(b"RIFFfake")
        assert brief["run_id"]
        return output

    def render(self, run_dir: Path) -> Path:
        self.calls.append("render")
        output = run_dir / "video.mp4"
        output.write_bytes(b"fake")
        return output


def _handlers(recorder: _Recorder, *stages: str) -> dict:
    return {stage: getattr(recorder, stage) for stage in stages}


def _stage(result: PipelineResult, name: str):
    """取阶段结果；缺阶段直接失败（测试里不该出现）。"""
    outcome = result.stage(name)
    assert outcome is not None, f"阶段 {name} 不在结果里"
    return outcome


def _log_payload(result: PipelineResult) -> dict:
    """读运行目录里的流水线留痕文件。"""
    assert result.log_path is not None, "没有留痕文件"
    assert result.log_path.exists()
    return json.loads(result.log_path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- 阶段顺序


def test_stage_order_is_fixed():
    assert STAGE_ORDER == ("ingest", "digest", "media", "tts", "render")


def test_stages_run_in_fixed_order(tmp_path):
    config_path = _write_config(tmp_path)
    recorder = _Recorder()
    result = run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        handlers=_handlers(recorder, "ingest", "digest", "media", "tts", "render"),
    )
    assert recorder.calls == ["ingest", "digest", "media", "tts", "render"]
    assert [item.stage for item in result.stages] == list(STAGE_ORDER)
    assert all(item.status == STATUS_OK for item in result.stages)


def test_result_reports_each_stage(tmp_path):
    config_path = _write_config(tmp_path)
    recorder = _Recorder()
    result = run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        handlers=_handlers(recorder, "ingest", "digest"),
    )
    assert _stage(result, "ingest").status == STATUS_OK
    assert _stage(result, "digest").status == STATUS_OK
    assert _stage(result, "media").status == STATUS_SKIPPED
    assert _stage(result, "media").reason == SKIP_NOT_IMPLEMENTED


# --------------------------------------------------------------------------- 未实现跳过 + 留痕


def test_unimplemented_stage_is_skipped_and_traced(tmp_path):
    config_path = _write_config(tmp_path)
    recorder = _Recorder()
    # 只装配 ingest/digest，media 与 tts 尚未实现。
    result = run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        handlers=_handlers(recorder, "ingest", "digest"),
    )

    media = _stage(result, "media")
    assert media.status == STATUS_SKIPPED
    assert media.reason == SKIP_NOT_IMPLEMENTED
    assert "未实现" in media.reason

    # 留痕必须落在运行目录的日志文件里，而不是只 print 到 stdout。
    assert result.log_path is not None
    assert result.log_path == result.run_dir / PIPELINE_LOG_NAME
    assert _log_payload(result) is not None

    payload = _log_payload(result)
    assert payload["run_id"] == result.run_id
    assert payload["date"] == "2026-12-28"
    stages = {item["stage"]: item for item in payload["stages"]}
    assert stages["media"]["status"] == STATUS_SKIPPED
    assert stages["media"]["reason"] == SKIP_NOT_IMPLEMENTED
    assert stages["media"]["message"]


def test_default_handlers_leave_media_and_render_unimplemented():
    from common.config import load_config

    handlers = default_handlers(
        config=load_config(None),
        run_on="2026-12-28",
        run_id="20261228T000000Z-abcdef",
        base_dir=None,
    )
    assert "ingest" in handlers
    assert "digest" in handlers
    assert "media" not in handlers
    assert "render" not in handlers


def test_unimplemented_stage_still_keeps_pipeline_successful(tmp_path):
    config_path = _write_config(tmp_path)
    recorder = _Recorder()
    result = run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        handlers=_handlers(recorder, "ingest", "digest"),
    )
    assert result.success is True
    assert result.failed == []
    assert {item.stage for item in result.skipped} == {"media", "tts", "render"}


# --------------------------------------------------------------------------- 开关关闭


def test_disabled_stage_is_skipped_with_its_own_reason(tmp_path):
    config_path = _write_config(tmp_path, enabled={"tts": False})
    recorder = _Recorder()
    result = run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        handlers=_handlers(recorder, "ingest", "digest", "media", "tts", "render"),
    )

    tts = _stage(result, "tts")
    assert tts.status == STATUS_SKIPPED
    assert tts.reason == SKIP_DISABLED
    assert tts.reason != SKIP_NOT_IMPLEMENTED
    assert tts.reason != SKIP_UPSTREAM_MISSING
    # 被关掉的阶段不该被调用。
    assert "tts" not in recorder.calls

    payload = _log_payload(result)
    stages = {item["stage"]: item for item in payload["stages"]}
    assert stages["tts"]["reason"] == SKIP_DISABLED


def test_disabled_ingest_cascades_to_upstream_missing(tmp_path):
    config_path = _write_config(tmp_path, enabled={"ingest": False})
    recorder = _Recorder()
    result = run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        handlers=_handlers(recorder, "ingest", "digest", "media", "tts", "render"),
    )

    assert _stage(result, "ingest").reason == SKIP_DISABLED
    # digest 的上游 raw_items.json 不在运行目录里 → 上游缺失，跳过。
    assert _stage(result, "digest").reason == SKIP_UPSTREAM_MISSING
    assert "raw_items.json" in _stage(result, "digest").message


def test_pipeline_switch_off_skips_every_stage(tmp_path):
    config_path = _write_config(tmp_path, enabled={"pipeline": False})
    recorder = _Recorder()
    result = run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        handlers=_handlers(recorder, "ingest", "digest", "media", "tts", "render"),
    )
    assert recorder.calls == []
    assert all(item.reason == SKIP_DISABLED for item in result.stages)


# --------------------------------------------------------------------------- 上游缺失


def test_missing_upstream_artifact_skips_stage(tmp_path):
    """上游产物不在运行目录里 → 上游缺失，跳过（而不是"未实现"）。"""
    config_path = _write_config(tmp_path, enabled={"digest": False})
    recorder = _Recorder()

    result = run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        handlers=_handlers(recorder, "ingest", "digest", "tts"),
    )

    # digest 被关掉 → brief.json 不存在 → tts 已实现但上游缺失。
    tts = _stage(result, "tts")
    assert tts.status == STATUS_SKIPPED
    assert tts.reason == SKIP_UPSTREAM_MISSING
    assert tts.reason != SKIP_NOT_IMPLEMENTED
    assert "brief.json" in tts.message
    # 被跳过的阶段不该真的跑。
    assert "tts" not in recorder.calls

    payload = _log_payload(result)
    stages = {item["stage"]: item for item in payload["stages"]}
    assert stages["tts"]["reason"] == SKIP_UPSTREAM_MISSING


def test_three_skip_reasons_are_distinct():
    assert SKIP_NOT_IMPLEMENTED != SKIP_DISABLED
    assert SKIP_DISABLED != SKIP_UPSTREAM_MISSING
    assert SKIP_NOT_IMPLEMENTED != SKIP_UPSTREAM_MISSING


def test_failed_stage_writes_error_and_marks_failure(tmp_path):
    config_path = _write_config(tmp_path)
    recorder = _Recorder()

    def broken_ingest(run_dir: Path) -> Path:
        raise RuntimeError("boom")

    result = run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        handlers={"ingest": broken_ingest},
    )

    assert result.success is False
    assert _stage(result, "ingest").status == STATUS_FAILED
    error_path = result.run_dir / "error.json"
    assert error_path.exists()
    payload = json.loads(error_path.read_text(encoding="utf-8"))
    assert payload["stage"] == "ingest"
    assert "boom" in payload["message"]


# --------------------------------------------------------------------------- dry-run


def test_dry_run_creates_no_files(tmp_path):
    config_path = _write_config(tmp_path)
    runs_dir = tmp_path / "runs"
    recorder = _Recorder()

    result = run_pipeline(
        config_path=config_path,
        output_dir=runs_dir,
        run_on="2026-12-28",
        dry_run=True,
        handlers=_handlers(recorder, "ingest", "digest", "media", "tts", "render"),
    )

    assert result.dry_run is True
    # 一个文件都不该落盘。
    assert not runs_dir.exists()
    assert list(tmp_path.rglob("*.json")) == []
    # 处理器不该被调用（dry-run 不联网、不干活）。
    assert recorder.calls == []
    assert all(item.status == STATUS_PLANNED for item in result.stages)
    assert result.log_path is None


def test_dry_run_reports_dependencies(tmp_path):
    config_path = _write_config(tmp_path)
    recorder = _Recorder()
    result = run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        dry_run=True,
        handlers=_handlers(recorder, "ingest", "digest"),
    )
    # ingest 没有上游依赖 → 会执行。
    ingest = _stage(result, "ingest")
    assert ingest.reason == ""
    # digest 依赖 raw_items.json → 依赖检查结论写进 message。
    digest = _stage(result, "digest")
    assert digest.reason == ""
    assert "raw_items.json" in digest.message
    # media 没装配处理器 → 未实现。
    media = _stage(result, "media")
    assert media.reason == SKIP_NOT_IMPLEMENTED


def test_plan_pipeline_lists_all_stages(tmp_path):
    config_path = _write_config(tmp_path)
    from common.config import load_config

    plan = plan_pipeline(config=load_config(config_path), handlers={})
    assert [item.stage for item in plan] == list(STAGE_ORDER)
    assert all(item.status == STATUS_PLANNED for item in plan)


# --------------------------------------------------------------------------- 文件通信


def test_stages_communicate_through_run_directory_files(tmp_path):
    config_path = _write_config(tmp_path)
    runs_dir = tmp_path / "runs"
    recorder = _Recorder()

    result = run_pipeline(
        config_path=config_path,
        output_dir=runs_dir,
        run_on="2026-12-28",
        handlers=_handlers(recorder, "ingest", "digest", "media", "tts", "render"),
    )

    run_dir = result.run_dir
    # 目录布局：runs/<date>/<run_id>/
    assert run_dir.parent.name == "2026-12-28"
    assert run_dir.parent.parent == runs_dir
    assert run_dir.name == result.run_id

    # 阶段产物都落在运行目录里。
    assert (run_dir / "raw_items.json").exists()
    assert (run_dir / "brief.json").exists()
    assert (run_dir / "manifest.json").exists()
    assert (run_dir / "audio.wav").exists()
    assert (run_dir / "video.mp4").exists()

    # digest 产物的 run_id 来自磁盘上的 raw_items.json，不是内存传参。
    raw = json.loads((run_dir / "raw_items.json").read_text(encoding="utf-8"))
    brief = json.loads((run_dir / "brief.json").read_text(encoding="utf-8"))
    assert brief["run_id"] == raw["run_id"] == result.run_id


def test_handler_receives_run_directory_only(tmp_path):
    """处理器签名只吃运行目录一个参数 → 不可能在内存里传上游对象。"""
    import inspect

    sig = inspect.signature(run_pipeline)
    assert "handlers" in sig.parameters

    seen: list[Path] = []

    def only_dir(run_dir: Path) -> Path:
        seen.append(run_dir)
        output = run_dir / "raw_items.json"
        write_json(output, _raw_items_payload(run_dir.name, "2026-12-28"))
        return output

    config_path = _write_config(tmp_path)
    run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        handlers={"ingest": only_dir},
    )
    assert len(seen) == 1
    assert seen[0].is_dir()


# --------------------------------------------------------------------------- 其它


def test_resolve_run_date_accepts_iso_string():
    from common.config import load_config

    config = load_config(None)
    assert resolve_run_date("2026-12-28", config) == "2026-12-28"
    with pytest.raises(ValueError):
        resolve_run_date("2026/12/28", config)
    with pytest.raises(ValueError):
        resolve_run_date("2026-13-01", config)


def test_run_id_is_unique_per_run(tmp_path):
    config_path = _write_config(tmp_path)
    recorder = _Recorder()
    first = run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        handlers=_handlers(recorder, "ingest"),
    )
    second = run_pipeline(
        config_path=config_path,
        output_dir=tmp_path / "runs",
        run_on="2026-12-28",
        handlers=_handlers(recorder, "ingest"),
    )
    assert first.run_id != second.run_id
    assert first.run_dir != second.run_dir


def test_cli_dry_run_prints_plan_without_files(tmp_path, capsys):
    from pipeline.__main__ import main

    config_path = _write_config(tmp_path)
    runs_dir = tmp_path / "runs"
    code = main(["--config", str(config_path), "--output-dir", str(runs_dir), "--date", "2026-12-28", "--dry-run"])
    assert code == 0
    out = capsys.readouterr().out
    assert "阶段计划" in out
    assert "ingest" in out and "render" in out
    assert not runs_dir.exists()


def test_cli_rejects_bad_date(tmp_path, capsys):
    from pipeline.__main__ import main

    config_path = _write_config(tmp_path)
    code = main(["--config", str(config_path), "--output-dir", str(tmp_path / "runs"), "--date", "20261228"])
    assert code == 1
    assert "流水线失败" in capsys.readouterr().err
