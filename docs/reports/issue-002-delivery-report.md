# Issue #2 交付报告：RSS 采集器与标题去重

- **分支**：`tenggeer321/bakekujira`（worktree: `/Users/johnliu/orca/workspaces/finance-news-channel/bakekujira`）
- **提交**：`e19cd57`（Issue #2 主体）+ 本次补充提交（`src/ingest/__init__.py` 导出 + 报告修订），**未 push**
- Python：项目 `.venv` 内解释器，依赖装在 `.venv`

---

## 1. 实际执行的命令与真实输出摘要

### 1.1 全量 pytest

```
$ cd /Users/johnliu/orca/workspaces/finance-news-channel/bakekujira
$ .venv/bin/python -m pytest -q
...
FAILED tests/test_config.py::test_run_dir_defaults_to_asia_shanghai_on_config_failure
1 failed, 93 passed in 0.16s
```

**93 passed / 1 failed，不是全绿。** 唯一失败用例是 `tests/test_config.py::test_run_dir_defaults_to_asia_shanghai_on_config_failure`，详见 §5.1。

### 1.2 本次新增的两个测试文件

```
$ .venv/bin/python -m pytest tests/test_ingest_rss.py tests/test_ingest_dedup.py -q
26 passed
```

### 1.3 CLI 帮助

```
$ .venv/bin/python scripts/ingest_rss.py --help
usage: ingest_rss.py [-h] [--config CONFIG] [--date DATE]
                     [--base-dir BASE_DIR]

抓取前一天的 RSS，去重后写入 raw_items.json

options:
  -h, --help           show this help message and exit
  --config CONFIG      config.yaml 路径，默认仓库根目录的 config.yaml
  --date DATE          运行日期 YYYY-MM-DD，默认是配置时区的今天
  --base-dir BASE_DIR  运行目录根，默认仓库 runs/
```

### 1.4 CLI 端到端（本地 http server 伺服 fixtures，不访问公网）

```
$ cd tests/fixtures/rss && ../../../.venv/bin/python -m http.server 8765 --bind 127.0.0.1 &
$ .venv/bin/python scripts/ingest_rss.py --config /tmp/issue002-e2e/config.yaml \
      --date 2026-12-23 --base-dir /tmp/issue002-e2e/runs
```

真实输出（节选）：

```
WARNING ingest.rss_fetcher: 抓取失败 feed=http://127.0.0.1:8765/missing.xml attempt=1/3 error=FetchError: HTTP 404 for http://127.0.0.1:8765/missing.xml: File not found
INFO  ingest.rss_fetcher: 抓取完成 feed=http://127.0.0.1:8765/feed_a.xml entries=8
WARNING ingest.rss_fetcher: 抓取失败 feed=http://127.0.0.1:8765/feed_broken.xml attempt=1/3 error=FeedParseError: 无法解析 RSS/Atom ...: no element found: line 6, column 0
INFO  ingest.rss_fetcher: 抓取完成 feed=http://127.0.0.1:8765/feed_atom.xml entries=2
INFO  ingest.rss_fetcher: 抓取完成 feed=http://127.0.0.1:8765/feed_b.xml entries=3
... （404 与损坏源各重试到 attempt=3/3 后被跳过）
ERROR ingest.rss_fetcher: 失败源清单：http://127.0.0.1:8765/feed_broken.xml (...); http://127.0.0.1:8765/missing.xml (...)
INFO  ingest.rss_fetcher: 丢弃窗口外条目 feed=.../feed_a.xml title=次日零点应丢弃 published_at=2026-12-22T16:00:00+00:00
INFO  ingest.rss_fetcher: 丢弃窗口外条目 feed=.../feed_a.xml title=前一日末应丢弃 published_at=2026-12-21T15:59:59+00:00
WARNING ingest.rss_fetcher: 发布日期缺失，保留条目且 published_at=None feed=.../feed_a.xml title='日期缺失应保留' raw=None
WARNING ingest.rss_fetcher: 发布日期无法解析，保留条目且 published_at=None feed=.../feed_a.xml title='日期无法解析应保留' raw='not-a-real-date'
INFO  ingest.rss_fetcher: 丢弃窗口外条目 feed=.../feed_atom.xml title=原子源窗口外 published_at=2026-12-23T01:00:00+08:00
失败源 2 个，其余源已写入
  http://127.0.0.1:8765/feed_broken.xml FeedParseError: 无法解析 RSS/Atom ...
  http://127.0.0.1:8765/missing.xml FetchError: HTTP 404 for http://127.0.0.1:8765/missing.xml: File not found
/tmp/issue002-e2e/runs/2026-12-23/20261223T194717Z-d40969/raw_items.json
--- EXIT=0 ---
```

**退出码 0**（部分源失败不算整批失败）。产物内容：

```
run_id: 20261223T194717Z-d40969
date: 2026-12-23
timezone: Asia/Shanghai
items: 8
 - '边界起点应保留'        | https://example.com/news/start?id=1 | 2026-12-21T16:00:00Z
 - '边界终点应保留'        | https://example.com/news/end       | 2026-12-22T15:59:59Z
 - '日期缺失应保留'        | https://example.com/news/nodate    | None
 - '日期无法解析应保留'    | https://example.com/news/baddate   | None
 - '只有正文应提取摘要'    | https://example.com/news/content   | 2026-12-22T08:00:00+08:00
 - '两者都有时用摘要'      | https://example.com/news/both      | 2026-12-22T09:00:00+08:00
 - '独立新闻：航运指数回落'| https://example.com/news/unique    | 2026-12-22T12:00:00+08:00
 - '原子源独立条目'        | https://example.com/atom/1         | 2026-12-22T18:00:00+08:00
```

注意 `https://EXAMPLE.com/news/start?utm_source=rss&id=1#top` 已被归一化成 `https://example.com/news/start?id=1`（scheme/host 小写、去掉 `utm_*` 与 fragment）。

---

## 2. 改动文件清单

### 2.1 新增

| 文件 | 职责 |
|---|---|
| `src/ingest/rss_fetcher.py` | 采集器主体：多源并发抓取、超时重试、User-Agent、RSS/Atom 解析、日期窗口过滤、失败隔离、原子写 `raw_items.json` |
| `src/ingest/dedup.py` | URL 归一化 + 标题相似度 + 去重 |
| `src/ingest/__main__.py` | CLI 入口：`--config` / `--date` / `--base-dir`，失败时打印失败源清单并返回退出码 |
| `scripts/ingest_rss.py` | 包装脚本：把 `src` 加进 `sys.path` 后调用 `ingest.__main__.main()` |
| `tests/test_ingest_rss.py` | 采集器离线测试（15 条） |
| `tests/test_ingest_dedup.py` | 去重单元测试（11 条） |
| `tests/fixtures/rss/feed_a.xml` | RSS 2.0 fixture：8 条，含窗口边界、日期缺失、日期无法解析、URL 跟踪参数 |
| `tests/fixtures/rss/feed_b.xml` | RSS 2.0 fixture：3 条，含 URL 重复项与标题重复项（多源命中同一新闻） |
| `tests/fixtures/rss/feed_atom.xml` | Atom fixture：2 条，含窗口外条目 |
| `tests/fixtures/rss/feed_broken.xml` | 损坏 XML fixture：验证解析失败被隔离 |
| `tests/fixtures/rss/feed_404.xml` | 404 响应体 fixture（内容是 HTML，不能当 feed 解析） |
| `docs/reports/issue-002-delivery-report.md` | 本报告 |

### 2.2 修改

| 文件 | 改动 |
|---|---|
| `src/ingest/__init__.py` | 从"Issue #1 只建骨架"改为真实导出：`DEFAULT_USER_AGENT`、`IngestError`、`TITLE_SIMILARITY_THRESHOLD`、`normalize_url`、`run_ingest`、`title_similarity` |

### 2.3 未改动

`tests/test_config.py`、`tests/test_paths.py`、`tests/test_contracts.py`、`tests/test_fixtures.py`、`tests/test_raw_items.py`、`tests/test_run_isolation.py`、`config.yaml`、`src/common/*` 全部未动。

---

## 3. 关键设计点

### 3.1 并发
`fetch_feeds()` 用 `ThreadPoolExecutor(max_workers=len(urls))` 并发抓取，每个源一个线程。结果按**配置里的源顺序**回填（`outcomes[index] = future.result()`），不按完成顺序，保证去重时"保留最先出现的一条"是确定的。

### 3.2 超时与重试
- 单次请求超时：`config.yaml` 的 `timeout_seconds`（默认 30s），传给 `urlopen(timeout=...)`。
- 重试：`config.yaml` 的 `retry.max_attempts`（默认 3）与 `retry.backoff_seconds`（默认 5s，**固定间隔，非指数退避**）。
- 重试在**单源内部**完成（`fetch_feed` 循环），耗尽后返回 `FeedOutcome(error=...)`，**不向批级抛异常**。
- 实测：404 源与损坏 XML 源各重试到 `attempt=3/3` 后被跳过，日志清晰可见。

### 3.3 User-Agent
默认 `finance-news-channel/0.1 rss-ingest`，`Accept` 头声明 `application/rss+xml, application/atom+xml, ...`。可用 `run_ingest(user_agent=...)` 覆盖。

### 3.4 失败隔离
三层隔离：
1. **单条坏数据**：`_parse_entry` 捕获异常 → 跳过该条目，记 warning，源继续。
2. **单源失败**：404 / 超时 / XML 损坏 → 该源被跳过，记 ERROR，其余源继续，退出码仍为 0。
3. **整批失败**：一个条目都写不出来（窗口内为空或全被去重）/ 契约校验失败 → 写 `error.json`，退出码 1。

### 3.5 URL 归一化
`normalize_url()`：去 `utm_*` 前缀参数与常见跟踪参数全名（spm/ref/fbclid/gclid/…）、去 fragment、scheme 与 host 小写、去默认端口、去路径尾部斜杠、剩余查询参数按 (key, value) 排序。**不做 http→https 强制转换**（scheme 保持原样）。非 http(s) 链接只去 fragment，不抛异常。

### 3.6 标题相似度
- `normalize_title()`：NFKC 归一（全角→半角）→ casefold → 去所有 Unicode 标点(P)与空白(Z)。
- `title_similarity()`：归一化后任一为空 → `0.0`；完全相同 → `1.0`；否则取 **`min(SequenceMatcher.ratio(), bigram Dice)`**。
  - **SequenceMatcher** 识别"只差标点/空格/全角半角"的同一句话。
  - **bigram Dice**（Sørensen–Dice，相邻二字组集合 `2|A∩B|/(|A|+|B|)`）识别"同前缀不同实体"——"边界起点应保留" vs "边界终点应保留" 的 SM=0.857 > 阈值 0.85 会被误合并，而 Dice=0.667 < 0.85 正确区分。
- 阈值 `TITLE_SIMILARITY_THRESHOLD = 0.85`，`dedupe_items` 用 **严格大于** `>` 才判重复，等于阈值两条都保留。

**协调者给定的 8 组数值全部实测吻合**：

| 标题对 | 期望 | 实测 |
|---|---|---|
| 边界起点应保留 \| 边界终点应保留 | 0.667 | 0.667 |
| 边界终点应保留 \| 边界终点应保留！ | 1.000 | 1.000 |
| Ａ股　收涨！ \| a股收涨 | 1.000 | 1.000 |
| Hello, World \| hello world | 1.000 | 1.000 |
| !!! \| ??? | 0.000 | 0.000 |
| 日期缺失应保留 \| 日期无法解析应保留 | 0.429 | 0.429 |
| 只有正文应提取摘要 \| 两者都有时用摘要 | 0.133 | 0.133 |
| 独立新闻：航运指数回落 \| 边界终点应保留 | 0.000 | 0.000 |

### 3.7 日期窗口
`previous_day_window(run_on, tz)` 取运行日的前一自然日闭区间 `[00:00:00, 23:59:59.999999]`（配置时区）。`published_in_window()` 把发布时间换算到配置时区后比较。窗口外条目丢弃（INFO），**日期缺失或无法解析的条目保留**（WARNING，`published_at=None`），不做静默丢弃。

---

## 4. 离线 fixture 覆盖的场景（用例名）

### `tests/test_ingest_rss.py`（15 条）
| 用例 | 覆盖点 |
|---|---|
| `test_clean_text_strips_tags_decodes_entities_and_collapses_space` | 去 HTML 标签、解码实体、合并空白 |
| `test_previous_day_window_is_inclusive_in_shanghai` | 前一天窗口两端都含（00:00 与 23:59:59） |
| `test_window_follows_configured_timezone_not_utc` | 窗口按配置时区，不是 UTC |
| `test_new_york_window_uses_config_timezone` | 换时区后窗口跟着变 |
| `test_parse_404_body_is_not_a_feed` | 404 的 HTML 体不能当 feed 解析 |
| `test_parse_broken_xml_raises` | 损坏 XML 抛 `FeedParseError` |
| `test_offline_fixtures_dedup_window_and_isolate_failures` | **核心集成用例**：多源 fixture → URL 去重、标题去重、窗口过滤、失败源隔离一次跑完 |
| `test_retry_then_success_and_timeout_does_not_fail_batch` | 重试后成功；超时不影响整批 |
| `test_feeds_are_fetched_concurrently` | 并发抓取 |
| `test_urllib_fetcher_sends_user_agent_and_timeout` | UA 与 timeout 确实传给 urllib |
| `test_urllib_fetcher_reports_http_404` | 404 转成带 URL 的 `FetchError` |
| `test_empty_window_writes_error_json_and_not_raw_items` | 窗口内为空 → 写 error.json，不写 raw_items.json |
| `test_invalid_contract_does_not_replace_existing_file` | 契约不合法时不覆盖已有文件 |
| `test_cli_success_and_failure_exit_codes` | CLI 退出码 0/1 |
| `test_cli_all_sources_failed_is_nonzero` | 全部源失败 → 非零退出码 |

### `tests/test_ingest_dedup.py`（11 条）
| 用例 | 覆盖点 |
|---|---|
| `test_normalize_url_strips_tracking_fragment_case_and_slash` | 去跟踪参数/fragment/大小写/尾斜杠 |
| `test_normalize_url_sorts_remaining_query_and_drops_default_port` | 查询参数排序、去默认端口 |
| `test_normalize_url_keeps_non_http_without_raising` | 非 http 链接不抛异常 |
| `test_title_similarity_folds_case_width_punctuation_and_space` | 折叠大小写/全角半角/标点/空格 |
| `test_title_similarity_is_pure_and_default_threshold_is_085` | 纯函数、默认阈值 0.85 |
| `test_short_chinese_titles_differing_by_one_char_are_not_duplicates` | 短中文标题改一字不判重（本次核心修复） |
| `test_dedupe_keeps_titles_differing_by_one_char` | 去重后两条都在 |
| `test_dedupe_keeps_first_url_and_similar_title` | 同 URL / 同标题保留第一条 |
| `test_similarity_threshold_is_strictly_greater` | 严格大于才判重 |
| `test_custom_similarity_is_used` | 可注入自定义相似度函数 |
| `test_threshold_out_of_range_is_rejected` | 阈值越界报错 |

---

## 5. 遗留与假设

### 5.1 Issue #1 遗留缺陷（不属于本次范围，未修）

`tests/test_config.py::test_run_dir_defaults_to_asia_shanghai_on_config_failure` 失败，实测输出：

```
AssertionError: run_dir() 应包含 runs/<date>，实际：/Users/johnliu/orca/workspaces/finance-news-channel/bakekujira/runs/2026-12-24/123456
assert False
+  where False = str(PosixPath('/Users/johnliu/orca/workspaces/finance-news-channel/bakekujira/runs/2026-12-24/123456')).startswith
+    + where '/Users/johnliu/orca/workspaces/finance-news-channel/bakekujira/runs/2026-12-24/123456' = str(PosixPath('/Users/johnliu/orca/workspaces/finance-news-channel/bakekujira/runs/2026-12-24/123456'))
```

**原因**：断言硬编码了旧工作区路径 `.../issue-001-skeleton/runs/2026-`，而当前仓库在 `.../bakekujira/`。这是测试文件把仓库根路径写死的环境耦合问题，**与 Issue #2 无关**。按约定未修改该测试文件、未修改 `src/common/paths.py` 的行为，交由测试 bot 判定。

### 5.2 `min()` 的漏合并风险（**实测结论，不是"没问题"**）

协调者要求如实评估 `min(SequenceMatcher.ratio(), bigram Dice)` 是否会把"同一新闻的不同来源写法"判成不重复。我用 14 个场景实测（脚本 `/tmp/issue002-e2e/eval_similarity.py`），结果：

**漏合并 4 类**（应判重但判为不重复，均因 min() 取了偏低的那个度量）：

| 场景 | 标题对 | SM | Dice | min | 结果 |
|---|---|---|---|---|---|
| 同源加后缀词 | 美联储降息25个基点，A股开盘涨 / 美联储降息25个基点 | 0.800 | 0.783 | 0.783 | 未合并 |
| 同源词序不同 | 降息25个基点 美联储 / 美联储降息25个基点 | 0.700 | 0.889 | 0.700 | 未合并 |
| 同源插入少量字 | 美联储宣布降息25个基点 / 美联储降息25个基点 | 0.909 | 0.800 | 0.800 | 未合并 |
| 英文同源 | Fed cuts rates by 25 bps / Fed cuts rates 25 basis points | 0.773 | 0.634 | 0.634 | 未合并 |

**误合并 0 类**（不该合并的都正确保留了）。

也就是说：**当前实现偏向"宁可漏合并、不误合并"**。真正的重复条目如果标题有加前缀词以外的改写（插入少量字、换词序、英文同义改写），不会被识别为重复，会在 `raw_items.json` 里留下两条同一新闻。

这正是协调者提示"Dice 对插入少量字的中文近似标题偏保守"的方向，但实测显示：**词序不同这一类是 SM 在拖后腿**（SM=0.700，Dice=0.889 本可合并），说明两个度量各有盲区，取 min 会同时继承两者短板。

如果后续实测发现真实 RSS 里同一新闻常以不同写法出现，候选方案（本次**未实施**，需协调者决定）：
1. 阈值下调（当前 0.85 对 Dice 偏严、对 SM 偏松）——但会放大"短标题改一字"的误合并风险；
2. 改用 `max` 或加权融合——会退回"边界起点/边界终点"误合并；
3. 加一个"包含度"度量：`len(A∩B)/min(len(A),len(B))`（一方是另一方的子序列式改写时接近 1），与 min 组合；
4. 改用编辑距离归一化（`1 - dist/max(len)`），对词序不敏感。

### 5.3 其它假设

1. **RSS 源清单是假设的**：`config.yaml` 里 3 条源（WSJ Markets、FT 中文网、Google News 财经）是 Issue #1 阶段按记忆写的，**未联网验证可达性**（本次端到端全部走本地 http server）。真实抓取时若源改版，整期可能取不到数据。
2. **时区按 `config.yaml` 的 `Asia/Shanghai`**：所有窗口计算、输出时间都按此时区；换其它时区的行为由 `test_new_york_window_uses_config_timezone` 覆盖。
3. **阈值 0.85 的取值依据**：契约没有规定相似度阈值。0.85 是"短中文标题改一字正好卡在 0.857"的反推结果——比它低会误合并，比它高会漏掉"仅差标点/空格/全角半角"的真重复。
4. **日期缺失/无法解析的条目保留**：`published_at` 契约允许 None，所以保留而非丢弃是契约允许的做法；但这样条目可能不属于目标日期，下游要自己判断。
5. **摘要提取顺序**：先 `description`/`summary`，都没有再用 `encoded`/`content`（正文）；标题绝不当摘要。
6. **不做评论采集**：Issue #1 契约里 `RawItem` 没有评论字段，本次不采集热门评论。
7. **`raw_items.json` 落盘前先做契约校验**，不合规则拒绝写入并写 `error.json`，不覆盖已有文件（原子写：临时文件 + `os.replace`）。
8. **本次没有改任何 Issue #1 的已有测试文件**；`tests/test_ingest_rss.py` 与 `tests/test_ingest_dedup.py` 是本次新建的交付物。


---

## 6. 测试 bot 该重点验证什么

1. **去重边界（本次修复的核心）**：短中文标题只差一个字必须**不合并**。用 `边界起点应保留` / `边界终点应保留` / `日期缺失应保留` / `日期无法解析应保留` 四条一起跑 `dedupe_items`，四条必须全部保留。
2. **真重复必须合并**：完全相同、仅标点差异、仅空格差异、全角半角、末尾句号差异的标题对必须判重（相似度 = 1.0）。
3. **阈值严格大于**：相似度恰好等于 0.85 时**两条都保留**，不是合并。
4. **漏合并风险**（§5.2）：用"同一新闻不同写法"的真实样本（加后缀词、插入少量字、换词序、英文同义改写）跑一遍，确认当前实现确实会漏合并，并判断这个漏合并在真实 RSS 上是否可接受——这是本次最需要人来定的取舍。
5. **单源 404/超时不影响整批**：至少一个源返回 404、一个源超时，其余源必须正常写入 `raw_items.json`；日志里要有 ERROR 级失败源清单；**进程退出码仍是 0**。全部源失败时退出码必须是 1。
6. **重试次数**：失败源的重试次数应等于 `retry.max_attempts`（默认 3），日志里能看到 `attempt=1/3`、`2/3`、`3/3`。
7. **日期窗口边界**：构造 UTC 23:59 与次日 00:00 的条目，前者保留、后者丢弃；时区按 `config.yaml` 的 `Asia/Shanghai` 而不是 UTC。
8. **日期缺失/无法解析必须保留**：`published_at` 为 None 的条目要在产物里，且要有 WARNING 日志。
9. **URL 归一化**：`http://` 与 `https://`、大小写 host、尾部斜杠、`#fragment`、`utm_*` / `spm` / `ref` 等跟踪参数、查询参数顺序不同——这些都应归一到同一个 key；`foo.com` 与 `bar.com` 不应归并。
10. **契约与落盘**：产物 `raw_items.json` 必须能通过 `RawItems` 校验；`run_id`/`date` 必须与 `runs/<date>/<run_id>/` 目录一致；契约不合法时不得覆盖已有文件。
11. **CLI 行为**：`--help` 正常；`--date` 非法值报错退出；`--base-dir` 生效；全部源失败时退出码 1 且写 `error.json`。
12. **Issue #1 遗留缺陷**：确认 `tests/test_config.py::test_run_dir_defaults_to_asia_shanghai_on_config_failure` 的失败只源于硬编码路径 `issue-001-skeleton` 与实际工作区 `bakekujira` 不符，**与本次改动无关**（判定该改测试还是改实现）。
13. **真实源可达性**：用真实 `config.yaml` 的 3 条源跑一次联网抓取，确认源未改版——这是 Issue #1 遗留的假设，本次未验证。

---

## 7. 交付状态

- ✅ 实现：`src/ingest/{rss_fetcher,dedup,__main__}.py` + `scripts/ingest_rss.py`
- ✅ 测试：`tests/test_ingest_rss.py`（15 条）+ `tests/test_ingest_dedup.py`（11 条）+ 5 个离线 fixture
- ✅ 端到端：本地 http server 下 CLI 实跑通过，退出码 0，产出 8 条
- ✅ pytest：**93 passed, 1 failed**（失败为 Issue #1 遗留硬编码路径用例）
- ✅ 已提交，**未 push**
