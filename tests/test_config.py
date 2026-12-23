"""配置加载测试：config.yaml + .env。"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from common.config import (
    AppConfig,
    load_config,
    load_secrets,
    load_settings,
    parse_env_file,
)
from common.paths import REPO_ROOT

CONFIG_PATH = REPO_ROOT / "config.yaml"


def test_repo_config_yaml_is_valid():
    config = load_config(CONFIG_PATH)
    assert config.timezone == "Asia/Shanghai"
    assert config.target_resolution == "1080x1920"
    assert config.news_count == 5
    assert config.timeout_seconds == 30
    assert config.retry.max_attempts == 3
    assert config.retry.backoff_seconds == 5


def test_repo_config_has_rss_feeds():
    config = load_config(CONFIG_PATH)
    assert len(config.rss.feeds) >= 2
    for feed in config.rss.feeds:
        assert feed.startswith(("http://", "https://"))


def test_all_stage_switches_default_true():
    config = load_config(CONFIG_PATH)
    for stage in ("ingest", "digest", "media", "tts", "render", "pipeline"):
        assert getattr(config.enabled, stage) is True


def test_missing_config_file_raises():
    with pytest.raises(FileNotFoundError):
        load_config(REPO_ROOT / "does-not-exist.yaml")


def test_invalid_resolution_is_rejected(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        "rss:\n  feeds:\n    - https://example.com/rss\n"
        "target_resolution: 1080\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError) as excinfo:
        load_config(path)
    assert "target_resolution" in str(excinfo.value)


def test_invalid_rss_feed_is_rejected(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        "rss:\n  feeds:\n    - not-a-url\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError) as excinfo:
        load_config(path)
    assert "feeds" in str(excinfo.value)


def test_empty_rss_feeds_is_rejected(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("rss:\n  feeds: []\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(path)


def test_parse_env_file(tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text(
        "# comment\n"
        "LLM_API_KEY=abc123\n"
        'TTS_API_KEY="quoted"\n'
        "\n"
        "PUBLISH_TARGET=youtube\n"
        "export IMAGE_API_KEY=xyz\n"
        "MALFORMED_LINE\n",
        encoding="utf-8",
    )
    values = parse_env_file(env_path)
    assert values == {
        "LLM_API_KEY": "abc123",
        "TTS_API_KEY": "quoted",
        "PUBLISH_TARGET": "youtube",
        "IMAGE_API_KEY": "xyz",
    }


def test_missing_env_file_returns_empty(tmp_path):
    assert parse_env_file(tmp_path / "nope.env") == {}


def test_load_secrets_reads_env_file(tmp_path, monkeypatch):
    for key in ("LLM_API_KEY", "TTS_API_KEY", "IMAGE_API_KEY", "PUBLISH_TARGET"):
        monkeypatch.delenv(key, raising=False)
    env_path = tmp_path / ".env"
    env_path.write_text(
        "LLM_API_KEY=abc\nTTS_API_KEY=def\nIMAGE_API_KEY=ghi\nPUBLISH_TARGET=local\n",
        encoding="utf-8",
    )
    secrets = load_secrets(env_path)
    assert secrets.llm_api_key == "abc"
    assert secrets.tts_api_key == "def"
    assert secrets.image_api_key == "ghi"
    assert secrets.publish_target == "local"
    assert secrets.is_complete is True


def test_environment_variable_wins_over_env_file(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "from-env-var")
    env_path = tmp_path / ".env"
    env_path.write_text("LLM_API_KEY=from-file\n", encoding="utf-8")
    secrets = load_secrets(env_path)
    assert secrets.llm_api_key == "from-env-var"


def test_env_example_has_no_real_secrets():
    example = Path(REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for key in ("LLM_API_KEY", "TTS_API_KEY", "IMAGE_API_KEY", "PUBLISH_TARGET"):
        assert f"{key}=" in example
    # 占位符后面不允许有内容
    for line in example.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            assert value.strip() == "", f"{key} 不应包含真实值"


def test_load_settings_returns_config_and_secrets(tmp_path):
    config, secrets = load_settings(CONFIG_PATH, tmp_path / ".env")
    assert isinstance(config, AppConfig)
    assert secrets.llm_api_key is None
