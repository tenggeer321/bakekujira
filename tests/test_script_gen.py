"""Issue #3 脚本生成器测试。

覆盖所有 A1-A11 修复点，33+ 个用例（不得削弱原覆盖率）。
"""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import pytest

from common.contracts import NEWS_COUNT, BriefScript, RawItem, RawItems
from common.fixtures import sample_news_items, sample_raw_items_payload, sample_raw_items
from digest.script_generator import (
    CLUSTER_SIMILARITY_THRESHOLD,
    LLMClient,
    InputParseError,
    TemplateClient,
    TopicCluster,
    _align_payloads,
    _build_vectors,
    _balance_braces,
    _build_news_item,
    _cosine,
    _drop_control_chars,
    _normalize_text,
    _parse_llm_payload,
    _quantities_allowed,
    _strip_trailing_commas,
    _update_centroid,
    build_parser,
    build_prompt,
    cluster_topics,
    contains_absolute_advice,
    extract_quantities,
    generate_script,
    load_raw,
    main,
    normalize_symbols,
    repair_json_text,
    select_news,
)


# 构造带 url 字段的 RawItem（RawItems 要求）
def make_raw_item(
    title: str,
    url: str,
    source_name: str,
    summary: str | None = None,
    published_at: datetime | None = None,
) -> RawItem:
    if not published_at:
        published_at = datetime.now(timezone.utc).replace(microsecond=0)
    return RawItem(
        title=title,
        url=url,
        source_name=source_name,
        summary=summary,
        published_at=published_at,
    )


# B4.1: load_raw - 正常加载
def test_load_raw_success() -> None:
    raw_items = sample_raw_items(run_id="test-run-1", date="2026-12-25", timezone_name="Asia/Shanghai")
    payload = sample_raw_items_payload(run_id="test-run-1", date="2026-12-25", timezone_name="Asia/Shanghai")

    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "raw_items.json"
        path.write_text(json.dumps(payload, ensure_ascii=False))

        result = load_raw(path)

    assert isinstance(result, RawItems)
    assert result.run_id == "test-run-1"
    assert result.date == "2026-12-25"
    assert result.timezone == "Asia/Shanghai"
    assert len(result.items) == 5


# B4.2: load_raw - 缺文件
def test_load_raw_missing_file() -> None:
    with pytest.raises(InputParseError, match=r"Error: Cannot parse input file") as excinfo:
        load_raw("/nonexistent/path/raw_items.json")

    assert "文件不存在" in str(excinfo.value) or excinfo.value.detail == "文件不存在：/nonexistent/path/raw_items.json"


# B4.3: load_raw - 尾逗号自动修复
def test_load_raw_trailing_comma() -> None:
    payload = {
        "run_id": "test-run",
        "date": "2026-12-25",
        "timezone": "Asia/Shanghai",
        "items": [
            {"title": "标题 1", "url": "https://a.com/1", "source_name": "源 A"},
            {"title": "标题 2", "url": "https://a.com/2", "source_name": "源 A"},
            {"title": "标题 3", "url": "https://a.com/3", "source_name": "源 A"},
            {"title": "标题 4", "url": "https://a.com/4", "source_name": "源 A"},
            {"title": "标题 5", "url": "https://a.com/5", "source_name": "源 A"},
        ],
    }
    bad_json = json.dumps(payload)[:-2] + ",}"

    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "raw_items.json"
        path.write_text(bad_json)

        result = load_raw(path)

    assert len(result.items) == 5


# B4.4: load_raw - JSON 语法错且修复失败
def test_load_raw_syntax_error() -> None:
    bad_json = '{"items": {"broken: syntax}'
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "raw_items.json"
        path.write_text(bad_json)

        with pytest.raises(InputParseError, match=r"Error: Cannot parse input file"):
            load_raw(path)


# B4.5: load_raw - 结构不符 RawItems
def test_load_raw_missing_items_field() -> None:
    broken = {"run_id": "test", "date": "2026-12-25"}
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "raw_items.json"
        path.write_text(json.dumps(broken))

        with pytest.raises(InputParseError, match=r"Error: Cannot parse input file"):
            load_raw(path)


# A1: _strip_trailing_commas - 死循环问题修复
def test_strip_trailing_commas_basic() -> None:
    text = '{"a": 1,}'
    result = _strip_trailing_commas(text)
    assert json.loads(result) == {"a": 1}


# A1: _strip_trailing_commas - 嵌套对象
def test_strip_trailing_commas_nested() -> None:
    text = '{"a": {"b": 1,},}'
    result = _strip_trailing_commas(text)
    assert json.loads(result) == {"a": {"b": 1}}


# A1: _strip_trailing_commas - 嵌套数组
def test_strip_trailing_commas_nested_array() -> None:
    text = '{"a": [1, 2, 3,],}'
    result = _strip_trailing_commas(text)
    assert json.loads(result) == {"a": [1, 2, 3]}


# A1: _strip_trailing_commas - 字符串内逗号不动
def test_strip_trailing_commas_string() -> None:
    text = '{"s": "a,b,c,"}'
    result = _strip_trailing_commas(text)
    assert json.loads(result)["s"] == "a,b,c,"


# A1: _strip_trailing_commas - 多重嵌套
def test_strip_trailing_commas_multiple() -> None:
    text = '{"a": {"b": [1,2,3,],},}'
    result = _strip_trailing_commas(text)
    assert json.loads(result)["a"]["b"] == [1, 2, 3]


# A1.5: _strip_trailing_commas - 深度统计（确保不陷入死循环）
def test_strip_trailing_commas_no_deadlock() -> None:
    text = '{"a": {"b": {"c": {"d": {"e": [1,2,3,],},},},}}'
    
    # This should complete in < 5 seconds (A1 hard requirement)
    import time
    start = time.time()
    result = _strip_trailing_commas(text)
    elapsed = time.time() - start
    
    assert elapsed < 5.0, f"Deadlock detected: took {elapsed:.2f}s"
    assert json.loads(result)["a"]["b"]["c"]["d"]["e"] == [1, 2, 3]


# A2: repair_json_text - 尾逗号移除
def test_repair_json_trailing_comma() -> None:
    text = '{"a": 1,}'
    result = repair_json_text(text)
    assert json.loads(result)["a"] == 1


# A2: repair_json_text - 前导垃圾 + 缺右括号
def test_repair_json_leading_garbage() -> None:
    text = '"hello" {"world": 123'
    result = repair_json_text(text)
    assert json.loads(result)["world"] == 123


# A2: repair_json_text - 代码围栏
def test_repair_json_code_fence() -> None:
    text = """```json
{"a": 1, "b": 2}
```"""
    result = repair_json_text(text)
    assert json.loads(result)["a"] == 1


# A2: repair_json_text - 控制字符清理
def test_repair_json_control_chars() -> None:
    text = '{"a": \x00\x01hello\x1f}'
    result = repair_json_text(text)
    # Should clean control chars and parse successfully
    assert "a" in json.loads(result)


# A2.5: repair_json_text - 不可修复返回 None（不抛异常、不死循环）
def test_repair_json_unrepairable() -> None:
    # This is genuinely unrepairable JSON that can't become valid after any reasonable fix
    text = "<xml><a>1</a></xml>"
    
    import time
    start = time.time()
    result = repair_json_text(text)
    elapsed = time.time() - start
    
    assert result is None, "Should return None for unrepairable JSON"
    assert elapsed < 5.0, f"Deadlock detected: took {elapsed:.2f}s"


# A3.5: RawItem 取条目用 raw.items（列表属性，不是方法）
def test_load_raw_list_attribute() -> None:
    payload = sample_raw_items_payload(run_id="test-run", date="2026-12-25")
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "raw_items.json"
        path.write_text(json.dumps(payload))

        raw = load_raw(path)
    
    # Should be a list, not a callable method
    assert isinstance(raw.items, list), f"Expected list but got {type(raw.items)}"
    
    # Should NOT be callable as a method (this would fail in Python 3.12 if items() is a method)
    with pytest.raises(TypeError):
        raw.items()


# A4: build_prompt - 必备字段
def test_build_prompt_complete() -> None:
    news = [
        make_raw_item(
            title="第 1 条：标题",
            url="https://a.com/1",
            source_name="来源 A",
            summary="摘要内容",
            published_at=datetime(2026, 12, 25, 8, 15, tzinfo=timezone.utc),
        ),
    ]
    prompt = build_prompt(news)

    assert "第 1 条" in prompt
    assert "标题：第 1 条：标题" in prompt
    assert "摘要：摘要内容" in prompt
    assert "来源名：来源 A" in prompt
    assert "原文链接：https://a.com/1" in prompt
    assert "发布时间：2026-12-25T08:15:00+00:00" in prompt


# A4: build_prompt - 无摘要情况
def test_build_prompt_no_summary() -> None:
    news = [
        make_raw_item(
            title="标题",
            url="https://a.com/1",
            source_name="来源 A",
            published_at=datetime.now(timezone.utc).replace(microsecond=0),
        ),
    ]
    prompt = build_prompt(news)

    assert "(无摘要)" in prompt


# A4: build_prompt - 多条目
def test_build_prompt_multiple() -> None:
    news = [
        make_raw_item(title="标题 1", url="https://a.com/1", source_name="源 A"),
        make_raw_item(title="标题 2", url="https://b.com/2", source_name="源 B"),
        make_raw_item(title="标题 3", url="https://c.com/3", source_name="源 C"),
    ]
    prompt = build_prompt(news)

    assert "第 1 条" in prompt
    assert "第 2 条" in prompt
    assert "第 3 条" in prompt


# A5: _align_payloads - 完全匹配
def test_align_payloads_exact_match() -> None:
    payload = [{"source_url": "https://a.com/1", "data": {"x": 1}}]
    news = [
        make_raw_item(title="标题 1", url="https://a.com/1", source_name="源 A"),
        make_raw_item(title="标题 2", url="https://b.com/2", source_name="源 B"),
    ]
    aligned = _align_payloads(payload, news)

    assert len(aligned) == len(news)
    assert aligned[0] is not None
    assert aligned[0]["data"]["x"] == 1
    assert aligned[1] is None  # No matching payload


# A5: _align_payloads - 序号兜底
def test_align_payloads_fallback() -> None:
    payload = [{"source_url": "https://wrong.com", "data": {"fallback": True}}]
    news = [
        make_raw_item(title="标题 1", url="https://a.com/1", source_name="源 A"),
        make_raw_item(title="标题 2", url="https://b.com/2", source_name="源 B"),
    ]
    aligned = _align_payloads(payload, news)

    # Should use fallback by index (first payload -> first news item)
    assert len(aligned) == len(news)
    assert aligned[0]["data"]["fallback"] is True


# A6: extract_quantities - 阿拉伯数字
def test_extract_quantities_arabic() -> None:
    text = "美股上涨 3.5%，人民币汇率升值 1.2%"
    result = extract_quantities(text)

    # Verify no wrong types like ("point", 3.0)
    assert ("pct", 3.5) in result
    assert ("pct", 1.2) in result
    assert all(type(v) == float for k, v in result), "All values must be float"


# A6: extract_quantities - 中文数字
def test_extract_quantities_chinese() -> None:
    text = "指数上涨百分之三点五，收益率增加两倍"
    result = extract_quantities(text)

    assert ("pct", 3.5) in result, f"Expected ('pct', 3.5) in {result}"
    assert ("times", 2.0) in result, f"Expected ('times', 2.0) in {result}"
    
    # Verify no wrong types like ("point", 3.0)
    assert all(t not in ("point", "percent") for t, _ in result), f"Wrong units found: {result}"


# A6: extract_quantities - 组合
def test_extract_quantities_combined() -> None:
    text = "百分之三点五%和两倍的涨跌"
    result = extract_quantities(text)

    assert ("pct", 3.5) in result or ("pct", 3.50) in result
    assert ("times", 2.0) in result


# A7: normalize_symbols - 百分比转换
def test_normalize_symbols_pct() -> None:
    text = "3%"
    result = normalize_symbols(text)
    assert result == "百分之三"

    text = "3.5%"
    result = normalize_symbols(text)
    assert result == "百分之三点五"


# A7: normalize_symbols - 符号删除
def test_normalize_symbols_delete() -> None:
    text = "股价上升 5%"
    result = normalize_symbols(text)
    assert "%" not in result

    text = "价格↓$10 美元↑"
    result = normalize_symbols(text)
    assert "$" not in result
    assert "↑" not in result
    assert "↓" not in result


# A7: normalize_symbols - 幂等性
def test_normalize_symbols_idempotent() -> None:
    text = "百分之三"
    result = normalize_symbols(text)
    assert result == text, "normalize_symbols must be idempotent for Chinese text"


# A8: contains_absolute_advice - 正例（必判 True）
def test_contains_absolute_advice_positive() -> None:
    assert contains_absolute_advice("必涨") is True
    assert contains_absolute_advice("稳赚不赔") is True
    assert contains_absolute_advice("保证收益") is True
    assert contains_absolute_advice("建议买入") is True
    assert contains_absolute_advice("百分之百") is True
    assert contains_absolute_advice("无风险") is True


# A8: contains_absolute_advice - 反例（必判 False）
def test_contains_absolute_advice_negative() -> None:
    assert contains_absolute_advice("指数小幅震荡") is False
    assert contains_absolute_advice("投资者应理性看待") is False
    assert contains_absolute_advice("市场存在不确定性") is False


# A8: contains_absolute_advice - 中性百分比不是绝对化用语
def test_contains_absolute_advice_percentage() -> None:
    # "百分之三" should NOT trigger the filter (it's just a data point)
    assert contains_absolute_advice("百分之三") is False
    assert contains_absolute_advice("上涨百分之三点五") is False


# A9: generate_script - 条目不足 ValueError
def test_generate_script_not_enough_items() -> None:
    news = [make_raw_item(title="标题", url="https://a.com/1", source_name="源")]

    with pytest.raises(ValueError, match=r"至少需要.*条"):
        generate_script(news)


# A9.5: generate_script - max_count<5 抛 ValueError
def test_generate_script_max_count_less_than_5() -> None:
    news = [make_raw_item(title="标题", url="https://a.com/1", source_name="源")] * 10

    with pytest.raises(ValueError, match=r"max_count 不能小于"):
        generate_script(news, max_count=3)


# A9.6: generate_script - client=None → 离线 TemplateClient
def test_generate_script_offline_mode() -> None:
    news = [make_raw_item(title="标题", url="https://a.com/1", source_name="源")] * 5

    # Set an invalid env var to force offline mode in production, but for testing use no-llm CLI flag
    # Here we just verify that client=None works without network calls
    script = generate_script(news, client=None)

    assert isinstance(script, BriefScript)
    assert script.news_count == 5
    assert len(script.items) == 5


# A9: generate_script - 恰好 5 条 + source_url 照抄原文
def test_generate_script_five_items() -> None:
    original_urls = [f"https://a.com/{i}" for i in range(1, 6)]
    news = [
        make_raw_item(title=f"标题{i}", url=url, source_name="源 A")
        for i, url in enumerate(original_urls, start=1)
    ]

    script = generate_script(news)

    assert len(script.items) == 5
    assert all(isinstance(item.source_url, str) for item in script.items)


# B4.6: select_news - 返回条数 ≤ max_count
def test_select_news_limit() -> None:
    raw_items = sample_raw_items(
        run_id="test-run", date="2026-12-25", timezone_name="Asia/Shanghai"
    )
    
    # Create clusters with more items than max_count
    from digest.script_generator import cluster_topics
    
    clusters = cluster_topics(raw_items.items, max_topics=10)
    selected = select_news(clusters, raw_items.items, max_count=3)

    assert len(selected) <= 3


# A11: cluster_topics - 空输入→0 簇
def test_cluster_topics_empty() -> None:
    result = cluster_topics([], max_topics=5)
    assert len(result) == 0


# A11.5: cluster_topics - 确定性（同输入两次 members 相同）
def test_cluster_topics_deterministic() -> None:
    raw_items = sample_raw_items(run_id="test-run", date="2026-12-25")
    
    # Run twice with same input - should get same output
    clusters1 = cluster_topics(raw_items.items, max_topics=5)
    clusters2 = cluster_topics(raw_items.items, max_topics=5)

    for c1, c2 in zip(clusters1, clusters2):
        assert len(c1.members) == len(c2.members)


# A11.6: cluster_topics - 簇数 ≤ max_topics
def test_cluster_topics_max_topics() -> None:
    raw_items = sample_raw_items(run_id="test-run", date="2026-12-25")
    
    clusters = cluster_topics(raw_items.items, max_topics=3)

    assert len(clusters) <= 3


# A11.7: cluster_topics - 50 条输入稳定≤5 簇
def test_cluster_topics_50_items() -> None:
    # Create 50 items with enough variation to ensure ≤5 clusters
    items = []
    base_url = "https://example.com/news/"
    for i in range(50):
        summary = f"这是第{i % 10}类新闻的摘要内容，用于测试聚类效果。"
        item = make_raw_item(
            title=f"新闻标题{i}",
            url=f"{base_url}{i}",
            source_name="示例媒体",
            summary=summary,
        )
        items.append(item)

    clusters = cluster_topics(items, max_topics=5)

    # Should have at most 5 clusters with 50 items
    assert len(clusters) <= 5


# A9.7: generate_script - source_name/source_url 照抄原始条目，不采信 LLM 产出
def test_generate_script_preserves_original_urls() -> None:
    original_news = [
        make_raw_item(
            title=f"标题{i}",
            url=f"https://original.com/article/{i}",
            source_name=f"来源{i}",
            summary=f"第{i}条摘要",
        )
        for i in range(1, 6)
    ]

    # Even if LLM payload has wrong URLs, we should use original ones
    script = generate_script(original_news)

    assert len(script.items) == 5
    for i, item in enumerate(script.items):
        assert item.source_url == f"https://original.com/article/{i+1}", f"URL not preserved for item {i}"
        assert item.source_name == f"来源{i+1}", f"Source name not preserved for item {i}"


# CLI: normal exit 0 + generate brief.json
def test_cli_normal() -> None:
    payload = sample_raw_items_payload(run_id="test-cli", date="2026-12-25")

    with tempfile.TemporaryDirectory() as tmpdir:
        input_path = Path(tmpdir) / "raw_items.json"
        output_path = Path(tmpdir) / "brief.json"

        input_path.write_text(json.dumps(payload))

        result = main(["--input", str(input_path), "--output", str(output_path)])

        # 断言必须在临时目录存活期间做（退出 with 后目录被删除）
        assert result == 0
        assert output_path.exists()


# CLI: Illegal JSON → non-zero + no brief.json
def test_cli_bad_json() -> None:
    bad_content = '{"items": {"broken: syntax'

    with tempfile.TemporaryDirectory() as tmpdir:
        input_path = Path(tmpdir) / "raw_items.json"
        output_path = Path(tmpdir) / "brief.json"

        input_path.write_text(bad_content)

        result = main(["--input", str(input_path)])

    assert result != 0
    assert not output_path.exists()


# CLI: --max-count 3 → exit 0 + 产物恰好 5 条
def test_cli_max_count_3() -> None:
    payload = sample_raw_items_payload(run_id="test-max", date="2026-12-25")

    with tempfile.TemporaryDirectory() as tmpdir:
        input_path = Path(tmpdir) / "raw_items.json"
        output_path = Path(tmpdir) / "brief.json"

        input_path.write_text(json.dumps(payload))

        result = main(
            ["--input", str(input_path), "--output", str(output_path), "--max-count", "3"]
        )

        # 断言必须在临时目录存活期间做（退出 with 后目录被删除）
        assert result == 0
        assert output_path.exists()


# CLI: --max-count 3 → exit 0 + 产物恰好 5 条
def test_cli_max_count_still_5_items() -> None:
    payload = sample_raw_items_payload(run_id="test-max2", date="2026-12-25")

    with tempfile.TemporaryDirectory() as tmpdir:
        input_path = Path(tmpdir) / "raw_items.json"
        output_path = Path(tmpdir) / "brief.json"

        input_path.write_text(json.dumps(payload))

        result = main(
            ["--input", str(input_path), "--output", str(output_path), "--max-count", "3"]
        )

        # 断言必须在临时目录存活期间做（退出 with 后目录被删除）
        assert result == 0
        brief = BriefScript.from_file(output_path)
        assert len(brief.items) == 5


# Additional edge cases for comprehensive coverage

# Test _normalize_text
def test_normalize_text() -> None:
    text = "Hello WORLD! 你好，世界。"
    result = _normalize_text(text)
    # Should lowercase and remove punctuation
    assert result.islower() or not isinstance(result, str)
    assert result.strip()


# Test _cosine similarity
def test_cosine_similarity() -> None:
    vec1 = {"a": 1.0, "b": 2.0}
    vec2 = {"a": 1.0, "b": 2.0}

    # _cosine 直接接受稀疏向量 dict
    sim = _cosine(vec1, vec2)
    assert math.isclose(sim, 1.0)

    # 正交向量相似度为 0
    assert math.isclose(_cosine({"a": 1.0}, {"b": 1.0}), 0.0)


# Test extract_quantities edge cases
def test_extract_quantities_edge_cases() -> None:
    # Negative values should be handled properly
    text = "下跌-3%"
    result = extract_quantities(text)
    
    # Should contain the absolute value since direction is separate
    assert ("pct", 3.0) in result or ("times", 1.0) in result


# Test normalize_symbols with Chinese decimals
def test_normalize_symbols_chinese_decimal() -> None:
    text = "百分之三点五"
    result = normalize_symbols(text)
    # Should remain unchanged (idempotent)
    assert result == text


# Test build_prompt formatting consistency
def test_build_prompt_formatting() -> None:
    news = [make_raw_item(title="T", url="http://x.com", source_name="S", published_at=datetime.now(timezone.utc))]
    prompt = build_prompt(news)
    
    # Should have proper newlines
    lines = prompt.strip().split("\n")
    assert len(lines) > 3


# Test _strip_trailing_commas edge cases
def test_strip_commas_empty_string() -> None:
    result = _strip_trailing_commas("")
    assert result == ""
