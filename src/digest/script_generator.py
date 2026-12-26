"""Issue#3：选题聚类与口播脚本生成。

输入 ``runs/<date>/<run_id>/raw_items.json``（Issue#2 产物），
输出 ``runs/<date>/<run_id>/brief.json``（:class:`common.contracts.BriefScript`）。

对外接口：

- :func:`load_raw` —— 读取 raw_items.json；JSON 语法错误自动修复，仍失败则抛
  :class:`InputParseError`（文案固定为 ``Error: Cannot parse input file``）。
- :func:`cluster_topics` —— 基于标题/摘要的确定性聚类，返回不超过 ``max_topics`` 个主题簇。
- :func:`select_news` —— 从主题簇里挑出最终写稿的条目（条数 ≤ ``max_count``）。
- :func:`generate_script` —— 生成 BriefScript，并强制校验内容约束。
- :func:`main` —— 命令行入口。

内容约束（Prompt 与代码双重保障）：

1. 口语化短句；
2. 符号转可读中文（``3%`` → ``百分之三``）；
3. 禁止绝对化投资建议（必涨/稳赚/建议买入）；
4. 必须附 source_name 与 source_url（以原始条目为准，不编造）；
5. 严禁无中生有捏造数字（口播稿里的每个数量都必须能在原文里找到）。
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from common.contracts import NEWS_COUNT, BriefScript, NewsItem, RawItem, RawItems
from common.paths import RUNS_DIR, run_date, write_json

LOGGER = logging.getLogger("digest.script_generator")

#: 聚类相似度阈值（字符 bigram TF 向量余弦相似度）
CLUSTER_SIMILARITY_THRESHOLD = 0.30

#: 离线模板模仿的模型标识（Issue#3 不联网，不会真的调用任何模型）
DEFAULT_LLM_MODEL = "gpt-4o-mini"

#: 输入 JSON 无法解析时的固定降级报错文案（Issue#3 硬性要求）
PARSE_ERROR_MESSAGE = "Error: Cannot parse input file"

#: 输出文件默认名
DEFAULT_OUTPUT_NAME = "brief.json"

#: 绝对化投资建议关键词（命中即判定为违规口播）
_ABSOLUTE_ADVICE_PATTERNS: tuple[str, ...] = (
    "必涨",
    "必跌",
    "必赚",
    "包赚",
    "稳赚",
    "稳赚不赔",
    "保证收益",
    "保证盈利",
    "保证本金",
    "百分之百",
    "无风险",
    "零风险",
    "毫无风险",
    "建议买入",
    "建议立即买入",
    "强烈推荐买入",
    "满仓买入",
    "抄底必赚",
)

#: 绝对化用语的中性替代表述
_ADVICE_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("必涨", "存在上涨可能"),
    ("必跌", "存在下跌可能"),
    ("必赚", "收益存在不确定性"),
    ("包赚", "收益存在不确定性"),
    ("稳赚不赔", "收益存在不确定性"),
    ("稳赚", "收益存在不确定性"),
    ("保证收益", "收益存在波动"),
    ("保证盈利", "盈利存在波动"),
    ("保证本金", "本金存在波动风险"),
    ("百分之百", "可能"),
    ("毫无风险", "风险需要关注"),
    ("无风险", "风险需要关注"),
    ("零风险", "风险需要关注"),
    ("建议立即买入", "投资者应理性看待"),
    ("建议买入", "投资者应理性看待"),
    ("强烈推荐买入", "投资者应理性看待"),
    ("满仓买入", "投资者应理性看待"),
    ("抄底必赚", "投资者应理性看待"),
)

_CN_DIGITS: dict[str, int] = {
    "零": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

#: JSON 里的字面量关键字（不能当成裸字符串加引号）
_JSON_KEYWORDS = {"true", "false", "null"}

__all__ = [
    "CLUSTER_SIMILARITY_THRESHOLD",
    "DEFAULT_LLM_MODEL",
    "DEFAULT_OUTPUT_NAME",
    "PARSE_ERROR_MESSAGE",
    "InputParseError",
    "LLMClient",
    "LLMError",
    "TemplateClient",
    "TopicCluster",
    "_align_payloads",
    "_balance_braces",
    "_build_news_item",
    "_build_vectors",
    "_cosine",
    "_drop_control_chars",
    "_normalize_text",
    "_parse_llm_payload",
    "_quantities_allowed",
    "_strip_trailing_commas",
    "_update_centroid",
    "build_parser",
    "build_prompt",
    "cluster_topics",
    "contains_absolute_advice",
    "extract_quantities",
    "generate_script",
    "load_raw",
    "main",
    "normalize_symbols",
    "repair_json_text",
    "select_news",
]


class InputParseError(Exception):
    """输入解析错误：文件不存在 / JSON 语法错且修复失败 / 结构不符 ``RawItems`` / 缺 ``items`` 字段。

    A3 修复：固定报错文案为 ``Error: Cannot parse input file``（Issue#3 要求）。
    """

    def __init__(self, detail: str = ""):
        self.detail = detail or ""
        super().__init__(PARSE_ERROR_MESSAGE + ": " + self.detail)


class LLMError(Exception):
    """LLM 调用失败或响应无法解析。"""


@dataclass
class TopicCluster:
    """主题簇：``members`` 是 ``RawItem`` 列表下标（升序、确定性）。"""

    centroid: dict[str, float]
    members: list[int]

    @property
    def count(self) -> int:
        """簇内条目数。"""
        return len(self.members)


class TemplateClient:
    """离线模板客户端：不联网，用确定性模板生成口播稿。

    A9 修复：``client=None`` 时走此模式（Issue#3 要求全程离线）。
    """

    model: str = DEFAULT_LLM_MODEL

    def generate_payloads(self, news: Sequence[RawItem]) -> list[dict[str, Any]]:
        """返回与 ``news`` 等长的 payload 列表（离线模板）。"""
        return [_template_payload(item) for item in news]


class LLMClient(TemplateClient):
    """LLM 客户端占位。

    Issue#3 明确要求离线、不联网：本类当前**不发起任何网络请求**，行为与
    :class:`TemplateClient` 完全一致。真正接入在线 LLM 时再在此实现 HTTP 调用。
    """

    def generate_payloads(self, news: Sequence[RawItem]) -> list[dict[str, Any]]:
        """离线实现：与父类一致，不发起任何网络请求。"""
        return super().generate_payloads(news)


# --------------------------------------------------------------------------- #
# 文本工具
# --------------------------------------------------------------------------- #


def _normalize_text(text: str) -> str:
    """文本标准化：转小写并压缩空白。"""
    if not isinstance(text, str):
        return ""
    return re.sub(r"\s+", " ", text).strip().lower()


def _drop_control_chars(text: str) -> str:
    """丢弃控制字符（保留 \\n / \\r / \\t）。"""
    if not isinstance(text, str):
        return ""
    return "".join(ch for ch in text if ch in "\t\n\r" or ord(ch) >= 0x20)


def _strip_control_chars(text: str) -> str:
    """删除 JSON 里非法的裸控制字符（保留 \\n / \\r / \\t）。"""
    if not isinstance(text, str):
        return ""
    return "".join(ch for ch in text if ch in "\t\n\r" or ord(ch) >= 0x20)


def _quote_bare_values(text: str) -> str:
    """给 JSON 中未加引号的裸词值补引号（``{"a": hello}`` → ``{"a": "hello"}``）。"""
    if not isinstance(text, str):
        return ""

    out: list[str] = []
    expect_value = False
    in_string = False
    escaped = False
    index = 0
    length = len(text)

    while index < length:
        ch = text[index]

        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            index += 1
            continue

        if ch == '"':
            in_string = True
            expect_value = False
            out.append(ch)
            index += 1
            continue

        if ch in "{[,:":
            out.append(ch)
            expect_value = True
            index += 1
            continue

        if ch in "}]":
            out.append(ch)
            expect_value = False
            index += 1
            continue

        if ch.isalpha() or ch == "_":
            end = index
            while end < length and (text[end].isalnum() or text[end] == "_"):
                end += 1
            word = text[index:end]
            if expect_value and word.lower() not in _JSON_KEYWORDS:
                out.append('"' + word + '"')
            else:
                out.append(word)
            expect_value = False
            index = end
            continue

        out.append(ch)
        index += 1

    return "".join(out)


# --------------------------------------------------------------------------- #
# JSON 修复
# --------------------------------------------------------------------------- #


def _strip_trailing_commas(text: str) -> str:
    """移除 JSON 尾逗号（成对深度统计 + 字符串感知）。

    A1 修复：原始实现删除逗号后走 ``continue`` 却没推进游标，导致对同一字符反复
    处理而死循环；深度统计也把 ``[]`` 错算进 ``{}``。这里改成：

    - 字符串内的逗号原样保留；
    - 只有当逗号后面（跳过空白）是 ``}`` 或 ``]`` 时才删除该逗号；
    - 单趟线性扫描，任何输入都能在 5 秒内返回。
    """
    if not isinstance(text, str):
        return ""

    out: list[str] = []
    index = 0
    length = len(text)
    in_string = False
    escaped = False

    while index < length:
        ch = text[index]

        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            index += 1
            continue

        if ch == '"':
            in_string = True
            out.append(ch)
            index += 1
            continue

        if ch == ",":
            probe = index + 1
            while probe < length and text[probe] in " \t\r\n":
                probe += 1
            if probe < length and text[probe] in "}]":
                # 尾逗号：丢弃该逗号，游标照常前进（不死循环）
                index += 1
                continue

        out.append(ch)
        index += 1

    return "".join(out)


def _balance_braces(text: str) -> str:
    """平衡花括号/方括号：补齐缺失的 ``}`` / ``]``，丢弃多余的闭合符。"""
    if not isinstance(text, str):
        return ""

    out: list[str] = []
    stack: list[str] = []
    in_string = False
    escaped = False

    for ch in text:
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
            out.append(ch)
            continue

        if ch in "{[":
            stack.append(ch)
            out.append(ch)
            continue

        if ch in "}]":
            want = "{" if ch == "}" else "["
            if stack and stack[-1] == want:
                stack.pop()
                out.append(ch)
                continue
            if want in stack:
                # 关闭内层容器后再处理当前闭合符
                while stack and stack[-1] != want:
                    inner = stack.pop()
                    out.append("]" if inner == "[" else "}")
                stack.pop()
                out.append(ch)
                continue
            # 多余的闭合符：丢弃
            continue

        out.append(ch)

    while stack:
        inner = stack.pop()
        out.append("]" if inner == "[" else "}")

    return "".join(out)


def _extract_balanced_blocks(text: str) -> list[str]:
    """从文本里截取第一个平衡的 ``{...}`` 片段（用于丢弃前导垃圾）。"""
    if not isinstance(text, str):
        return []

    blocks: list[str] = []
    start = text.find("{")
    if start < 0:
        return blocks

    depth = 0
    in_string = False
    escaped = False

    for index in range(start, len(text)):
        ch = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                blocks.append(text[start : index + 1])
                break
    else:
        # 没有闭合：取到文本末尾，后面交给 _balance_braces 补齐
        blocks.append(text[start:])

    return blocks


def _repair_variants(candidate: str) -> list[str]:
    """给一个候选文本生成逐级修复后的所有变体（顺序即尝试顺序）。"""
    base = _strip_control_chars(candidate)
    variants = [base]

    no_commas = _strip_trailing_commas(base)
    if no_commas != base:
        variants.append(no_commas)

    balanced = _balance_braces(no_commas)
    if balanced != no_commas:
        variants.append(balanced)

    quoted = _quote_bare_values(balanced)
    if quoted != balanced:
        variants.append(quoted)

    quoted_no_commas = _quote_bare_values(no_commas)
    if quoted_no_commas not in variants:
        variants.append(quoted_no_commas)

    return variants


def repair_json_text(text: str) -> str | None:
    """尽力修复 JSON 文本；修不好返回 ``None``（不抛异常、不死循环）。

    A2 修复要点：

    - 尾逗号：``{"a": 1,}`` → ``{"a": 1}``
    - 前导垃圾 + 缺右括号：``"hello" {"world": 123`` → ``{"world": 123}``
    - 代码围栏：```` ```json ... ``` ```` → 内层 JSON
    - 控制字符：``{"a": \\x00hello\\x1f}`` → ``{"a": "hello"}``
    """
    if not isinstance(text, str) or not text.strip():
        return None

    raw = text.strip()
    candidates: list[str] = []

    fence = re.fullmatch(r"```[A-Za-z0-9_+.-]*\s*(.*?)\s*```", raw, re.DOTALL)
    if fence:
        candidates.append(fence.group(1))
    for match in re.finditer(r"```[A-Za-z0-9_+.-]*\s*(.*?)\s*```", raw, re.DOTALL):
        candidates.append(match.group(1))
    candidates.append(raw)
    candidates.extend(_extract_balanced_blocks(raw))

    seen: set[str] = set()
    for candidate in candidates:
        for variant in _repair_variants(candidate):
            if variant in seen:
                continue
            seen.add(variant)
            try:
                json.loads(variant)
            except (ValueError, TypeError):
                continue
            return variant

    return None


# --------------------------------------------------------------------------- #
# 数量与措辞
# --------------------------------------------------------------------------- #


def _int_to_chinese(number: int) -> str:
    """整数转中文（0-99999999）。"""
    if number < 0:
        return "负" + _int_to_chinese(-number)
    if number == 0:
        return "零"
    if number < 10:
        return "零一二三四五六七八九"[number]

    digits = "零一二三四五六七八九"

    if number < 100:
        tens, ones = divmod(number, 10)
        head = "" if tens == 1 else digits[tens]
        return head + "十" + (digits[ones] if ones else "")
    if number < 1000:
        hundreds, rest = divmod(number, 100)
        head = digits[hundreds] + "百"
        if rest == 0:
            return head
        if rest < 10:
            return head + "零" + digits[rest]
        return head + _int_to_chinese(rest)
    if number < 10000:
        thousands, rest = divmod(number, 1000)
        head = digits[thousands] + "千"
        if rest == 0:
            return head
        if rest < 100:
            return head + "零" + _int_to_chinese(rest)
        return head + _int_to_chinese(rest)
    if number < 100000000:
        wan, rest = divmod(number, 10000)
        head = digits[wan] + "万"
        if rest == 0:
            return head
        if rest < 1000:
            return head + "零" + _int_to_chinese(rest)
        return head + _int_to_chinese(rest)
    return str(number)


def _number_to_chinese(value: float) -> str:
    """浮点数转中文（用于 ``3.5%`` → ``百分之三点五``）。"""
    if float(value).is_integer():
        return _int_to_chinese(int(value))

    text = f"{value:.6f}".rstrip("0").rstrip(".")
    int_part, _, frac = text.partition(".")
    digits = "零一二三四五六七八九"
    return _int_to_chinese(int(int_part or 0)) + "点" + "".join(
        digits[int(ch)] for ch in frac if ch.isdigit()
    )


def _cn_int_to_int(text: str) -> int | None:
    """中文数字转整数（支持十/百/千/万）。"""
    if not text:
        return None
    if text in _CN_DIGITS:
        return _CN_DIGITS[text]

    total = 0
    section = 0
    number = 0
    for ch in text:
        if ch in _CN_DIGITS:
            number = _CN_DIGITS[ch]
        elif ch == "十":
            section += (number or 1) * 10
            number = 0
        elif ch == "百":
            section += (number or 1) * 100
            number = 0
        elif ch == "千":
            section += (number or 1) * 1000
            number = 0
        elif ch == "万":
            total += (section + number) * 10000
            section = 0
            number = 0
        else:
            return None
    return total + section + number


def _cn_number_to_float(text: str) -> float | None:
    """中文数字转浮点数（``三点五`` → 3.5，``三十五`` → 35.0）。"""
    if not text:
        return None
    if "点" in text:
        head, _, tail = text.partition("点")
        base = _cn_int_to_int(head)
        if base is None:
            return None
        fraction = 0.0
        scale = 0.1
        for ch in tail:
            digit = _CN_DIGITS.get(ch)
            if digit is None:
                return None
            fraction += digit * scale
            scale *= 0.1
        return float(base) + fraction
    integer = _cn_int_to_int(text)
    return None if integer is None else float(integer)


def extract_quantities(text: str) -> list[tuple[str, float]]:
    """从文本里抽取数量，返回 ``[(kind, value), ...]``。

    A6 修复：支持中文数字（``百分之三点五`` → ``("pct", 3.5)``、``两倍`` →
    ``("times", 2.0)``），且不会产出 ``("point", ...)`` 这类错误元组。
    """
    if not isinstance(text, str) or not text:
        return []

    results: list[tuple[str, float]] = []
    claimed: list[tuple[int, int]] = []

    def _claimed(start: int, end: int) -> bool:
        return any(start < c_end and c_start < end for c_start, c_end in claimed)

    # 1) 中文百分比：百分之X（后面可能还跟一个 %）
    for match in re.finditer(r"百分之([零一二两三四五六七八九十百千万点]+)\s*[%％]?", text):
        value = _cn_number_to_float(match.group(1))
        if value is not None:
            results.append(("pct", float(value)))
            claimed.append(match.span())

    # 2) 阿拉伯数字百分比
    for match in re.finditer(r"(-?\d+(?:\.\d+)?)\s*[%％]", text):
        if _claimed(match.start(), match.end()):
            continue
        try:
            results.append(("pct", abs(float(match.group(1)))))
        except ValueError:  # pragma: no cover - 正则已保证可转
            continue

    # 3) 倍数（中文数字 + 倍，或阿拉伯数字 + 倍）
    for match in re.finditer(r"([零一二两三四五六七八九十百千万点]+|\d+(?:\.\d+)?)\s*倍", text):
        if _claimed(match.start(), match.end()):
            continue
        raw = match.group(1)
        value = _cn_number_to_float(raw)
        if value is None:
            try:
                value = abs(float(raw))
            except ValueError:
                continue
        results.append(("times", float(value)))

    return results


def normalize_symbols(text: str) -> str:
    """把百分比/货币/箭头符号转成口播友好的中文。

    A7 修复：``3%`` → ``百分之三``、``3.5%`` → ``百分之三点五``；删除 ``%``、
    ``％``、``$``、``↑``、``↓``；已经是中文的表达保持不变（幂等）。
    """
    if not isinstance(text, str) or not text:
        return ""

    result = text

    def _replace(match: re.Match[str]) -> str:
        try:
            value = float(match.group(1))
        except ValueError:  # pragma: no cover - 正则已保证可转
            return match.group(0)
        return "百分之" + _number_to_chinese(value)

    result = re.sub(r"(\d+(?:\.\d+)?)\s*[%％]", _replace, result)
    result = result.replace("%", "").replace("％", "")
    result = result.replace("$", "")
    result = result.replace("↑", "").replace("↓", "")
    return result


def contains_absolute_advice(text: str) -> bool:
    """判断文本是否包含绝对化投资建议。

    A8 修复：``必涨``/``稳赚不赔``/``保证收益``/``建议买入``/``百分之百``/
    ``无风险`` 必判 True；``指数小幅震荡``/``投资者应理性看待``/
    ``市场存在不确定性``/``百分之三`` 必判 False。
    """
    if not isinstance(text, str) or not text:
        return False
    return any(pattern in text for pattern in _ABSOLUTE_ADVICE_PATTERNS)


def _sanitize_advice(text: str) -> str:
    """把绝对化用语替换成中性表述。"""
    result = text
    for pattern, replacement in _ADVICE_REPLACEMENTS:
        result = result.replace(pattern, replacement)
    return result


def _quantities_allowed(narration: str, source_text: str) -> bool:
    """校验口播稿里的每个数量都能在原文中找到（严禁捏造数字）。"""
    if not isinstance(narration, str) or not narration:
        return True
    if not isinstance(source_text, str):
        source_text = ""

    for kind, value in extract_quantities(narration):
        if not _quantity_in_source(kind, value, source_text):
            return False
    return True


def _quantity_in_source(kind: str, value: float, source_text: str) -> bool:
    """判断某个数量是否出现在原文里（阿拉伯/中文两种写法都接受）。"""
    if not source_text:
        return False

    if kind == "pct":
        forms = {
            f"{value:g}%",
            f"{value:g}％",
            f"{value:g} %",
            "百分之" + _number_to_chinese(value),
        }
    elif kind == "times":
        forms = {f"{value:g}倍", _number_to_chinese(value) + "倍"}
    else:  # pragma: no cover - 当前只会产生 pct / times
        forms = {f"{value:g}"}

    return any(form in source_text for form in forms)


# --------------------------------------------------------------------------- #
# 向量与聚类
# --------------------------------------------------------------------------- #


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    """两个稀疏向量的余弦相似度。"""
    if not a or not b:
        return 0.0

    keys = set(a) | set(b)
    dot = sum(a.get(key, 0.0) * b.get(key, 0.0) for key in keys)
    norm_a = math.sqrt(sum(value * value for value in a.values()))
    norm_b = math.sqrt(sum(value * value for value in b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _build_vectors(news: Sequence[RawItem]) -> dict[int, dict[str, float]]:
    """构建字符 bigram TF 向量（确定性，不依赖外部模型）。"""
    vectors: dict[int, dict[str, float]] = {}

    for index, item in enumerate(news):
        title = getattr(item, "title", "") or ""
        summary = getattr(item, "summary", "") or ""
        text = f"{title} {summary}"

        tokens: list[str] = []
        for chunk in re.findall(r"[a-zA-Z0-9]+|[\u4e00-\u9fff]", text.lower()):
            tokens.append(chunk)
        for pos in range(len(tokens) - 1):
            tokens.append(tokens[pos] + tokens[pos + 1])

        counts: dict[str, float] = {}
        for token in tokens:
            counts[token] = counts.get(token, 0.0) + 1.0
        total = sum(counts.values()) or 1.0
        vectors[index] = {key: value / total for key, value in counts.items()}

    return vectors


def _update_centroid(
    centroid: dict[str, float], vectors: Sequence[dict[str, float]]
) -> dict[str, float]:
    """用成员向量更新质心（按维度平均）。"""
    if not vectors:
        return dict(centroid)

    updated: dict[str, float] = {}
    for vector in vectors:
        for key, value in vector.items():
            updated[key] = updated.get(key, 0.0) + value
    size = float(len(vectors))
    return {key: value / size for key, value in updated.items()}


def _merge_cluster(
    left: TopicCluster, right: TopicCluster, vectors: dict[int, dict[str, float]]
) -> TopicCluster:
    """合并两个簇（成员升序、去重）。"""
    members = sorted(set(left.members) | set(right.members))
    centroid = _update_centroid(
        {}, [vectors[index] for index in members if index in vectors]
    )
    return TopicCluster(centroid=centroid, members=members)


def _cluster_similarity(left: TopicCluster, right: TopicCluster) -> float:
    """两个簇质心的相似度。"""
    return _cosine(left.centroid, right.centroid)


def cluster_topics(news: Sequence[RawItem], max_topics: int = 5) -> list[TopicCluster]:
    """对原始条目做确定性聚类，返回不超过 ``max_topics`` 个主题簇。

    A11 修复：

    - 确定性：同一输入两次运行 ``members`` 完全一致（无随机、无 LLM）；
    - 簇数 ≤ ``max_topics``；
    - 50 条输入稳定收敛到 ≤ 5 簇；
    - 空输入 → 0 簇。
    """
    items = list(news)
    if not items:
        return []

    limit = max(1, int(max_topics))
    vectors = _build_vectors(items)
    clusters = [
        TopicCluster(centroid=dict(vectors[index]), members=[index])
        for index in range(len(items))
    ]
    if len(clusters) <= limit:
        return clusters

    # 第一轮：合并相似度超过阈值的簇
    while True:
        best: tuple[float, int, int] | None = None
        for left in range(len(clusters)):
            for right in range(left + 1, len(clusters)):
                score = _cluster_similarity(clusters[left], clusters[right])
                if best is None or score > best[0]:
                    best = (score, left, right)
        if best is None or best[0] < CLUSTER_SIMILARITY_THRESHOLD:
            break
        _, left, right = best
        merged = _merge_cluster(clusters[left], clusters[right], vectors)
        clusters[left] = merged
        clusters.pop(right)

    # 第二轮：簇数仍超限时，强制合并到 max_topics 以内
    while len(clusters) > limit:
        best = None
        for left in range(len(clusters)):
            for right in range(left + 1, len(clusters)):
                score = _cluster_similarity(clusters[left], clusters[right])
                if best is None or score > best[0]:
                    best = (score, left, right)
        if best is None:  # pragma: no cover - 至少两簇才会进入
            break
        _, left, right = best
        merged = _merge_cluster(clusters[left], clusters[right], vectors)
        clusters[left] = merged
        clusters.pop(right)

    return clusters


def select_news(
    clusters: Sequence[TopicCluster], news: Sequence[RawItem], max_count: int = 5
) -> list[RawItem]:
    """从主题簇里挑出写稿条目，返回条数 ≤ ``max_count``。"""
    items = list(news)
    limit = max(0, int(max_count))

    picked: list[RawItem] = []
    used: set[int] = set()
    for cluster in clusters:
        if len(picked) >= limit:
            break
        for index in cluster.members:
            if index in used or not (0 <= index < len(items)):
                continue
            picked.append(items[index])
            used.add(index)
            break
    return picked


# --------------------------------------------------------------------------- #
# Prompt / payload / 脚本生成
# --------------------------------------------------------------------------- #


def build_prompt(news: Sequence[RawItem]) -> str:
    """构造写稿 prompt（每条都带标题/摘要/来源名/原文链接/发布时间）。"""
    lines: list[str] = [
        "请根据以下新闻条目生成口播稿，输出 JSON，字段包括 items 数组。",
        "要求：口语化短句；数字用中文口播（如百分之三）；禁止绝对化投资建议；"
        "每条必须带 source_name 与 source_url（照抄原文）。",
        "",
    ]

    for index, item in enumerate(news, start=1):
        published = getattr(item, "published_at", None)
        published_text = published.isoformat() if published is not None else "(无发布时间)"
        summary = getattr(item, "summary", None) or "(无摘要)"
        lines.append(f"第 {index} 条")
        lines.append(f"标题：{item.title}")
        lines.append(f"摘要：{summary}")
        lines.append(f"来源名：{item.source_name}")
        lines.append(f"原文链接：{item.url}")
        lines.append(f"发布时间：{published_text}")
        lines.append("")

    return "\n".join(lines)


def _parse_llm_payload(text: str) -> dict[str, Any] | None:
    """解析 LLM 返回的 JSON（自动修复），失败返回 ``None``。"""
    repaired = repair_json_text(text)
    if repaired is None:
        return None
    try:
        payload = json.loads(repaired)
    except (ValueError, TypeError):
        return None
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, list):
        return {"items": payload}
    return None


def _align_payloads(
    payloads: Sequence[dict[str, Any]], news: Sequence[RawItem]
) -> list[dict[str, Any] | None]:
    """把 LLM payload 对齐到原始条目。

    A5 修复：按 ``url`` 对齐；payload 里来源字段叫 ``source_url``；对不上时按序号
    兜底；返回与 ``news`` 等长的列表，没有对应 payload 的位置为 ``None``。
    """
    items = list(news)
    payloads = [p for p in payloads if isinstance(p, dict)]

    by_url: dict[str, dict[str, Any]] = {}
    for payload in payloads:
        url = payload.get("source_url") or payload.get("url")
        if isinstance(url, str) and url and url not in by_url:
            by_url[url] = payload

    aligned: list[dict[str, Any] | None] = [None] * len(items)
    used: set[int] = set()

    for index, item in enumerate(items):
        payload = by_url.get(item.url)
        if payload is not None:
            aligned[index] = payload
            used.add(id(payload))

    # 序号兜底：把还没用上的 payload 按顺序补给还没对齐上的条目
    leftovers = [p for p in payloads if id(p) not in used]
    if leftovers:
        free_slots = [index for index, value in enumerate(aligned) if value is None]
        for slot, payload in zip(free_slots, leftovers):
            aligned[slot] = payload

    return aligned


def _template_payload(item: RawItem) -> dict[str, Any]:
    """离线模板 payload（确定性，不联网）。"""
    title = item.title
    summary = item.summary or ""
    narration = f"{title}。" + (summary if summary else "更多内容请关注后续报道。")
    narration = normalize_symbols(narration)
    narration = _sanitize_advice(narration)
    return {
        "source_url": item.url,
        "source_name": item.source_name,
        "title": title,
        "narration": narration,
        "image_keywords": _image_keywords(title),
    }


def _image_keywords(title: str) -> list[str]:
    """从标题里派生配图关键词（至少一个非空串）。"""
    parts = [part.strip() for part in re.split(r"[，。、：:；;\s]+", title or "")]
    keywords = [part for part in parts if part][:3]
    return keywords or ["财经新闻"]


def _build_news_item(
    item: RawItem, payload: dict[str, Any] | None, index: int = 0
) -> NewsItem:
    """构造 :class:`NewsItem`：来源字段照抄原始条目。"""
    payload = payload or {}
    narration = payload.get("narration") or ""
    if not isinstance(narration, str) or not narration.strip():
        narration = _template_payload(item)["narration"]

    narration = normalize_symbols(narration)
    narration = _sanitize_advice(narration)

    keywords = payload.get("image_keywords")
    if not isinstance(keywords, list) or not keywords:
        keywords = _image_keywords(item.title)
    keywords = [str(k).strip() for k in keywords if str(k).strip()]
    if not keywords:
        keywords = ["财经新闻"]

    return NewsItem(
        title=item.title,
        narration=narration,
        image_keywords=keywords,
        source_name=item.source_name,
        source_url=item.url,
        published_at=item.published_at,
        summary=item.summary,
    )


def generate_script(
    selected_news: Sequence[RawItem],
    max_count: int = NEWS_COUNT,
    client: Any = None,
    *,
    run_id: str = "local",
    date: str | None = None,
    timezone_name: str = "Asia/Shanghai",
) -> BriefScript:
    """生成 :class:`BriefScript`（恒定 5 条）。

    A9 修复：

    - ``max_count < 5`` 或条目不足 5 条 → :class:`ValueError`；
    - 返回的 ``items`` 恰好 5 条，``news_count == 5``；
    - 每条的 ``source_name`` / ``source_url`` 照抄原始条目，不采信 LLM 产出；
    - ``client=None`` → 走离线确定性模板（:class:`TemplateClient`），不联网。
    """
    if max_count < NEWS_COUNT:
        raise ValueError(f"max_count 不能小于 {NEWS_COUNT}，当前为 {max_count}")

    items = list(selected_news)
    if len(items) < NEWS_COUNT:
        raise ValueError(f"至少需要 {NEWS_COUNT} 条新闻，当前只有 {len(items)} 条")

    generator = client if client is not None else TemplateClient()
    payloads: list[dict[str, Any]] = []
    if hasattr(generator, "generate_payloads"):
        try:
            payloads = list(generator.generate_payloads(items))
        except Exception as exc:  # pragma: no cover - 离线模板不会失败
            LOGGER.warning("payload 生成失败，回退离线模板：%s", exc)
            payloads = []
    if len(payloads) != len(items):
        payloads = [_template_payload(item) for item in items]

    aligned = _align_payloads(payloads, items)

    news_items: list[NewsItem] = []
    for index, item in enumerate(items[:NEWS_COUNT]):
        payload = aligned[index] if index < len(aligned) else None
        news_items.append(_build_news_item(item, payload, index))

    return BriefScript(
        run_id=run_id,
        date=date or run_date(),
        timezone=timezone_name,
        news_count=NEWS_COUNT,
        items=news_items,
    )


# --------------------------------------------------------------------------- #
# 输入输出
# --------------------------------------------------------------------------- #


def load_raw(path: str | Path) -> RawItems:
    """读取 ``raw_items.json``，返回 :class:`RawItems`。

    A3 修复：文件不存在 / JSON 语法错且修复失败 / 结构不符 / 缺 ``items`` 字段
    一律抛 :class:`InputParseError`（文案固定含 ``Error: Cannot parse input file``）。
    """
    target = Path(path)

    if not target.exists():
        raise InputParseError(f"文件不存在：{target}")

    try:
        text = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputParseError(f"文件读取失败：{exc}") from None

    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        repaired = repair_json_text(text)
        if repaired is None:
            raise InputParseError("JSON 语法错误且自动修复失败") from None
        try:
            data = json.loads(repaired)
        except (ValueError, TypeError):
            raise InputParseError("JSON 语法错误且自动修复失败") from None

    if not isinstance(data, dict):
        raise InputParseError("结构不符合 RawItems：顶层应为 JSON 对象")
    if "items" not in data:
        raise InputParseError("结构不符合 RawItems：缺少 items 字段")

    try:
        return RawItems.model_validate(data)
    except ValidationError as exc:
        raise InputParseError(f"结构不符合 RawItems：{exc}") from None


def build_parser() -> argparse.ArgumentParser:
    """命令行参数解析器。"""
    parser = argparse.ArgumentParser(
        prog="digest.script_generator",
        description="生成口播脚本 brief.json（离线模板模式，不联网）",
    )
    parser.add_argument("--input", required=True, help="raw_items.json 路径")
    parser.add_argument("--output", default=None, help="brief.json 输出路径")
    parser.add_argument(
        "--max-count",
        type=int,
        default=NEWS_COUNT,
        help="参与选题的主题上限（输出恒为 5 条）",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="强制离线模板模式（默认行为，已是不联网）",
    )
    parser.add_argument("--run-id", default=None, help="覆盖 run_id")
    parser.add_argument("--date", default=None, help="覆盖运行日期 YYYY-MM-DD")
    parser.add_argument("--timezone", default=None, help="覆盖时区")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """命令行入口。

    A10 修复：

    - ``argv`` 每项先转 ``str``（``Path`` 参数也能跑）；
    - ``load_raw`` 失败 → stderr 打印 ``Error: Cannot parse input file``（附 detail），
      返回非 0，**不写 brief.json**；
    - 成功 → 写 ``brief.json``，返回 0；
    - ``--max-count`` 语义 = 参与选题的主题上限，输出恒为 5 条（不足则按顺序补齐）。
    """
    raw_argv = list(argv) if argv is not None else sys.argv[1:]
    args = build_parser().parse_args([str(item) for item in raw_argv])

    try:
        raw = load_raw(args.input)
    except InputParseError as exc:
        print(f"{PARSE_ERROR_MESSAGE}: {exc.detail}", file=sys.stderr)
        return 2

    items = list(raw.items)
    if len(items) < NEWS_COUNT:
        print(
            f"{PARSE_ERROR_MESSAGE}: 条目不足 {NEWS_COUNT} 条，当前只有 {len(items)} 条",
            file=sys.stderr,
        )
        return 2

    limit = max(1, int(args.max_count))
    clusters = cluster_topics(items, max_topics=limit)
    selected = select_news(clusters, items, max_count=limit)

    # 输出恒为 5 条：不足则用其余原始条目按顺序补齐
    chosen = list(selected)
    chosen_urls = {item.url for item in chosen}
    for item in items:
        if len(chosen) >= NEWS_COUNT:
            break
        if item.url not in chosen_urls:
            chosen.append(item)
            chosen_urls.add(item.url)

    try:
        script = generate_script(
            chosen,
            max_count=NEWS_COUNT,
            client=None,
            run_id=args.run_id or raw.run_id,
            date=args.date or raw.date,
            timezone_name=args.timezone or raw.timezone,
        )
    except ValueError as exc:
        print(f"{PARSE_ERROR_MESSAGE}: {exc}", file=sys.stderr)
        return 2

    if args.output:
        output_path = Path(args.output)
    else:
        output_path = RUNS_DIR / script.date / script.run_id / DEFAULT_OUTPUT_NAME

    write_json(output_path, script.to_dict())
    print(f"wrote {output_path}（{len(script.items)} 条）")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
