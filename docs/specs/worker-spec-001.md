实现 Issue #1「项目骨架、数据契约与配置管理」。

仓库：finance-news-channel（Orca repo id 07527421-59ef-40ad-bdb3-ee0322cbc413，路径 /Users/johnliu/Programs/finance-news-channel）
Issue 原文：docs/issues/001-项目骨架-数据契约与配置管理.md（已存在，先读一遍）

## 你的任务（写代码，不下"完成"结论，正确性由测试 bot 判定）

1. 环境
   - 用 uv 建虚拟环境（`uv venv .venv`），依赖装到 .venv：pydantic v2、pyyaml、pytest、pytest-cov
   - 加 pyproject.toml 声明依赖与 pytest 配置；用 `uv run pytest` 跑测试
   - Python >= 3.10

2. 目录结构（每个包都要有 __init__.py）
   - src/ingest/、src/digest/、src/media/、src/tts/、src/render/、src/pipeline/
   - src/common/ 放数据契约与配置加载
   - runs/ 目录（放 .gitkeep；运行产物按日期/run_id 生成，不要提交产物）
   - tests/

3. 数据契约（src/common/contracts.py，用 Pydantic v2）
   - BriefScript：顶层含 run_id、date、timezone、news_count(=5)、items
     - items 长度**恰好 5**（少于 5 或多于 5 都要校验失败）
     - 每条 NewsItem：title、narration、image_keywords(list[str]，非空)、source_name、source_url 必填非空；source_url 必须是 http/https 合法 URL
     - 可选：published_at、summary、image_urls
   - AssetManifest：顶层含 run_id、date、timezone、total_duration_sec、items
     - 每条 ManifestItem：audio_path、audio_duration_sec(>0)、subtitle_path、image_paths(list[str])、card_path
     - items 数量必须与 BriefScript 一致（校验用同一个常量）
   - 提供 `src/common/contracts.schema.json`（由 Pydantic model_json_schema 导出），作为 JSON Schema 契约
   - 额外提供 from_json / dump_json 之类的最小工具函数即可，别过度设计

4. 配置
   - config.yaml（仓库根目录）：至少包含
     - rss.feeds[]（RSS 列表，给 2-3 条示例真实财经 RSS）
     - timezone: Asia/Shanghai
     - target_resolution: 1080x1920
     - news_count: 5
     - enabled: 段（ingest/digest/media/tts/render/pipeline 各一个开关，默认 true）
     - retry: {max_attempts: 3, backoff_seconds: 5}
     - timeout_seconds: 30
   - .env.example：只放占位符与注释（如 LLM_API_KEY=、TTS_API_KEY=、IMAGE_API_KEY=、PUBLISH_TARGET=），**不得包含任何真实密钥**
   - src/common/config.py：用 pydantic 校验并加载 config.yaml + .env（python-dotenv 可选，能不装就不装）

5. run_id 隔离
   - 工具函数生成 run_id 与运行目录：runs/<date>/<run_id>/，run_id 形如 20261223T081500Z-<6位随机>
   - 所有产物 JSON 都要带 run_id
   - 模块间只通过 JSON 文件通信；失败写 error.json（含 run_id、stage、message）

6. 假数据 + 验收
   - 提供假数据样例（src/common/fixtures.py 或 tests/fixtures 里的 JSON），用于校验 Schema
   - **必须用假数据真实跑一遍并生成 runs/test/manifest.json**（该文件不入库，因为 runs/ 在 .gitignore；但要把它生成出来并在报告中说明路径和内容摘要）
   - 单元测试 tests/ 至少覆盖：
     - 缺字段（如缺 narration / source_url）→ 校验失败且报错信息能指出缺哪个字段
     - 超过 5 条 → 拒绝
     - 少于 5 条 → 拒绝
     - source_url 非 http/https → 拒绝
     - 合法 BriefScript → 通过
     - 合法 AssetManifest → 通过并能落盘
   - pytest 全绿

## 硬性约束
- 不要联网抓真实 RSS、不要调用任何真实外部 API、不要写任何真实密钥
- 不要 git push；改完提交到你的工作分支，commit message 写清楚（例：feat: implement issue #1 skeleton, contracts and config）
- 不要修改仓库外的任何文件
- 不要改 docs/issues/001-*.md 原文

## 交付报告里必须写清（缺一不可）
- 实际执行的命令与真实输出摘要（pytest 的通过数/失败数、生成 runs/test/manifest.json 的命令）
- 改动文件清单
- 契约字段一览（BriefScript / AssetManifest）
- 你没做/存疑的部分（如实写，不要粉饰）
