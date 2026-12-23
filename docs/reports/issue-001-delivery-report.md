# Issue #1 交付报告：项目骨架、数据契约与配置管理

- 分支：`tenggeer321/issue-001-skeleton`（worktree：`/Users/johnliu/orca/workspaces/finance-news-channel/issue-001-skeleton`）
- 提交：`db30edd feat: implement issue #1 skeleton, contracts and config`（父提交 `39d50d7`，未 push）
- Python：venv 内 3.12.16（uv 自动选，`requires-python = ">=3.10"`），依赖装在 `.venv`

---

## 1. 实际执行的命令与真实输出摘要

```
$ uv sync --group dev
Resolved 9 packages ... Audited 9 packages in 0.02s

$ uv run pytest -q
........................................................................ [ 98%]
.                                                                        [100%]
73 passed in 0.06s
```

**73 passed / 0 failed / 0 error。**

生成假数据运行产物：

```
$ uv run python scripts/generate_sample_run.py
wrote /Users/johnliu/orca/workspaces/finance-news-channel/issue-001-skeleton/runs/test/manifest.json

$ uv run python scripts/export_schema.py
wrote /Users/johnliu/orca/workspaces/finance-news-channel/issue-001-skeleton/src/common/contracts.schema.json
```

`runs/test/manifest.json` 路径：`<worktree>/runs/test/manifest.json`（不在库，`runs/*` 已被 `.gitignore` 排除，仅保留 `runs/.gitkeep`）。
内容摘要：顶层 `run_id="20261223T081500Z-a1b2c3"`、`date="2026-12-23"`、`timezone="Asia/Shanghai"`、`total_duration_sec=102.5`、`items` 5 条，每条含 `audio_path` / `audio_duration_sec` / `subtitle_path` / `image_paths`(2 张) / `card_path`，路径均指向 `runs/2026-12-23/20261223T081500Z-a1b2c3/...`。
同目录还生成 `runs/test/brief.json`（5 条示例新闻，`run_id` 与 manifest 一致）与 `runs/test/error.json`（仅在失败分支写入，见 `write_error`）。

---

## 2. 改动文件清单（27 个文件，+2871 / -1）

新增：
- `pyproject.toml` — uv 项目；deps `pydantic>=2.7,<3`、`pyyaml>=6.0`；dev 组 `pytest>=8.0`、`pytest-cov>=5.0`；`requires-python = ">=3.10"`；pytest 配置 `pythonpath = ["src", "."]`
- `.env.example` — 仅占位符：`LLM_API_KEY=`、`TTS_API_KEY=`、`IMAGE_API_KEY=`、`PUBLISH_TARGET=`
- `config.yaml` — `rss.feeds`(3 条真实财经 RSS) / `timezone: Asia/Shanghai` / `target_resolution: 1080x1920` / `news_count: 5` / `enabled.{ingest,digest,media,tts,render,pipeline}` 全 true / `retry.{max_attempts:3, backoff_seconds:5}` / `timeout_seconds: 30`
- `src/common/contracts.py` — Pydantic v2 契约（详见第 4 节）
- `src/common/contracts.schema.json` — 由 `model_json_schema()` 导出的 JSON Schema 契约（332 行）
- `src/common/config.py` — 加载并校验 `config.yaml` + `.env`
- `src/common/paths.py` — run_id 生成、运行目录隔离、`write_json` / `read_json` / `write_error`
- `src/common/fixtures.py` — 手写假数据（无网络、无真实 API）
- `src/common/__init__.py` — 统一导出
- `src/{ingest,digest,media,tts,render,pipeline}/__init__.py` — 空包骨架
- `scripts/generate_sample_run.py`、`scripts/export_schema.py`
- `runs/.gitkeep`
- `tests/test_config.py`、`tests/test_contracts.py`、`tests/test_fixtures.py`、`tests/test_paths.py`、`tests/test_raw_items.py`、`tests/test_run_isolation.py`
- `README.md`、`uv.lock`

修改：
- `.gitignore` — 原写法 `runs/` 会把整个目录排除，`!runs/.gitkeep` 无法重新包含（Git 不会再进入被排除的目录），改为 `runs/*` + `!runs/.gitkeep`；另补 `.coverage` / `.coverage.*` / `htmlcov/` 忽略项。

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
| `title` | str | 是（非空） |
| `narration` | str | 是（非空） |
| `image_keywords` | list[str] | 是（非空列表） |
| `source_name` | str | 是（非空） |
| `source_url` | str | 是（必须 http/https 合法 URL） |
| `published_at` | datetime \| None | 否 |
| `summary` | str \| None | 否 |
| `image_urls` | list[str] | 否 |

### AssetManifest
| 字段 | 类型 | 必填 |
|---|---|---|
| `run_id` / `date` / `timezone` | str | 是 |
| `total_duration_sec` | float | 是 |
| `items` | list[ManifestItem] | 是，数量与 BriefScript 一致（同一 `NEWS_COUNT` 常量） |

### ManifestItem
`audio_path`(str, 是) / `audio_duration_sec`(float > 0, 是) / `subtitle_path`(str, 是) / `image_paths`(list[str], 是) / `card_path`(str, 是)

### RawItems / RawItem（额外提供，给后续 #2 ingest 模块用）
`RawItems`: `run_id` / `date` / `timezone` / `items`（均为必填）；`RawItem`: `title` / `url`(必须 http/https) / `source_name` 必填，`published_at` / `summary` 可选。

工具函数：`BriefScript.from_dict/from_json/from_file/dump_json/to_dict`、`AssetManifest.*` 同款、`build_schema()`、`export_schema(path)`、`write_error(directory, run_id, stage, message)`（写 `error.json`，含 `run_id`/`stage`/`message`/`timestamp`）。

---

## 4. 测试覆盖对照（`uv run pytest -q` → 73 passed）

| 验收要求 | 对应用例 |
|---|---|
| 缺字段 → 失败且报错指出缺哪个字段 | `test_missing_required_item_field_is_rejected[narration/source_url/title/source_name]`、`test_missing_top_level_field_is_rejected`、`test_missing_manifest_item_field_is_rejected`（均断言错误信息含字段名） |
| 超过 5 条 → 拒绝 | `test_more_than_five_items_is_rejected` |
| 少于 5 条 → 拒绝 | `test_fewer_than_five_items_is_rejected` |
| source_url 非 http/https → 拒绝 | `test_non_http_source_url_is_rejected[ftp/file/javascript/无 scheme/`//example.com]`（5 个参数） |
| 合法 BriefScript → 通过 | `test_valid_briefscript_passes` |
| 合法 AssetManifest → 通过并落盘 | `test_valid_assetmanifest_passes`、`test_manifest_can_be_written_to_disk` |
| run_id 隔离 | `tests/test_run_isolation.py`（3 条）+ `tests/test_paths.py`（10 条） |
| config.yaml 校验 | `tests/test_config.py`（13 条） |
| .env.example 无真实密钥 | `test_env_example_has_no_real_secrets` |
| schema 文件与模型一致 | `test_schema_file_is_up_to_date` |

---

## 5. 我没做 / 存疑的部分（如实说明）

1. **只在本 worktree 分支提交，没有 push，也没有合并回 `main`** —— 按硬性约束执行，需要协调者决定何时合并。
2. **RSS 源没验证过可达性**：`config.yaml` 里 3 条 RSS（WSJ Markets、FT中文网、Reuters 中文）是我按记忆写的，**未联网抓取验证**，可能已失效或改版。Issue #1 阶段本来就不抓取，但 #2 实现 ingest 时必须重新核对，否则可能整期取不到数据。
3. **`RawItems` 契约是我自行扩展的**：Issue 原文没要求，是我预留给 #2 ingest 模块的（title/url/source_name/published_at/summary）。字段命名若与后续 issue 规划冲突，改起来成本很低，但下游如果已经按别的命名写测试会不一致。
4. **`.env` 加载是手写的极简解析器**，没有装 `python-dotenv`（按"能不装就不装"）。它只支持 `KEY=VALUE`、`#` 注释、去掉引号，**不支持** `export` 前缀、多行值、变量插值——如果后面 .env 变复杂需要换成 dotenv。
5. **`published_at` 用 `datetime` 解析**，naive 时间会被当成无时区；`date`/`timezone` 是裸 str，没有强制与 `Asia/Shanghai` 联动校验（时区合法性用 `zoneinfo` 检查，跨日期换算留给上层）。
6. **覆盖产物没有做阈值卡口**：实测 `uv run pytest -q --cov=src/common` → `TOTAL 399 stmts / 40 miss / 90%`（contracts.py 86%、config.py 95%、paths.py 95%、fixtures.py 89%）。pytest 里**没有**加 `--cov-fail-under`，也不打算加——覆盖率不是本 issue 的验收项，避免误伤后续 issue。
7. **`runs/test/` 这个固定目录名**是我按 issue 原文写的（"生成 runs/test/manifest.json"），与 `runs/<date>/<run_id>/` 的真实运行目录结构不是同一套；测试目录只是验收快照，不是运行时产物。
8. **没有做任何端到端流水线**：ingest/digest/media/tts/render 六个包都是空的 `__init__.py`，只搭了骨架，符合 Issue #1 范围。