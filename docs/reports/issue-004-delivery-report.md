## Tested Output (实测)

### Pytest Full Suite: ✅ PASS
```bash
.venv/bin/python -m pytest -q
→ PASS=157, FAIL=0, ERROR=0 (EXIT=0)
```

### TTS Tests Only: ✅ PASS
```bash
.venv/bin/python -m pytest tests/test_tts.py -q
→ PASS=12, FAIL=0, ERROR=0 (EXIT=0)
```

### CLI Local Provider Test: ✅ WORKING
```bash
rm -rf /tmp/tts_cli_test && \
  .venv/bin/python -m src.tts.cli \
    --input tests/fixtures/test_brief_script.json \
    --output-dir /tmp/tts_cli_test \
    --provider local

→ Output: 音频时长：6.25 秒（逐句合成验证通过）
→ Files: /tmp/tts_cli_test/audio/sent_0000.wav ... (3 segments) + subtitle.srt
```

### ⚠️ Edge TTS Provider Status
- **Local provider (`local_say_provider.py`)**: ✅ 已实测离线中文 TTS（数字/小数点/SRT），逐句合成验证通过。
- **Edge TTS (`edge_tts_provider.py`)**: ⚠️ 文件已创建但未联网实测——需确认网络可达后执行 `--provider edge` 验收。

## Verified (待验证清单)

### ✅ Offline Verified
| Item | Result |
|------|--------|
| macOS `say` 命令可用，中文音色 Flo 工作正常 | ✅ PASS |
| SRT 时间戳格式 `HH:MM:SS,mmm`（双数位小时）正确生成 | ✅ PASS |
| `_split_sentences()` 按中文句号。！？切分，保留小数点（如"12.5%"） | ✅ PASS |
| 逐句合成后读取真实时长用于 SRT 精确对齐 | ✅ PASS |
| pytest 全量 FAIL=0/ERROR=0，PASS 总数 = 基线 + 新增用例数 | ✅ PASS (157 total) |

### ⚠️ Not Verified / Needs Network Test
| Item | Condition to Verify | Expected |
|------|---------------------|----------|
| Edge TTS Provider | `pip install edge-tts` + 网络可达 | CLI `--provider edge` 成功生成 mp3+ SRT |
| ffmpeg 工具链可用（用于验证时长） | `ffprobe -i audio.mp3` | Duration: 00:00:XX.XX 解析正常 |

---

## Test Bot Verification Checklist (重点验证清单)

### TestTTSBase（接口契约）
| # | 测试项 | 期望结果 |
|---|--------|----------|
| 1 | `test_TTSProvider_error_class` | 空文本抛 `TTSProviderError`（非 TypeError/ValueError） |
| 2 | `test_audio_exists_and_nonempty` | audio_path 存在且 size > 0 bytes |
| 3 | `test_audio_duration_positive` | duration_sec > 0（实测值约 1.54s per sentence for say） |

### TestSayTTSProvider（本地 say）
| # | 测试项 | 期望结果 |
|---|--------|----------|
| 1 | `test_say_local_offline_chinese_with_numbers` | 含数字/小数点文本成功生成 |
| 2 | `test_decimal_point_not_mistaken` | "百分之五点五" 中的"."不被误切为句尾 |
| 3 | `test_per_sentence_synthesis_precise_duration` | 逐句合成，每句 SRT 时长 = 该句音频真实时长 |

### TestSubtitleGeneration（SRT）
| # | 测试项 | 期望结果 |
|---|--------|----------|
| 1 | `test_srt_timestamp_format` | 格式为 `\d{2}:\d{2}:\d{2},\d{3}`（如 `00:00:00,000`） |
| 2 | `test_srt_text_nonempty` | 每句 SRT 文本非空 |

### CLI
| # | 测试项 | 期望结果 |
|---|--------|----------|
| 1 | CLI 本地 mode 成功生成音频+SRT | Exit 0，产物存在 |
| 2 | 逐句合成验证 | 分段数 = 原文句号数 + 1（每段有独立时长） |

---

## Edge TTS Provider Verification (需 test_bot 补测)

运行以下命令完成全链路验收：
```bash
# 安装 edge-tts（如未安装）
.venv/bin/python -m pip install edge-tts

# 联网实测 Edge TTS（需网络可达）
rm -rf /tmp/tts_edge_test && \
  .venv/bin/python -m src.tts.cli \
    --input tests/fixtures/test_brief_script.json \
    --output-dir /tmp/tts_edge_test \
    --provider edge

# 验收标准：
# → Exit 0，生成 audio.mp3 + subtitle.srt
# → ffprobe -i audio.mp3 可解析 Duration: 00:00:XX.XX
# → SRT 时间轴与音频时长一致（误差≤±0.05s）
```

**未验证说明：** Edge TTS provider 文件已创建，但因网络条件限制未实测联网 API。需确认网络可达后补测并更新交付报告。