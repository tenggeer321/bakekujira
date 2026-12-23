"""多源 RSS/Atom 抓取：并发、超时重试、日期窗口、失败隔离。

产出 ``runs/<date>/<run_id>/raw_items.json``，结构使用 ``common.contracts.RawItems``。
热门评论没有约定来源，本模块不采集评论。
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import socket
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, datetime, time as dt_time, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from common.contracts import RawItems
from common.paths import generate_run_id, run_date, run_dir, write_error

from .dedup import dedupe_items, normalize_url

logger = logging.getLogger("ingest.rss_fetcher")

#: 请求使用的默认 User-Agent。调用 ``run_ingest(user_agent=...)`` 可覆盖。
DEFAULT_USER_AGENT = "finance-news-channel/0.1 rss-ingest"

_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_SCRIPT_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

Fetcher = Callable[..., bytes]


class FetchError(Exception):
    """单次 HTTP 抓取失败（状态码、超时或网络错误）。"""


class FeedParseError(Exception):
    """单个源的 XML 无法解析，或根节点不是 RSS/Atom。"""


class IngestError(Exception):
    """整批采集无法写出合法的 raw_items.json。"""

    def __init__(self, message: str, *, failed_feeds: list[FeedFailure] | None = None) -> None:
        super().__init__(message)
        self.failed_feeds = list(failed_feeds or [])


@dataclass(frozen=True)
class FeedFailure:
    """一个被跳过的源。``error`` 含异常类型和消息。"""

    url: str
    error: str


@dataclass
class ParsedEntry:
    title: str
    url: str
    source_name: str
    published_at: datetime | None
    summary: str | None
    date_raw: str | None


@dataclass
class FeedOutcome:
    url: str
    entries: list[ParsedEntry] = field(default_factory=list)
    error: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class IngestResult:
    raw_items: RawItems
    output_path: Path
    failed_feeds: list[FeedFailure]
    warnings: list[str]


def urllib_fetcher(url: str, *, timeout: float, user_agent: str) -> bytes:
    """用标准库 urllib 抓取。超时和 User-Agent 由调用方传入。"""
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", None) or response.getcode()
            if status >= 400:
                raise FetchError(f"HTTP {status} for {url}")
            body = response.read()
    except FetchError:
        raise
    except urllib.error.HTTPError as exc:
        # 404 等状态在 urllib 里是异常，转成带 URL 的 FetchError，由重试层决定是否放弃该源。
        raise FetchError(f"HTTP {exc.code} for {url}: {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise FetchError(f"请求失败 {url}: {exc.reason}") from exc
    except (TimeoutError, socket.timeout) as exc:
        raise FetchError(f"请求超时 {url}: {exc}") from exc
    if not isinstance(body, bytes):
        raise FetchError(f"响应体不是字节串：{url}")
    return body


def clean_text(raw: str | None) -> str | None:
    """去 HTML 标签、解码实体、合并空白。没有可用文本时返回 None，不编造内容。"""
    if raw is None:
        return None
    text = _COMMENT_RE.sub(" ", raw)
    text = _SCRIPT_RE.sub(" ", text)
    text = html.unescape(text)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _WS_RE.sub(" ", text).strip()
    return text or None


def parse_published_at(value: str | None, tz: ZoneInfo) -> datetime | None:
    """解析 RFC 2822 或 ISO 8601。失败返回 None，不抛异常。

    没有时区的值按 ``tz`` 的墙上时间理解，不默认成 UTC。
    """
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    parsed = _parse_datetime(text)
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=tz)
    return parsed


def _parse_datetime(text: str) -> datetime | None:
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError, OverflowError):
        parsed = None
    if parsed is not None:
        return parsed
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        return datetime.fromisoformat(candidate)
    except ValueError:
        return None


def previous_day_window(run_on: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """运行日的前一自然日，闭区间 [00:00:00, 23:59:59.999999]（``tz``）。"""
    previous = run_on - timedelta(days=1)
    start = datetime.combine(previous, dt_time.min, tzinfo=tz)
    # time.max 是 23:59:59.999999，因此 23:59 这一分钟和当天最后一微秒都包含在内。
    end = datetime.combine(previous, dt_time.max, tzinfo=tz)
    return start, end


def published_in_window(published: datetime, run_on: date, tz: ZoneInfo) -> bool:
    """发布时刻换算到 ``tz`` 后，是否落在前一天的闭区间内。"""
    if published.tzinfo is None:
        published = published.replace(tzinfo=tz)
    start, end = previous_day_window(run_on, tz)
    local = published.astimezone(tz)
    return start <= local <= end


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def _element_inner(element: ET.Element) -> str:
    """拼回元素内部文本。嵌套标签保留成标记，交给 ``clean_text`` 清洗。"""
    chunks: list[str] = []
    if element.text:
        chunks.append(element.text)
    for child in list(element):
        chunks.append(ET.tostring(child, encoding="unicode"))
        if child.tail:
            chunks.append(child.tail)
    return "".join(chunks)


def _first_text(parent: ET.Element, names: tuple[str, ...]) -> str | None:
    """按 ``names`` 的优先级取第一个非空子元素，而不是按文档顺序。"""
    for name in names:
        for child in list(parent):
            if _local_name(child.tag).lower() != name.lower():
                continue
            text = _element_inner(child).strip()
            if text:
                return text
    return None


def _entry_url(entry: ET.Element) -> str | None:
    links: list[tuple[str, str]] = []
    for child in list(entry):
        if _local_name(child.tag).lower() != "link":
            continue
        href = (child.get("href") or "").strip() or _element_inner(child).strip()
        rel = (child.get("rel") or "").strip().lower()
        if href:
            links.append((rel, href))
    for rel, href in links:
        if rel in ("", "alternate"):
            return href
    if links:
        return links[0][1]
    for child in list(entry):
        if _local_name(child.tag).lower() != "guid":
            continue
        permalink = (child.get("isPermaLink") or "true").strip().lower()
        text = _element_inner(child).strip()
        # guid 只有在它本身是永久链接时才借用，不拿普通 id 冒充 URL。
        if permalink != "false" and text.startswith(("http://", "https://")):
            return text
    return None


def _summary_text(entry: ET.Element) -> str | None:
    """先取 description/summary，没有再用正文。标题不会被当成摘要。"""
    for name in ("description", "summary"):
        cleaned = clean_text(_first_text(entry, (name,)))
        if cleaned:
            return cleaned
    for name in ("encoded", "content"):
        cleaned = clean_text(_first_text(entry, (name,)))
        if cleaned:
            return cleaned
    return None


def _is_http_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _source_fallback(feed_url: str) -> str:
    return urlparse(feed_url).hostname or feed_url


def parse_feed(payload: bytes | str, *, feed_url: str, tz: ZoneInfo) -> tuple[list[ParsedEntry], list[str]]:
    """解析一个 RSS 2.0 或 Atom 文档。XML 损坏时抛 ``FeedParseError``。"""
    data = payload.encode("utf-8") if isinstance(payload, str) else payload
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise FeedParseError(f"无法解析 RSS/Atom {feed_url}: {exc}") from exc

    root_name = _local_name(root.tag).lower()
    if root_name == "rss":
        channel = next((child for child in list(root) if _local_name(child.tag).lower() == "channel"), None)
        if channel is None:
            raise FeedParseError(f"RSS 缺少 channel：{feed_url}")
        container = channel
        entry_name = "item"
    elif root_name == "feed":
        container = root
        entry_name = "entry"
    else:
        raise FeedParseError(f"不支持的 feed 根节点 {root.tag!r}：{feed_url}")

    feed_source = clean_text(_first_text(container, ("title",))) or _source_fallback(feed_url)
    warnings: list[str] = []
    entries: list[ParsedEntry] = []
    for child in list(container):
        if _local_name(child.tag).lower() != entry_name:
            continue
        try:
            parsed = _parse_entry(child, feed_url=feed_url, feed_source=feed_source, tz=tz, warnings=warnings)
        except Exception as exc:
            # 单条坏数据只跳过这一条，不让整个源失败。
            message = f"跳过无法解析的条目 feed={feed_url} error={type(exc).__name__}: {exc}"
            logger.warning(message)
            warnings.append(message)
            continue
        if parsed is not None:
            entries.append(parsed)
    return entries, warnings


def _parse_entry(
    entry: ET.Element,
    *,
    feed_url: str,
    feed_source: str,
    tz: ZoneInfo,
    warnings: list[str],
) -> ParsedEntry | None:
    title = clean_text(_first_text(entry, ("title",)))
    raw_url = _entry_url(entry)
    if not title or not raw_url:
        message = f"跳过缺少标题或链接的条目 feed={feed_url} title={title!r} url={raw_url!r}"
        logger.warning(message)
        warnings.append(message)
        return None
    absolute = urljoin(feed_url, raw_url.strip())
    if not _is_http_url(absolute):
        message = f"跳过非 http(s) 链接 feed={feed_url} url={raw_url!r}"
        logger.warning(message)
        warnings.append(message)
        return None
    item_source = clean_text(_first_text(entry, ("source",)))
    date_raw = _first_text(entry, ("pubDate", "published", "date", "updated"))
    return ParsedEntry(
        title=title,
        url=absolute,
        source_name=item_source or feed_source,
        published_at=parse_published_at(date_raw, tz),
        summary=_summary_text(entry),
        date_raw=date_raw,
    )


def _format_error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def fetch_feed(
    url: str,
    *,
    fetcher: Fetcher,
    timeout: float,
    max_attempts: int,
    backoff_seconds: float,
    user_agent: str,
    tz: ZoneInfo,
) -> FeedOutcome:
    """抓取并解析一个源。重试耗尽后返回错误，不向批级抛出。"""
    if max_attempts < 1:
        raise IngestError(f"retry.max_attempts 必须 >= 1，当前为 {max_attempts}")
    last_error = "未知错误"
    for attempt in range(1, max_attempts + 1):
        try:
            body = fetcher(url, timeout=timeout, user_agent=user_agent)
            entries, warnings = parse_feed(body, feed_url=url, tz=tz)
            logger.info("抓取完成 feed=%s entries=%s", url, len(entries))
            return FeedOutcome(url=url, entries=entries, warnings=warnings)
        except Exception as exc:
            last_error = _format_error(exc)
            logger.warning(
                "抓取失败 feed=%s attempt=%s/%s error=%s",
                url,
                attempt,
                max_attempts,
                last_error,
            )
            if attempt < max_attempts and backoff_seconds > 0:
                time.sleep(backoff_seconds)
    # 重试耗尽：记下源 URL 和异常，跳过该源，其它源继续。
    logger.error("跳过失败源 feed=%s error=%s", url, last_error)
    return FeedOutcome(url=url, error=last_error)


def fetch_feeds(
    urls: Sequence[str],
    *,
    fetcher: Fetcher,
    timeout: float,
    max_attempts: int,
    backoff_seconds: float,
    user_agent: str,
    tz: ZoneInfo,
) -> list[FeedOutcome]:
    """按配置顺序并发抓取。返回值的顺序与 ``urls`` 一致，便于稳定去重。"""
    if not urls:
        return []
    outcomes: list[FeedOutcome | None] = [None] * len(urls)
    with ThreadPoolExecutor(max_workers=len(urls), thread_name_prefix="rss") as pool:
        future_map = {
            pool.submit(
                fetch_feed,
                url,
                fetcher=fetcher,
                timeout=timeout,
                max_attempts=max_attempts,
                backoff_seconds=backoff_seconds,
                user_agent=user_agent,
                tz=tz,
            ): index
            for index, url in enumerate(urls)
        }
        for future in as_completed(future_map):
            index = future_map[future]
            url = urls[index]
            try:
                outcomes[index] = future.result()
            except Exception as exc:
                # fetch_feed 已捕获异常；这里再兜住线程池意外抛出，避免整批失败。
                message = _format_error(exc)
                logger.error("跳过失败源 feed=%s error=%s", url, message)
                outcomes[index] = FeedOutcome(url=url, error=message)
    return [item for item in outcomes if item is not None]


def select_entries(
    outcomes: Sequence[FeedOutcome],
    *,
    run_on: date,
    tz: ZoneInfo,
) -> tuple[list[dict[str, Any]], list[str]]:
    """留下前一天窗口内的条目。日期缺失或无法解析的条目保留，``published_at`` 为 None。"""
    selected: list[dict[str, Any]] = []
    warnings: list[str] = []
    for outcome in outcomes:
        warnings.extend(outcome.warnings)
        if outcome.error:
            continue
        for entry in outcome.entries:
            if entry.published_at is None:
                # 缺失和无法解析都保留，只记 warning，不静默丢弃。
                reason = "缺失" if not entry.date_raw else "无法解析"
                message = (
                    f"发布日期{reason}，保留条目且 published_at=None "
                    f"feed={outcome.url} title={entry.title!r} raw={entry.date_raw!r}"
                )
                logger.warning(message)
                warnings.append(message)
                published = None
            elif not published_in_window(entry.published_at, run_on, tz):
                # 窗口外丢弃是过滤，不是源失败。
                logger.info(
                    "丢弃窗口外条目 feed=%s title=%s published_at=%s",
                    outcome.url,
                    entry.title,
                    entry.published_at.isoformat(),
                )
                continue
            else:
                published = entry.published_at
            selected.append(
                {
                    "title": entry.title,
                    "url": normalize_url(entry.url),
                    "source_name": entry.source_name,
                    "published_at": published,
                    "summary": entry.summary,
                }
            )
    return selected, warnings


def coerce_run_date(value: date | str) -> str:
    """把 --date 收成 YYYY-MM-DD。非法值直接报错。"""
    if isinstance(value, datetime):
        raise IngestError(f"--date 必须是 YYYY-MM-DD，当前为 {value!r}")
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not _DATE_RE.fullmatch(text):
        raise IngestError(f"--date 必须是 YYYY-MM-DD，当前为 {value!r}")
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise IngestError(f"--date 不是合法日期：{value!r}") from exc
    return text


def atomic_write_text(path: Path, text: str) -> None:
    """写到同目录临时文件，再原子替换，避免读到半截 JSON。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def write_raw_items(directory: Path, payload: RawItems | dict[str, Any]) -> Path:
    """校验 RawItems 后再落盘。不合规则不替换已有文件。"""
    data = payload.to_dict() if isinstance(payload, RawItems) else payload
    try:
        checked = RawItems.model_validate(data)
    except ValidationError as exc:
        raise IngestError(f"raw_items.json 不符合 RawItems 契约，拒绝写入：{exc}") from exc
    text = json.dumps(checked.to_dict(), ensure_ascii=False, indent=2) + "\n"
    target = Path(directory) / "raw_items.json"
    atomic_write_text(target, text)
    return target


def _failed_feeds(outcomes: Sequence[FeedOutcome]) -> list[FeedFailure]:
    return [FeedFailure(item.url, item.error) for item in outcomes if item.error]


def _log_failures(failed: Sequence[FeedFailure]) -> None:
    if not failed:
        return
    logger.error("失败源清单：%s", "; ".join(f"{item.url} ({item.error})" for item in failed))


def run_ingest(
    *,
    config_path: str | Path | None = None,
    config: Any | None = None,
    run_on: date | str | None = None,
    now: datetime | None = None,
    base_dir: str | Path | None = None,
    fetcher: Fetcher | None = None,
    user_agent: str | None = None,
    run_id: str | None = None,
) -> IngestResult:
    """抓取配置里的全部 RSS，去重后写入 ``paths.run_dir() / raw_items.json``。

    ``run_on`` 是运行日期（目录日期）。保留的是该日的前一天。未传时用配置时区的今天。
    """
    app_config = config if config is not None else _load_app_config(config_path)
    tz = ZoneInfo(app_config.timezone)
    directory_date = coerce_run_date(run_on) if run_on is not None else run_date(now, tzname=app_config.timezone)
    resolved_run_id = run_id or generate_run_id(now)
    directory = run_dir(resolved_run_id, directory_date, base_dir, create=True)
    run_day = date.fromisoformat(directory_date)
    fetch = fetcher or urllib_fetcher
    ua = user_agent or DEFAULT_USER_AGENT

    outcomes = fetch_feeds(
        list(app_config.rss.feeds),
        fetcher=fetch,
        timeout=float(app_config.timeout_seconds),
        max_attempts=int(app_config.retry.max_attempts),
        backoff_seconds=float(app_config.retry.backoff_seconds),
        user_agent=ua,
        tz=tz,
    )
    failed = _failed_feeds(outcomes)
    _log_failures(failed)
    try:
        selected, warnings = select_entries(outcomes, run_on=run_day, tz=tz)
        deduped = dedupe_items(selected)
        if not deduped:
            detail = "; ".join(f"{item.url} ({item.error})" for item in failed) or "无失败源，条目都在窗口外或被去重"
            raise IngestError(f"没有可写入的条目（窗口内为空或全部去重）。失败源：{detail}", failed_feeds=failed)
        raw = RawItems.model_validate(
            {
                "run_id": resolved_run_id,
                "date": directory_date,
                "timezone": app_config.timezone,
                "items": deduped,
            }
        )
        # JSON 里的 run_id、date 必须和 runs/<date>/<run_id>/ 这两级目录一致。
        if raw.run_id != directory.name or raw.date != directory.parent.name:
            raise IngestError(
                f"run_id/date 与目录不一致：json=({raw.run_id}, {raw.date}) "
                f"dir=({directory.name}, {directory.parent.name})"
            )
        path = write_raw_items(directory, raw)
    except ValidationError as exc:
        message = f"raw_items.json 不符合 RawItems 契约，拒绝写入：{exc}"
        write_error(directory, resolved_run_id, "ingest", message)
        raise IngestError(message, failed_feeds=failed) from exc
    except IngestError as exc:
        if not exc.failed_feeds:
            exc.failed_feeds = failed
        write_error(directory, resolved_run_id, "ingest", str(exc))
        raise
    return IngestResult(raw_items=raw, output_path=path, failed_feeds=failed, warnings=warnings)


def _load_app_config(config_path: str | Path | None) -> Any:
    from common.config import load_config

    return load_config(config_path)


__all__ = [
    "DEFAULT_USER_AGENT",
    "FeedFailure",
    "FeedParseError",
    "FetchError",
    "IngestError",
    "IngestResult",
    "atomic_write_text",
    "clean_text",
    "coerce_run_date",
    "fetch_feed",
    "fetch_feeds",
    "parse_feed",
    "parse_published_at",
    "previous_day_window",
    "published_in_window",
    "run_ingest",
    "select_entries",
    "urllib_fetcher",
    "write_raw_items",
]
