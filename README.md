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

### extra="ignore"的设计决策

所有模型使用 ConfigDict(extra="ignore")，未知字段静默丢弃。原因：
1. **工具兼容性**：下游工具（如 Python/pydantic、Node/ajv）对 extra 行为配置各异，统一为 ignore 避免在迁移中因未知字段抛出异常。
2. **契约演进友好**：上游增加新可选字段时不会破坏已部署的解析端；扩展点由字段名和文档约定，而非强制禁止额外字段。
3. **当前无安全风险**：unknown fields 不参与任何业务逻辑，仅作为"未来可能使用的槽位"存在；若需强校验，可在将来迁移至 extra="forbid"时批量审查这些字段的语义后再决定保留还是删除。

选择理由总结：在初期工具链兼容性优先阶段，extra="ignore"比"forbid"更稳妥；后续可在稳定后考虑迁移为 forbid。
