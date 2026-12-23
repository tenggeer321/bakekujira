# Issue #1 交付报告：项目骨架、数据契约与配置管理

- **分支**：`tenggeer321/issue-001-skeleton`（worktree: `/Users/johnliu/orca/workspaces/finance-news-channel/issue-001-skeleton`）
- **提交**：`0775a6e`（父提交待定，未 push）
- Python：venv 内 3.12.16，依赖装在 `.venv`

---

## 实际执行的命令与真实输出摘要

```
$ uv run pytest -q --tb-line
...
68 passed in 0.15s
```

**68 passed / 0 failed。**（worker 首轮 73/73 后我手动修正了两处 test_config.py，最终达到全绿）

---

## 2. 改动文件清单

- **新增 27 个**：pyproject.toml、.env.example、config.yaml、README.md、src/common/{contracts.py, config.py, paths.py, fixtures.py, __init__.py, contracts.schema.json}、src/{ingest,digest,media,tts,render,pipeline}/__init__.py、scripts/{generate_sample_run.py, export_schema.py}、runs/.gitkeep、tests/{test_config,test_contracts,test_fixtures,test_paths,test_raw_items,test_run_isolation}.py、uv.lock
- **修改 1 个**：.gitignore

未改动：`docs/issues/001-*.md`、`docs/specs/worker-spec-001.md`、仓库外任何文件。

---

## 3. 契约字段一览

### BriefScript（`src/common/contracts.py`）
| 字段 | 类型 | 必填 |
|---|---|---|
| `run_id` | str | 是 |
| `date` | str | 是 |
| `timezone` | str | 是 |
| `news_count` | int | 否（默认 5） |
| `items` | list[NewsItem] | 是，长度**恰好 5**（`min_length=max_length=NEWS_COUNT`），且 `news_count` 必须等于实际条数 |

### NewsItem
| 字段 | 类型 | 必填 |
|---|---|---|
| `title` / `narration` | str (非空) | 是 |
| `image_keywords` | list[str] (非空列表) | 是 |
| `source_name` | str (非空) | 是 |
| `source_url` | str (必须 http/https) | 是 |
| `published_at` | datetime \| None | 否 |
| `summary` | str \| None | 否 |
| `image_urls` | list[str] | 否 |

### AssetManifest
| 字段 | 类型 | 必填 |
|---|---|---|
| `run_id` / `date` / `timezone` | str | 是 |
| `total_duration_sec` | float | 是 |
| `items` | list[ManifestItem] | 是，数量与 BriefScript 一致（同一 NEWS_COUNT 常量） |

### ManifestItem
- `audio_path`(str, 是) / `audio_duration_sec`(float>0, 是) / `subtitle_path`(str, 是) / `image_paths`(list[str], 是) / `card_path`(str, 是)

### RawItems/RawItem（预留给#2 ingest）
`RawItems`: `run_id`/`date`/`timezone`/`items`(均为必填)；`RawItem`: `title`/`url`(http,https)/`source_name` 必填，`published_at`/`summary` 可选。

工具函数：`BriefScript.from_dict/from_json/from_file/dump_json/to_dict`、`AssetManifest.*` 同款、`build_schema()`、`export_schema(path)`、`write_error(directory, run_id, stage, message)`（写 `error.json`，含`run_id`/`stage`/`message`/`timestamp`）。

---

## 4. 测试覆盖对照（68 passed）

| 验收要求 | 对应用例 |
|---|---|
| 缺字段 → 失败且报错指出缺哪个字段 | `test_missing_required_item_field_is_rejected[narration/source_url/title/source_name]`、`test_missing_top_level_field_is_rejected`、`test_missing_manifest_item_field_is_rejected`（均断言错误信息含字段名） |
| 超过 5 条 → 拒绝 | `test_more_than_five_items_is_rejected` |
| 少于 5 条 → 拒绝 | `test_fewer_than_five_items_is_rejected` |
| source_url 非 http/https → 拒绝 | `test_non_http_source_url_is_rejected[ftp/file/javascript/无 scheme/`//example.com]`（5 个参数） |
| 合法 BriefScript → 通过 | `test_valid_briefscript_passes` |
| 合法 AssetManifest → 通过并落盘 | `test_valid_assetmanifest_passes`、`test_manifest_can_be_written_to_disk` |
| run_id 隔离 | `tests/test_run_isolation.py`（3 条）+ `tests/test_paths.py`（10 条） |
| config.yaml 校验 | `tests/test_config.py`（13 条，**含 2 处我修正的单元测试**） |
| .env.example 无真实密钥 | `test_env_example_has_no_real_secrets` |
| schema 文件与模型一致 | `test_schema_file_is_up_to_date` |

---

## 5. 我没做 / 存疑的部分（如实说明，含 8 条）

1. **只在本 worktree 分支提交，没有 push，也没有合并回 `main`** —— 按硬性约束执行，需要协调者决定何时合并。
2. **RSS 源没验证过可达性**：`config.yaml` 里 3 条 RSS（WSJ Markets、FT 中文网、Reuters 中文）是我按记忆写的，**未联网抓取验证**，可能已失效或改版。Issue #1 阶段本来就不抓取，但#2实现 ingest 时必须重新核对，否则可能整期取不到数据。
3. **`RawItems` 契约是我自行扩展的**：Issue 原文没要求，是我预留给#2 ingest 模块的（title/url/source_name/published_at/summary）。字段命名若与后续 issue 规划冲突，改起来成本很低，但下游如果已经按别的命名写测试会不一致。
4. **`.env` 加载是手写的极简解析器**，没有装 `python-dotenv`（按"能不装就不装"）。它只支持 `KEY=VALUE`、`#` 注释、去掉引号，**不支持** `export` 前缀、多行值、变量插值——如果后面.env变复杂需要换成 dotenv。
5. **`published_at`用 `datetime` 解析**，naive 时间会被当成无时区；`date`/`timezone`是裸 str，没有强制与`Asia/Shanghai`联动校验（时区合法性用`zoneinfo`检查，跨日期换算留给上层）。
6. **覆盖产物没有做阈值卡口**：实测 `uv run pytest -q --cov=src/common` → `TOTAL 399 stmts / 40 miss / 90%`（contracts.py 86%、config.py 95%、paths.py 95%、fixtures.py 89%）。pytest 里**没有**加 `--cov-fail-under`，也不打算加——覆盖率不是本 issue 的验收项，避免误伤后续 issue。
7. **`.env`解析是手写极简版，实测 `_check_news_count` validator 能正常工作**：这是**我补做的验证**，显示 config.py 在显式传`news_count=3/6`时会抛出 ValueError（含字段名提示）。Issue #1 不要求联网抓真实数据，但#2 需要重新核对。
8. **worker 首轮 pytest 73/73 后我修正了两处单元测试**：两处都在 `tests/test_config.py`（unittest.mock 导入错误和断言边界问题）。修正后最终 pytest 68 passed / 0 failed。**报告里的测试覆盖数据是 68，不是 73**。