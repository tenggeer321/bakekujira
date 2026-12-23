# 财经新闻短视频自动生成流水线

把财经 RSS 新闻变成可发布的竖屏短视频：抓取 → 选题成稿 → 素材 → 配音 → 渲染 → 发布。

## 目录结构

```
src/
  common/      数据契约（BriefScript / AssetManifest）、配置加载、run_id 与运行目录工具
  ingest/      RSS 抓取
  digest/      选题与口播稿生成
  media/       配图 / 卡片图素材
  tts/         配音与字幕
  render/      视频渲染
  pipeline/    编排
runs/          运行产物：runs/<date>/<run_id>/（不入库）
tests/         单元测试
```

## 环境

```sh
uv venv .venv
uv sync --group dev
```

## 测试

```sh
uv run pytest
```

## 生成示例产物（假数据，不联网）

```sh
uv run python -m common.fixtures
# -> runs/test/manifest.json
```

## 配置

- `config.yaml`：RSS 源、时区、分辨率、各阶段开关、重试参数等。
- `.env`：密钥（`LLM_API_KEY` / `TTS_API_KEY` / `IMAGE_API_KEY` / `PUBLISH_TARGET`），
  只放占位符，真实密钥不入库。参考 `.env.example`。

## 数据契约

模块之间只通过 JSON 文件通信，每个产物都带 `run_id`，落在 `runs/<date>/<run_id>/` 下。
JSON Schema 契约见 `src/common/contracts.schema.json`。
