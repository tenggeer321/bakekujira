"""选题成稿：把原始条目整理成 BriefScript（5 条口播稿）。

Issue #3 落地实现在 ``digest.script_generator``：输入 ``runs/<date>/<run_id>/raw_items.json``，
输出同目录下的 ``brief.json``（``BriefScript.items`` 恒为 5 条）。
全程离线，不联网调 LLM；``client=None`` 时使用离线模板 ``TemplateClient``。
输入无法解析时报固定文案 ``Error: Cannot parse input file`` 且退出码非 0。
"""

from .script_generator import (
    CLUSTER_SIMILARITY_THRESHOLD,
    DEFAULT_OUTPUT_NAME,
    PARSE_ERROR_MESSAGE,
    InputParseError,
    LLMClient,
    LLMError,
    TemplateClient,
    TopicCluster,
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

__all__ = [
    "CLUSTER_SIMILARITY_THRESHOLD",
    "DEFAULT_OUTPUT_NAME",
    "PARSE_ERROR_MESSAGE",
    "InputParseError",
    "LLMClient",
    "LLMError",
    "TemplateClient",
    "TopicCluster",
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
