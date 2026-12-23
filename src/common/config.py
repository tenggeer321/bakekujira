"""配置加载：``config.yaml`` + ``.env``。

- ``config.yaml``：仓库根目录的结构化配置，用 Pydantic 校验。
- ``.env``：密钥等敏感信息，只从环境变量读取，不入库；``.env.example`` 仅含占位符。
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .contracts import NEWS_COUNT

#: 仓库根目录（src/common/config.py -> src/common -> src -> <repo>）
REPO_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_CONFIG_PATH = REPO_ROOT / "config.yaml"
DEFAULT_ENV_PATH = REPO_ROOT / ".env"

_RESOLUTION_RE = re.compile(r"^\d{2,5}x\d{2,5}$")


class RssConfig(BaseModel):
    """RSS 源配置。"""

    model_config = ConfigDict(extra="ignore")

    feeds: list[str] = Field(min_length=1, description="RSS 订阅地址列表")

    @field_validator("feeds")
    @classmethod
    def _check_feeds(cls, value: list[str]) -> list[str]:
        for feed in value:
            parsed = feed.strip()
            if not parsed.startswith(("http://", "https://")):
                raise ValueError(f"rss.feeds 必须是 http/https 地址，当前为 {feed!r}")
        return value


class EnabledConfig(BaseModel):
    """各模块开关。"""

    model_config = ConfigDict(extra="ignore")

    ingest: bool = True
    digest: bool = True
    media: bool = True
    tts: bool = True
    render: bool = True
    pipeline: bool = True


class RetryConfig(BaseModel):
    """重试参数。"""

    model_config = ConfigDict(extra="ignore")

    max_attempts: int = Field(default=3, ge=1)
    backoff_seconds: float = Field(default=5, ge=0)


class AppConfig(BaseModel):
    """``config.yaml`` 的完整结构。"""

    model_config = ConfigDict(extra="ignore")

    rss: RssConfig
    timezone: str = Field(default="Asia/Shanghai", min_length=1)
    target_resolution: str = Field(default="1080x1920")
    news_count: int = Field(
        default_factory=lambda: NEWS_COUNT,
        description=f"新闻条数，必须等于 contracts.NEWS_COUNT（{NEWS_COUNT}）",
    )
    enabled: EnabledConfig = Field(default_factory=EnabledConfig)
    retry: RetryConfig = Field(default_factory=RetryConfig)
    timeout_seconds: int = Field(default=30, gt=0)

    @field_validator("news_count")
    @classmethod
    def _check_news_count(cls, value: int) -> int:
        """news_count 必须与数据契约的 NEWS_COUNT 一致。"""
        if value != NEWS_COUNT:
            raise ValueError(f"news_count 必须等于 {NEWS_COUNT}，当前为 {value}")
        return value

    @field_validator("target_resolution")
    @classmethod
    def _check_resolution(cls, value: str) -> str:
        if not _RESOLUTION_RE.match(value):
            raise ValueError(f"target_resolution 必须形如 1080x1920，当前为 {value!r}")
        return value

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


class Secrets(BaseModel):
    """``.env`` 中的敏感配置（只占位符 / 环境变量注入）。"""

    model_config = ConfigDict(extra="ignore")

    llm_api_key: str | None = None
    tts_api_key: str | None = None
    image_api_key: str | None = None
    publish_target: str | None = None

    @property
    def is_complete(self) -> bool:
        """是否已经填齐所有必需密钥。"""
        return all(
            getattr(self, field)
            for field in ("llm_api_key", "tts_api_key", "image_api_key")
        )


def parse_env_file(path: str | Path) -> dict[str, str]:
    """极简 ``.env`` 解析：``KEY=VALUE``，忽略注释与空行。"""
    env_path = Path(path)
    if not env_path.exists():
        return {}

    result: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            result[key] = value
    return result


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """读取并校验 ``config.yaml``。"""
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    if not path.exists():
        raise FileNotFoundError(f"配置文件不存在：{path}")

    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"配置文件格式错误，应为 YAML 映射：{path}")
    return AppConfig.model_validate(raw)


def load_secrets(env_path: str | Path | None = None) -> Secrets:
    """读取 ``.env``；环境变量优先级更高。"""
    path = Path(env_path) if env_path else DEFAULT_ENV_PATH
    values = parse_env_file(path)

    env_map = {
        "llm_api_key": "LLM_API_KEY",
        "tts_api_key": "TTS_API_KEY",
        "image_api_key": "IMAGE_API_KEY",
        "publish_target": "PUBLISH_TARGET",
    }
    resolved: dict[str, Any] = {}
    for field, key in env_map.items():
        value = os.environ.get(key) or values.get(key) or None
        resolved[field] = value
    return Secrets.model_validate(resolved)


def load_settings(
    config_path: str | Path | None = None,
    env_path: str | Path | None = None,
) -> tuple[AppConfig, Secrets]:
    """一次性加载配置与密钥。"""
    return load_config(config_path), load_secrets(env_path)


__all__ = [
    "AppConfig",
    "DEFAULT_CONFIG_PATH",
    "DEFAULT_ENV_PATH",
    "EnabledConfig",
    "REPO_ROOT",
    "RetryConfig",
    "RssConfig",
    "Secrets",
    "load_config",
    "load_secrets",
    "load_settings",
    "parse_env_file",
]
