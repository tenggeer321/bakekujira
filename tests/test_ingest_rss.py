"""RSS 采集、日期窗口、失败隔离与 raw_items 落盘。全部离线。"""

from __future__ import annotations

import logging
import threading
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from common.contracts import RawItems
from ingest.rss_fetcher import (
    DEFAULT_USER_AGENT,
    FeedParseError,
    FetchError,
    IngestError,
    clean_text,
    fetch_feeds,
    parse_feed,
    previous_day_window,
    published_in_window,
    run_ingest,
    urllib_fetcher,
    write_raw_items,
)
from ingest.__main__ import main

FIXTURES = Path(__file__).parent / "fixtures" / "rss"
RUN_ON = "2026-12-23"
RUN_ID = "20261223T120000Z-abc123"
SHANGHAI = ZoneInfo("Asia/Shanghai")
NEW_YORK = ZoneInfo("America/New_York")

FEEDS = [
    "https://news.example/feed_a.xml",
    "https://news.example/feed_b.xml",
    "https://news.example/feed_atom.xml",
    "https://news.example/feed_broken.xml",
    "https://news.example/feed_404.xml",
]


def _config(tmp_path: Path, feeds: list[str] | None = None, **extra: object) -> Path:
    retry_attempts = extra.get("max_attempts", 2)
    backoff = extra.get("backoff_seconds", 0)
    timeout = extra.get("timeout_seconds", 5)
    timezone_name = extra.get("timezone", "Asia/Shanghai")
    body = "\n".join(
        [
            "rss:",
            "  feeds:",
            *[f"    - {feed}" for feed in (feeds or FEEDS)],
            f"timezone: {timezone_name}",
            f"timeout_seconds: {timeout}",
            "retry:",
            f"  max_attempts: {retry_attempts}",
            f"  backoff_seconds: {backoff}",
            "",
        ]
    )
    path = tmp_path / "config.yaml"
    path.write_text(body, encoding="utf-8")
    return path


def _fixture_fetcher(calls: list[str] | None = None, user_agents: list[str] | None = None, timeouts: list[float] | None = None):
    def fetch(url: str, *, timeout: float, user_agent: str) -> bytes:
        if calls is not None:
            calls.append(url)
        if user_agents is not None:
            user_agents.append(user_agent)
        if timeouts is not None:
            timeouts.append(timeout)
        name = url.rsplit("/", 1)[-1]
        if name == "feed_404.xml":
            raise FetchError(f"HTTP 404 for {url}: Not Found")
        return (FIXTURES / name).read_bytes()

    return fetch


def _forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args, **kwargs):
        raise AssertionError("测试禁止访问网络")

    monkeypatch.setattr(urllib.request, "urlopen", blocked)


def test_clean_text_strips_tags_decodes_entities_and_collapses_space():
    assert clean_text("<p>起点&amp;摘要</p>") == "起点&摘要"
    assert clean_text("<div>正文&nbsp;摘要<script>alert(1)</script></div>") == "正文 摘要"
    assert clean_text("  hello   world  ") == "hello world"
    assert clean_text("   ") is None
    assert clean_text(None) is None


def test_previous_day_window_is_inclusive_in_shanghai():
    start, end = previous_day_window(date(2026, 12, 23), SHANGHAI)
    assert start == datetime(2026, 12, 22, 0, 0, 0, tzinfo=SHANGHAI)
    assert end == datetime(2026, 12, 22, 23, 59, 59, 999999, tzinfo=SHANGHAI)
    assert published_in_window(datetime(2026, 12, 21, 16, 0, tzinfo=timezone.utc), date(2026, 12, 23), SHANGHAI)
    assert published_in_window(datetime(2026, 12, 22, 15, 59, 59, tzinfo=timezone.utc), date(2026, 12, 23), SHANGHAI)
    assert not published_in_window(datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc), date(2026, 12, 23), SHANGHAI)
    assert not published_in_window(datetime(2026, 12, 21, 15, 59, 59, tzinfo=timezone.utc), date(2026, 12, 23), SHANGHAI)


def test_window_follows_configured_timezone_not_utc():
    """纽约前一天的两端，用 UTC 时刻核对，避免和上海窗口混在一起。"""
    run_on = date(2026, 12, 23)
    assert published_in_window(datetime(2026, 12, 22, 5, 0, tzinfo=timezone.utc), run_on, NEW_YORK)
    assert not published_in_window(datetime(2026, 12, 22, 4, 59, 59, tzinfo=timezone.utc), run_on, NEW_YORK)
    assert published_in_window(datetime(2026, 12, 23, 4, 59, 59, tzinfo=timezone.utc), run_on, NEW_YORK)
    assert not published_in_window(datetime(2026, 12, 23, 5, 0, tzinfo=timezone.utc), run_on, NEW_YORK)


def test_parse_404_body_is_not_a_feed():
    with pytest.raises(FeedParseError, match="feed_404"):
        parse_feed((FIXTURES / "feed_404.xml").read_bytes(), feed_url="https://news.example/feed_404.xml", tz=SHANGHAI)


def test_parse_broken_xml_raises():
    with pytest.raises(FeedParseError, match="feed_broken"):
        parse_feed((FIXTURES / "feed_broken.xml").read_bytes(), feed_url="https://news.example/feed_broken.xml", tz=SHANGHAI)


def test_offline_fixtures_dedup_window_and_isolate_failures(tmp_path, caplog, monkeypatch):
    _forbid_network(monkeypatch)
    calls: list[str] = []
    agents: list[str] = []
    timeouts: list[float] = []
    caplog.set_level(logging.WARNING, logger="ingest.rss_fetcher")
    result = run_ingest(
        config_path=_config(tmp_path, timeout_seconds=7, max_attempts=2, backoff_seconds=0),
        run_on=RUN_ON,
        base_dir=tmp_path / "runs",
        fetcher=_fixture_fetcher(calls, agents, timeouts),
        run_id=RUN_ID,
    )

    assert result.output_path == tmp_path / "runs" / RUN_ON / RUN_ID / "raw_items.json"
    assert result.output_path.parent.name == result.raw_items.run_id
    assert result.output_path.parent.parent.name == result.raw_items.date
    assert set(timeouts) == {7}
    assert set(agents) == {DEFAULT_USER_AGENT}
    # 成功源只请求一次；失败源按 config 的 max_attempts 重试后跳过。
    assert calls.count("https://news.example/feed_a.xml") == 1
    assert calls.count("https://news.example/feed_broken.xml") == 2
    assert calls.count("https://news.example/feed_404.xml") == 2

    failed_urls = [item.url for item in result.failed_feeds]
    assert failed_urls == [
        "https://news.example/feed_broken.xml",
        "https://news.example/feed_404.xml",
    ]
    assert "HTTP 404" in result.failed_feeds[1].error
    assert "https://news.example/feed_404.xml" in caplog.text
    assert "https://news.example/feed_broken.xml" in caplog.text
    assert "失败源清单" in caplog.text
    assert "日期缺失应保留" in caplog.text
    assert "无法解析" in caplog.text

    loaded = RawItems.from_file(result.output_path)
    assert loaded.run_id == RUN_ID
    assert loaded.date == RUN_ON
    assert loaded.timezone == "Asia/Shanghai"
    titles = [item.title for item in loaded.items]
    assert titles == [
        "边界起点应保留",
        "边界终点应保留",
        "日期缺失应保留",
        "日期无法解析应保留",
        "只有正文应提取摘要",
        "两者都有时用摘要",
        "独立新闻：航运指数回落",
        "原子源独立条目",
    ]
    assert "次日零点应丢弃" not in titles
    assert "前一日末应丢弃" not in titles
    assert "链接重复但标题不同" not in titles
    assert "边界终点应保留！" not in titles
    assert "原子源窗口外" not in titles

    by_title = {item.title: item for item in loaded.items}
    assert by_title["边界起点应保留"].url == "https://example.com/news/start?id=1"
    assert by_title["边界终点应保留"].url == "https://example.com/news/end"
    assert by_title["独立新闻：航运指数回落"].url == "https://example.com/news/unique"
    assert by_title["边界起点应保留"].summary == "起点&摘要"
    assert by_title["只有正文应提取摘要"].summary == "正文 摘要"
    assert by_title["两者都有时用摘要"].summary == "短摘要"
    assert by_title["原子源独立条目"].summary == "原子摘要"
    assert by_title["日期缺失应保留"].summary is None
    assert by_title["日期缺失应保留"].published_at is None
    assert by_title["日期无法解析应保留"].published_at is None
    assert by_title["日期无法解析应保留"].summary == "hello world"
    assert by_title["边界起点应保留"].published_at == datetime(2026, 12, 22, 0, 0, tzinfo=SHANGHAI)
    assert by_title["边界终点应保留"].published_at == datetime(2026, 12, 22, 23, 59, 59, tzinfo=SHANGHAI)
    assert by_title["边界起点应保留"].source_name == "示例市场"
    assert by_title["独立新闻：航运指数回落"].source_name == "示例重复源"
    assert by_title["原子源独立条目"].source_name == "示例原子源"
    assert "边界" in result.output_path.read_text(encoding="utf-8")
    assert list((tmp_path / "runs").rglob("*.tmp")) == []


def test_new_york_window_uses_config_timezone(tmp_path, monkeypatch):
    _forbid_network(monkeypatch)
    xml = """<?xml version="1.0"?>
    <rss version="2.0"><channel><title>纽约时区</title>
      <item><title>纽约起点</title><link>https://example.com/ny/start</link>
        <pubDate>Tue, 22 Dec 2026 05:00:00 GMT</pubDate><description>留</description></item>
      <item><title>纽约起点之前</title><link>https://example.com/ny/before</link>
        <pubDate>Tue, 22 Dec 2026 04:59:59 GMT</pubDate><description>丢</description></item>
      <item><title>纽约终点</title><link>https://example.com/ny/end</link>
        <pubDate>Wed, 23 Dec 2026 04:59:59 GMT</pubDate><description>留</description></item>
      <item><title>纽约次日</title><link>https://example.com/ny/next</link>
        <pubDate>Wed, 23 Dec 2026 05:00:00 GMT</pubDate><description>丢</description></item>
    </channel></rss>
    """

    def fetch(url: str, *, timeout: float, user_agent: str) -> bytes:
        return xml.encode("utf-8")

    result = run_ingest(
        config_path=_config(
            tmp_path,
            feeds=["https://news.example/ny.xml"],
            timezone="America/New_York",
            max_attempts=1,
        ),
        run_on=RUN_ON,
        base_dir=tmp_path / "runs",
        fetcher=fetch,
        run_id=RUN_ID,
    )
    titles = [item.title for item in result.raw_items.items]
    assert titles == ["纽约起点", "纽约终点"]


def test_retry_then_success_and_timeout_does_not_fail_batch(tmp_path, monkeypatch, caplog):
    _forbid_network(monkeypatch)
    caplog.set_level(logging.WARNING, logger="ingest.rss_fetcher")
    sleeps: list[float] = []
    monkeypatch.setattr("ingest.rss_fetcher.time.sleep", lambda seconds: sleeps.append(seconds))
    state = {"good": 0}

    def fetch(url: str, *, timeout: float, user_agent: str) -> bytes:
        if url.endswith("slow.xml"):
            state["good"] += 1
            if state["good"] < 3:
                raise TimeoutError("timed out")
            return """<?xml version="1.0"?><rss version="2.0"><channel><title>重试源</title>
            <item><title>重试后成功</title><link>https://example.com/retry</link>
            <pubDate>Tue, 22 Dec 2026 08:00:00 +0800</pubDate></item></channel></rss>""".encode()
        raise TimeoutError("timed out")

    result = run_ingest(
        config_path=_config(
            tmp_path,
            feeds=["https://news.example/slow.xml", "https://news.example/down.xml"],
            max_attempts=3,
            backoff_seconds=0.5,
            timeout_seconds=9,
        ),
        run_on=RUN_ON,
        base_dir=tmp_path / "runs",
        fetcher=fetch,
        run_id=RUN_ID,
    )
    assert [item.title for item in result.raw_items.items] == ["重试后成功"]
    assert result.raw_items.items[0].summary is None
    assert [item.url for item in result.failed_feeds] == ["https://news.example/down.xml"]
    assert "timed out" in result.failed_feeds[0].error
    assert "https://news.example/down.xml" in caplog.text
    assert state["good"] == 3
    # 成功源两次失败之间各睡一次；失败源两次间隔，共 2 + 2 次。
    assert sleeps == [0.5, 0.5, 0.5, 0.5]


def test_feeds_are_fetched_concurrently():
    started = threading.Event()
    entered = []
    lock = threading.Lock()

    def fetch(url: str, *, timeout: float, user_agent: str) -> bytes:
        with lock:
            entered.append(url)
            if len(entered) >= 2:
                started.set()
        if not started.wait(2):
            raise AssertionError("两个源没有同时进入抓取")
        return """<?xml version="1.0"?><rss version="2.0"><channel><title>并发</title></channel></rss>""".encode()

    outcomes = fetch_feeds(
        ["https://news.example/one.xml", "https://news.example/two.xml"],
        fetcher=fetch,
        timeout=1,
        max_attempts=1,
        backoff_seconds=0,
        user_agent="ua",
        tz=SHANGHAI,
    )
    assert [item.url for item in outcomes] == [
        "https://news.example/one.xml",
        "https://news.example/two.xml",
    ]
    assert all(item.error is None for item in outcomes)


def test_urllib_fetcher_sends_user_agent_and_timeout(monkeypatch):
    seen = {}

    class Response:
        status = 200

        def read(self):
            return b"<rss/>"

        def getcode(self):
            return 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def urlopen(request, timeout=0):
        seen["timeout"] = timeout
        seen["ua"] = request.get_header("User-agent")
        return Response()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    body = urllib_fetcher("https://news.example/rss.xml", timeout=12, user_agent="TestUA/1.0")
    assert body == b"<rss/>"
    assert seen["ua"] == "TestUA/1.0"
    assert seen["timeout"] == 12


def test_urllib_fetcher_reports_http_404(monkeypatch):
    def urlopen(request, timeout=0):
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", hdrs=None, fp=None)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    with pytest.raises(FetchError, match="404"):
        urllib_fetcher("https://news.example/missing.xml", timeout=1, user_agent=DEFAULT_USER_AGENT)


def test_empty_window_writes_error_json_and_not_raw_items(tmp_path, monkeypatch):
    _forbid_network(monkeypatch)

    def fetch(url: str, *, timeout: float, user_agent: str) -> bytes:
        return """<?xml version="1.0"?><rss version="2.0"><channel><title>空窗</title>
        <item><title>今天的新闻</title><link>https://example.com/today</link>
        <pubDate>Wed, 23 Dec 2026 01:00:00 +0800</pubDate></item></channel></rss>""".encode()

    with pytest.raises(IngestError, match="没有可写入的条目"):
        run_ingest(
            config_path=_config(tmp_path, feeds=["https://news.example/today.xml"], max_attempts=1),
            run_on=RUN_ON,
            base_dir=tmp_path / "runs",
            fetcher=fetch,
            run_id=RUN_ID,
        )
    run_dir = tmp_path / "runs" / RUN_ON / RUN_ID
    assert not (run_dir / "raw_items.json").exists()
    error = (run_dir / "error.json").read_text(encoding="utf-8")
    assert RUN_ID in error
    assert "ingest" in error
    assert list(run_dir.glob("*.tmp")) == []


def test_invalid_contract_does_not_replace_existing_file(tmp_path):
    directory = tmp_path / "2026-12-23" / "rid"
    directory.mkdir(parents=True)
    target = directory / "raw_items.json"
    target.write_text("keep-me", encoding="utf-8")
    with pytest.raises(IngestError, match="RawItems"):
        write_raw_items(
            directory,
            {
                "run_id": "rid",
                "date": "2026-12-23",
                "timezone": "Asia/Shanghai",
                "items": [],
            },
        )
    assert target.read_text(encoding="utf-8") == "keep-me"
    assert list(directory.glob("*.tmp")) == []


def test_cli_success_and_failure_exit_codes(tmp_path, monkeypatch, capsys):
    _forbid_network(monkeypatch)
    monkeypatch.setattr("ingest.rss_fetcher.urllib_fetcher", _fixture_fetcher())
    config = _config(tmp_path, max_attempts=1, backoff_seconds=0)
    code = main(
        [
            "--config",
            str(config),
            "--date",
            RUN_ON,
            "--base-dir",
            str(tmp_path / "runs"),
        ]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert captured.out.strip().endswith("raw_items.json")
    assert "失败源 2 个" in captured.err
    assert RawItems.from_file(captured.out.strip()).date == RUN_ON

    bad = main(["--config", str(tmp_path / "missing.yaml"), "--date", "2026-12-23"])
    assert bad == 1
    assert "采集失败" in capsys.readouterr().err

    invalid_date = main(["--config", str(config), "--date", "2026/12/23", "--base-dir", str(tmp_path / "runs2")])
    assert invalid_date == 1
    assert "YYYY-MM-DD" in capsys.readouterr().err


def test_cli_all_sources_failed_is_nonzero(tmp_path, monkeypatch, capsys):
    _forbid_network(monkeypatch)

    def fetch(url: str, *, timeout: float, user_agent: str) -> bytes:
        raise FetchError(f"HTTP 404 for {url}: Not Found")

    monkeypatch.setattr("ingest.rss_fetcher.urllib_fetcher", fetch)
    # main() 不接收 fetcher，这里改掉默认实现，确认入口本身也不会吞掉整批失败。
    config = _config(tmp_path, feeds=["https://news.example/only.xml"], max_attempts=1)
    code = main(["--config", str(config), "--date", RUN_ON, "--base-dir", str(tmp_path / "runs")])
    assert code == 1
    assert "采集失败" in capsys.readouterr().err
