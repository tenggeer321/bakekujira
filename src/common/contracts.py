"""数据契约（Issue #1）。

模块之间只通过 JSON 文件通信，所有跨模块结构都定义在这里：

- :class:`BriefScript` —— digest 阶段产物（``runs/<date>/<run_id>/brief.json``）
- :class:`AssetManifest` —— media/tts 阶段产物（``runs/<date>/<run_id>/manifest.json``）

两个模型共用同一个常量 :data:`NEWS_COUNT`，保证 brief 与 manifest 的条目数一致。
"""

from __future__ import annotations

import json
import re
from datetime import date as _date
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

#: 每次运行固定产出的新闻条数。BriefScript / AssetManifest 共用此常量。
NEWS_COUNT = 5

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _validate_http_url(value: str, field: str = "source_url") -> str:
    """校验 http/https 合法 URL。"""
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"{field} 必须是以 http:// 或 https:// 开头的合法 URL，当前为 {value!r}")
    if not parsed.netloc:
        raise ValueError(f"{field} 必须包含主机名，当前为 {value!r}")
    return value


def _normalize_date(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, _date):
        return value.isoformat()
    return value


def _check_date(value: str) -> str:
    if not _DATE_RE.match(value):
        raise ValueError(f"date 必须是 YYYY-MM-DD 格式，当前为 {value!r}")
    try:
        _date.fromisoformat(value)
    except ValueError as exc:  # pragma: no cover - 交给 pydantic 报错
        raise ValueError(f"date 不是合法日期，当前为 {value!r}") from exc
    return value


class ContractModel(BaseModel):
    """所有契约模型的基类：统一空白处理与 JSON 读写工具。"""

    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")

    @classmethod
    def from_json(cls, data: str | bytes):
        """从 JSON 字符串/字节解析。"""
        return cls.model_validate_json(data)

    @classmethod
    def from_file(cls, path: str | Path):
        """从 JSON 文件解析。"""
        return cls.model_validate_json(Path(path).read_text(encoding="utf-8"))

    def dump_json(self, path: str | Path | None = None, *, indent: int = 2) -> str:
        """序列化为 JSON 文本；给了 ``path`` 就同时落盘。"""
        text = self.model_dump_json(indent=indent)
        if path is not None:
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text + "\n", encoding="utf-8")
        return text

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class NewsItem(ContractModel):
    """单条新闻条目。"""

    title: str = Field(min_length=1, description="新闻标题")
    narration: str = Field(min_length=1, description="口播稿")
    image_keywords: list[str] = Field(min_length=1, description="配图检索关键词")
    source_name: str = Field(min_length=1, description="来源媒体名")
    source_url: str = Field(min_length=1, description="原文链接，必须是 http/https")

    published_at: datetime | None = Field(default=None, description="发布时间，可选")
    summary: str | None = Field(default=None, description="摘要，可选")
    image_urls: list[str] = Field(default_factory=list, description="已抓取的图片链接，可选")

    @field_validator("image_keywords")
    @classmethod
    def _check_keywords(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("image_keywords 不能为空列表")
        for keyword in value:
            if not keyword.strip():
                raise ValueError("image_keywords 不能包含空字符串")
        return value

    @field_validator("source_url")
    @classmethod
    def _check_source_url(cls, value: str) -> str:
        return _validate_http_url(value, "source_url")


class BriefScript(ContractModel):
    """选题与口播稿契约：严格 :data:`NEWS_COUNT` 条。"""

    run_id: str = Field(min_length=1, description="本次运行标识")
    date: str = Field(min_length=1, description="运行日期 YYYY-MM-DD")
    timezone: str = Field(min_length=1, description="时区，如 Asia/Shanghai")
    news_count: int = Field(default=NEWS_COUNT, description="新闻条数，必须为 5")
    items: list[NewsItem] = Field(
        min_length=NEWS_COUNT,
        max_length=NEWS_COUNT,
        description=f"必须恰好 {NEWS_COUNT} 条新闻",
    )

    @field_validator("date", mode="before")
    @classmethod
    def _normalize_date_field(cls, value: Any) -> Any:
        return _normalize_date(value)

    @field_validator("date")
    @classmethod
    def _check_date_field(cls, value: str) -> str:
        return _check_date(value)

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str) -> str:
        try:
            from zoneinfo import ZoneInfo, available_timezones

            try:
                ZoneInfo(value)
            except Exception:
                known = available_timezones()
                if known and value not in known:
                    raise ValueError(f"timezone 不是合法时区，当前为 {value!r}")
        except ImportError:  # pragma: no cover - 标准库缺失时跳过
            pass
        return value

    @field_validator("news_count")
    @classmethod
    def _check_news_count(cls, value: int) -> int:
        if value != NEWS_COUNT:
            raise ValueError(f"news_count 必须等于 {NEWS_COUNT}，当前为 {value}")
        return value

    @model_validator(mode="after")
    def _check_item_count(self) -> "BriefScript":
        if len(self.items) != NEWS_COUNT:
            raise ValueError(f"items 必须恰好 {NEWS_COUNT} 条，当前为 {len(self.items)} 条")
        if self.news_count != len(self.items):
            raise ValueError(
                f"news_count({self.news_count}) 与 items 数量({len(self.items)}) 不一致"
            )
        return self


class ManifestItem(ContractModel):
    """单条新闻对应的素材产物。"""

    audio_path: str = Field(min_length=1, description="配音文件路径")
    audio_duration_sec: float = Field(gt=0, description="配音时长（秒），必须大于 0")
    subtitle_path: str = Field(min_length=1, description="字幕文件路径")
    image_paths: list[str] = Field(description="图片素材路径列表")
    card_path: str = Field(min_length=1, description="卡片图路径")

    @field_validator("image_paths")
    @classmethod
    def _check_image_paths(cls, value: list[str]) -> list[str]:
        for item in value:
            if not item.strip():
                raise ValueError("image_paths 不能包含空字符串")
        return value


class AssetManifest(ContractModel):
    """素材清单契约：条目数与 :class:`BriefScript` 一致。"""

    run_id: str = Field(min_length=1, description="本次运行标识")
    date: str = Field(min_length=1, description="运行日期 YYYY-MM-DD")
    timezone: str = Field(min_length=1, description="时区，如 Asia/Shanghai")
    total_duration_sec: float = Field(gt=0, description="成片总时长（秒），必须大于 0")
    items: list[ManifestItem] = Field(
        min_length=NEWS_COUNT,
        max_length=NEWS_COUNT,
        description=f"必须恰好 {NEWS_COUNT} 条",
    )

    @field_validator("date", mode="before")
    @classmethod
    def _normalize_date_field(cls, value: Any) -> Any:
        return _normalize_date(value)

    @field_validator("date")
    @classmethod
    def _check_date_field(cls, value: str) -> str:
        return _check_date(value)

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str) -> str:
        try:
            from zoneinfo import ZoneInfo, available_timezones

            try:
                ZoneInfo(value)
            except Exception:
                known = available_timezones()
                if known and value not in known:
                    raise ValueError(f"timezone 不是合法时区，当前为 {value!r}")
        except ImportError:  # pragma: no cover - 标准库缺失时跳过
            pass
        return value

    @model_validator(mode="after")
    def _check_item_count(self) -> "AssetManifest":
        if len(self.items) != NEWS_COUNT:
            raise ValueError(f"items 必须恰好 {NEWS_COUNT} 条，当前为 {len(self.items)} 条")
        return self


class RawItem(ContractModel):
    """采集模块的原始条目（``raw_items.json`` 里的每条）。"""

    title: str = Field(min_length=1, description="新闻标题")
    url: str = Field(min_length=1, description="原文链接，必须是 http/https")
    source_name: str = Field(min_length=1, description="来源媒体名")
    published_at: datetime | None = Field(default=None, description="发布时间，可选")
    summary: str | None = Field(default=None, description="摘要，可选")

    @field_validator("url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        return _validate_http_url(value, "url")


class RawItems(ContractModel):
    """采集模块产物：``runs/<date>/<run_id>/raw_items.json``。"""

    run_id: str = Field(min_length=1, description="本次运行标识")
    date: str = Field(min_length=1, description="运行日期 YYYY-MM-DD")
    timezone: str = Field(min_length=1, description="时区，如 Asia/Shanghai")
    items: list[RawItem] = Field(min_length=1, description="抓取到的原始条目")

    @field_validator("date", mode="before")
    @classmethod
    def _normalize_date_field(cls, value: Any) -> Any:
        return _normalize_date(value)

    @field_validator("date")
    @classmethod
    def _check_date_field(cls, value: str) -> str:
        return _check_date(value)


#: JSON Schema 契约文件路径（相对本文件）
SCHEMA_PATH = Path(__file__).resolve().parent / "contracts.schema.json"


def build_schema() -> dict[str, Any]:
    """导出 BriefScript / AssetManifest 的 JSON Schema。"""
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "finance-news-channel contracts",
        "$defs": {
            "BriefScript": BriefScript.model_json_schema(),
            "AssetManifest": AssetManifest.model_json_schema(),
            "RawItems": RawItems.model_json_schema(),
        },
    }


def export_schema(path: str | Path | None = None) -> Path:
    """把 JSON Schema 写到 ``src/common/contracts.schema.json``。"""
    target = Path(path) if path else SCHEMA_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(build_schema(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def main() -> None:
    """命令行入口：重新生成 JSON Schema 契约文件。"""
    print(f"wrote {export_schema()}")


def load_json(path: str | Path) -> Any:
    """读取 JSON 文件（模块间通信的统一入口）。"""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump_json(data: Any, path: str | Path, *, indent: int = 2) -> Path:
    """把数据写成 JSON 文件（模块间通信的统一出口）。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(data, ensure_ascii=False, indent=indent) + "\n",
        encoding="utf-8",
    )
    return target


__all__ = [
    "NEWS_COUNT",
    "AssetManifest",
    "BriefScript",
    "ContractModel",
    "ManifestItem",
    "NewsItem",
    "RawItem",
    "RawItems",
    "dump_json",
    "load_json",
]
