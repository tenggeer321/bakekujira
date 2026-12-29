"""Issue #5：流水线编排（ingest → digest → media → tts → render）。

设计要点：

- **阶段顺序固定**：:data:`STAGE_ORDER` 写死，不随配置变化；
- **阶段处理器依赖注入**：runner 只认 ``handler(run_dir) -> Path | None`` 一种签名，
  具体实现（真实抓取、离线成稿、本地配音……）由调用方装配，runner 不写死全局单例；
- **阶段之间只通过运行目录文件通信**：``runs/<date>/<run_id>/``，
  handler 自己从磁盘读上游产物、自己把产物写回磁盘，runner 不在内存里传对象；
- **三种跳过原因分开留痕**：``未实现，跳过`` / ``配置关闭，跳过`` / ``上游缺失，跳过``，
  统一写进运行目录的 ``pipeline_log.json``（不只 print 到 stdout）；
- 不新增第三方依赖；不改 ``common/contracts.py`` 的任何字段。
"""

from __future__ import annotations

import logging
import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date as date_cls
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

try:  # 正常安装 / pytest 场景（pythonpath 含 src）
    from common.config import AppConfig, load_config
    from common.contracts import NEWS_COUNT
    from common.paths import generate_run_id, run_date, run_dir, write_error, write_json
except ImportError:  # pragma: no cover - 以 `python -m src.pipeline` 方式运行时的兜底
    from src.common.config import AppConfig, load_config
    from src.common.contracts import NEWS_COUNT
    from src.common.paths import generate_run_id, run_date, run_dir, write_error, write_json

logger = logging.getLogger("pipeline.runner")

#: 固定阶段顺序。
STAGE_ORDER: tuple[str, ...] = ("ingest", "digest", "media", "tts", "render")

#: 运行目录里的流水线日志文件名（跳过原因等留痕写在这里）。
PIPELINE_LOG_NAME = "pipeline_log.json"

# —— 三种跳过原因（必须分开，不能合并成一句）——
#: 该阶段没有装配处理器（功能还没实现）。
SKIP_NOT_IMPLEMENTED = "未实现，跳过"
#: ``config.enabled.<stage>``（或 ``enabled.pipeline``）为 false。
SKIP_DISABLED = "配置关闭，跳过"
#: 上游产物文件不在运行目录里，下游没法做。
SKIP_UPSTREAM_MISSING = "上游缺失，跳过"

#: 阶段状态。
STATUS_OK = "ok"
STATUS_SKIPPED = "skipped"
STATUS_FAILED = "failed"
STATUS_PLANNED = "planned"

#: 阶段 → 上游产物文件名（相对运行目录）。空元组表示该阶段没有上游。
STAGE_UPSTREAM: Mapping[str, tuple[str, ...]] = {
    "ingest": (),
    "digest": ("raw_items.json",),
    "media": ("brief.json",),
    "tts": ("brief.json",),
    "render": ("manifest.json",),
}

#: 阶段处理器：接收运行目录，返回自己写出的主产物路径；返回 None 表示"没有实现"。
StageHandler = Callable[[Path], "Path | None"]

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass
class StageOutcome:
    """单个阶段的执行结果。"""

    stage: str
    status: str
    reason: str = ""
    message: str = ""
    artifact: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "status": self.status,
            "reason": self.reason,
            "message": self.message,
            "artifact": self.artifact,
        }


@dataclass
class PipelineResult:
    """一次流水线运行的汇总结果。"""

    run_id: str
    date: str
    run_dir: Path
    dry_run: bool = False
    success: bool = False
    stages: list[StageOutcome] = field(default_factory=list)
    log_path: Path | None = None

    @property
    def skipped(self) -> list[StageOutcome]:
        return [s for s in self.stages if s.status == STATUS_SKIPPED]

    @property
    def failed(self) -> list[StageOutcome]:
        return [s for s in self.stages if s.status == STATUS_FAILED]

    def stage(self, name: str) -> StageOutcome | None:
        for item in self.stages:
            if item.stage == name:
                return item
        return None


def resolve_run_date(run_on: date_cls | str | None, config: AppConfig) -> str:
    """把 ``--date`` 收成 YYYY-MM-DD；没给就用配置时区的今天。"""
    if run_on is None:
        return run_date(tzname=config.timezone)
    if isinstance(run_on, datetime):
        raise ValueError("--date 必须是 YYYY-MM-DD")
    if isinstance(run_on, date_cls):
        return run_on.isoformat()
    text = str(run_on).strip()
    if not _DATE_RE.fullmatch(text):
        raise ValueError(f"--date 必须是 YYYY-MM-DD，当前为 {run_on!r}")
    try:
        date_cls.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"--date 不是合法日期：{run_on!r}") from exc
    return text


def _relative(path: Path | None, base: Path) -> str | None:
    if path is None:
        return None
    try:
        return str(Path(path).resolve().relative_to(Path(base).resolve()))
    except (ValueError, OSError):
        return str(path)


def default_handlers(
    *,
    config: AppConfig,
    run_on: str,
    run_id: str,
    base_dir: Path | None = None,
) -> dict[str, StageHandler]:
    """装配默认阶段处理器。

    - ``ingest``：真实抓 RSS（联网）；
    - ``digest``：离线成稿（不联网），读 ``raw_items.json`` 写 ``brief.json``；
    - ``tts``：本地 macOS ``say`` 配音，读 ``brief.json`` 写 ``audio.wav``/``subtitle.srt``；
    - ``media`` / ``render``：**尚未实现**，故意不装配 → 记为「未实现，跳过」。
    """
    return {
        "ingest": _make_ingest_handler(config=config, run_on=run_on, run_id=run_id, base_dir=base_dir),
        "digest": _make_digest_handler(),
        "tts": _make_tts_handler(),
    }


def _make_ingest_handler(
    *,
    config: AppConfig,
    run_on: str,
    run_id: str,
    base_dir: Path | None,
) -> StageHandler:
    def handler(run_dir: Path) -> Path:
        try:
            from ingest.rss_fetcher import run_ingest
        except ImportError:  # pragma: no cover - 以 `src.ingest.*` 方式导入时的兜底
            from src.ingest.rss_fetcher import run_ingest

        result = run_ingest(config=config, run_on=run_on, base_dir=base_dir, run_id=run_id)
        return Path(result.output_path)

    return handler


def _make_digest_handler() -> StageHandler:
    def handler(run_dir: Path) -> Path:
        try:
            from digest.script_generator import (
                cluster_topics,
                generate_script,
                load_raw,
                select_news,
            )
        except ImportError:  # pragma: no cover - 以 `src.digest.*` 方式导入时的兜底
            from src.digest.script_generator import (
                cluster_topics,
                generate_script,
                load_raw,
                select_news,
            )

        raw = load_raw(run_dir / "raw_items.json")
        items = list(raw.items)
        if len(items) < NEWS_COUNT:
            raise ValueError(f"原始条目不足 {NEWS_COUNT} 条，当前只有 {len(items)} 条")

        clusters = cluster_topics(items, max_topics=NEWS_COUNT)
        selected = select_news(clusters, items, max_count=NEWS_COUNT)

        chosen = list(selected)
        chosen_urls = {item.url for item in chosen}
        for item in items:
            if len(chosen) >= NEWS_COUNT:
                break
            if item.url not in chosen_urls:
                chosen.append(item)
                chosen_urls.add(item.url)

        script = generate_script(
            chosen,
            max_count=NEWS_COUNT,
            client=None,
            run_id=raw.run_id,
            date=raw.date,
            timezone_name=raw.timezone,
        )
        output = run_dir / "brief.json"
        write_json(output, script.to_dict())
        return output

    return handler


def _make_tts_handler(voice: str | None = None) -> StageHandler:
    def handler(run_dir: Path) -> Path:
        if shutil.which("say") is None:
            raise RuntimeError("未找到 macOS `say` 命令，无法本地合成配音")

        try:
            from common.contracts import BriefScript
            from tts.local_say_provider import SayTTSProvider
        except ImportError:  # pragma: no cover - 以 `src.tts.*` 方式导入时的兜底
            from src.common.contracts import BriefScript
            from src.tts.local_say_provider import SayTTSProvider

        brief = BriefScript.from_file(run_dir / "brief.json")
        text = " ".join(item.narration for item in brief.items)
        provider = SayTTSProvider(voice=voice)
        result = provider.synthesize(text, run_dir)
        return Path(result.audio_path)

    return handler


def plan_pipeline(
    *,
    config: AppConfig,
    handlers: Mapping[str, StageHandler],
) -> list[StageOutcome]:
    """dry-run 用的阶段计划 + 依赖检查结论（不落盘、不联网）。"""
    plan: list[StageOutcome] = []
    for stage in STAGE_ORDER:
        enabled = bool(getattr(config.enabled, stage, True))
        implemented = stage in handlers
        upstream = STAGE_UPSTREAM.get(stage, ())
        if not enabled:
            reason, message = SKIP_DISABLED, f"config.enabled.{stage}=false"
        elif not implemented:
            reason, message = SKIP_NOT_IMPLEMENTED, "未装配处理器（功能尚未实现）"
        elif upstream:
            # 上游依赖是"会不会被跳过"的前提，dry-run 只把依赖关系报出来。
            reason, message = "", "需要上游产物：" + "、".join(upstream)
        else:
            reason, message = "", ""
        plan.append(
            StageOutcome(
                stage=stage,
                status=STATUS_PLANNED,
                reason=reason,
                message=message,
                artifact=None,
            )
        )
    return plan


def run_pipeline(
    *,
    config_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    run_on: date_cls | str | None = None,
    dry_run: bool = False,
    handlers: Mapping[str, StageHandler] | None = None,
) -> PipelineResult:
    """跑一次流水线。

    参数
    ----
    config_path:
        ``config.yaml`` 路径，默认仓库根目录那份。
    output_dir:
        运行目录根（``runs/``），最终目录是 ``<output_dir>/<date>/<run_id>/``。
    run_on:
        运行日期 YYYY-MM-DD，默认取配置时区的今天。
    dry_run:
        只算阶段计划与依赖检查结论，不落盘、不联网。
    handlers:
        阶段处理器注入；``None`` 表示用 :func:`default_handlers`。
    """
    config = load_config(config_path)
    base_dir = Path(output_dir) if output_dir else None
    date_str = resolve_run_date(run_on, config)
    run_id = generate_run_id()

    if handlers is None:
        handlers = default_handlers(config=config, run_on=date_str, run_id=run_id, base_dir=base_dir)

    # dry-run：目录不创建，处理器不调用。
    run_path = run_dir(run_id, date_str, base_dir, create=not dry_run)

    if dry_run:
        plan = plan_pipeline(config=config, handlers=handlers)
        return PipelineResult(
            run_id=run_id,
            date=date_str,
            run_dir=run_path,
            dry_run=True,
            success=True,
            stages=plan,
        )

    outcomes: list[StageOutcome] = []
    pipeline_enabled = bool(getattr(config.enabled, "pipeline", True))

    for stage in STAGE_ORDER:
        enabled = bool(getattr(config.enabled, stage, True))
        handler = handlers.get(stage)

        if not pipeline_enabled or not enabled:
            reason = SKIP_DISABLED
            message = (
                "config.enabled.pipeline=false"
                if not pipeline_enabled
                else f"config.enabled.{stage}=false"
            )
            logger.warning("%s 阶段：%s（%s）", stage, reason, message)
            outcomes.append(StageOutcome(stage=stage, status=STATUS_SKIPPED, reason=reason, message=message))
            continue

        if handler is None:
            logger.warning("%s 阶段：%s（功能尚未实现）", stage, SKIP_NOT_IMPLEMENTED)
            outcomes.append(
                StageOutcome(
                    stage=stage,
                    status=STATUS_SKIPPED,
                    reason=SKIP_NOT_IMPLEMENTED,
                    message="该阶段尚未实现，没有装配处理器",
                )
            )
            continue

        upstream = STAGE_UPSTREAM.get(stage, ())
        missing = [name for name in upstream if not (run_path / name).exists()]
        if missing:
            message = "运行目录缺少上游产物：" + "、".join(missing)
            logger.warning("%s 阶段：%s（%s）", stage, SKIP_UPSTREAM_MISSING, message)
            outcomes.append(
                StageOutcome(stage=stage, status=STATUS_SKIPPED, reason=SKIP_UPSTREAM_MISSING, message=message)
            )
            continue

        try:
            artifact = handler(run_path)
        except Exception as exc:  # 阶段失败：记录并留痕，后续阶段按"上游缺失"跳过
            message = f"{type(exc).__name__}: {exc}"
            logger.exception("%s 阶段失败：%s", stage, message)
            write_error(run_path, run_id, stage, message)
            outcomes.append(StageOutcome(stage=stage, status=STATUS_FAILED, message=message))
            continue

        if artifact is None:
            logger.warning("%s 阶段：%s（处理器未产出文件）", stage, SKIP_NOT_IMPLEMENTED)
            outcomes.append(
                StageOutcome(
                    stage=stage,
                    status=STATUS_SKIPPED,
                    reason=SKIP_NOT_IMPLEMENTED,
                    message="处理器返回 None，没有产出文件",
                )
            )
            continue

        artifact_path = Path(artifact)
        if not artifact_path.exists():
            message = f"处理器返回的产物不存在：{artifact_path}"
            logger.error("%s 阶段：%s", stage, message)
            outcomes.append(StageOutcome(stage=stage, status=STATUS_FAILED, message=message))
            continue

        logger.info("%s 阶段完成：%s", stage, artifact_path)
        outcomes.append(
            StageOutcome(
                stage=stage,
                status=STATUS_OK,
                artifact=_relative(artifact_path, run_path),
            )
        )

    log_path = run_path / PIPELINE_LOG_NAME
    write_json(
        log_path,
        {
            "run_id": run_id,
            "date": date_str,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "stages": [item.to_dict() for item in outcomes],
        },
    )

    success = not any(item.status == STATUS_FAILED for item in outcomes)
    return PipelineResult(
        run_id=run_id,
        date=date_str,
        run_dir=run_path,
        dry_run=False,
        success=success,
        stages=outcomes,
        log_path=log_path,
    )


__all__ = [
    "PIPELINE_LOG_NAME",
    "SKIP_DISABLED",
    "SKIP_NOT_IMPLEMENTED",
    "SKIP_UPSTREAM_MISSING",
    "STAGE_ORDER",
    "STAGE_UPSTREAM",
    "STATUS_FAILED",
    "STATUS_OK",
    "STATUS_PLANNED",
    "STATUS_SKIPPED",
    "PipelineResult",
    "StageHandler",
    "StageOutcome",
    "default_handlers",
    "plan_pipeline",
    "resolve_run_date",
    "run_pipeline",
]
