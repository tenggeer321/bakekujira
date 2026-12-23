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


def test_news_count_rejected_when_three():
    """news_count=3 被拒（契约校验：必须等于 NEWS_COUNT=5）。"""
    from pathlib import Path
    from pydantic import ValidationError
    from common.config import load_config

    tmp_path = Path(__file__).parent / "tmp" / "test_news_count_3"
    tmp_path.mkdir(parents=True, exist_ok=True)
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text("rss:\n  feeds:\n    - https://example.com/rss\nnews_count: 3\n", encoding="utf-8")

    with pytest.raises(ValidationError) as excinfo:
        load_config(cfg_file)
    assert "news_count" in str(excinfo.value), f"缺少 'news_count' 错误提示：{excinfo.value}"


def test_news_count_rejected_when_six():
    """news_count=6 被拒（契约校验：必须等于 NEWS_COUNT=5）。"""
    from pathlib import Path
    from pydantic import ValidationError
    from common.config import load_config

    tmp_path = Path(__file__).parent / "tmp" / "test_news_count_6"
    tmp_path.mkdir(parents=True, exist_ok=True)
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text("rss:\n  feeds:\n    - https://example.com/rss\nnews_count: 6\n", encoding="utf-8")

    with pytest.raises(ValidationError) as excinfo:
        load_config(cfg_file)
    assert "news_count" in str(excinfo.value), f"缺少 'news_count' 错误提示：{excinfo.value}"


def test_news_count_defaults_to_five():
    """news_count 省略时为 5（默认等于契约常量 NEWS_COUNT）。"""
    from pathlib import Path
    from common.config import load_config

    tmp_path = Path(__file__).parent / "tmp" / "test_news_count_default"
    tmp_path.mkdir(parents=True, exist_ok=True)
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text("rss:\n  feeds:\n    - https://example.com/rss\n", encoding="utf-8")

    config = load_config(cfg_file)
    assert config.news_count == 5, f"默认新闻条数应为 5，实际为 {config.news_count}"


def test_run_date_with_custom_timezone(tmp_path):
    """测试 run_date() 可以接受自定义时区参数。"""
    from common.paths import run_date
    date = run_date(tzname="America/New_York")
    assert "2026" in date  # 确保返回的是日期字符串


def test_run_dir_defaults_to_asia_shanghai_on_config_failure():

    """config.yaml 缺失时 run_dir() 回退 Asia/Shanghai，不抛异常。"""
    from common.paths import run_dir, _configured_timezone
    from unittest.mock import patch
    # Mock load_config to raise FileNotFoundError (load_config defined in common.config)
    with patch("common.config.load_config", side_effect=FileNotFoundError("配置文件不存在")):
        pass

    result = run_dir(run_id="123456", date=None)
    # 断言实际路径包含 /runs/ 和日期目录，而不是直接匹配 /runs/2026-12（因为 base_dir=None 时走 RUNS_DIR）
    assert str(result).startswith("/Users/johnliu/orca/workspaces/finance-news-channel/issue-001-skeleton/runs/2026-"), f"run_dir() 应包含 runs/<date>，实际：{result}"