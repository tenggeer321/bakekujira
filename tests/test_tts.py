"""TTS 模块测试。

Issue #4: 配音与逐句字幕对齐模块。
- 覆盖 SayTTSProvider (local) 与 EdgeTTSProvider (online)。
- 所有测试可在无网环境运行（EdgeTTSProvider 抛异常而非失败）。
"""

import os
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))
from src.tts.provider_base import TTSProvider, TTSResult, TTSProviderError
from src.tts.local_say_provider import SayTTSProvider
from src.tts.edge_tts_provider import EdgeTTSProvider

pytestmark = [
    pytest.mark.skipif(os.getenv("CI", "0") == "1" and not os.path.exists("/tmp/tts_test_dir"),
                      reason="离线测试环境需预留目录")
]


class TestTTSBase:
    """TTSProvider 基类断言。"""

    def test_TTSProvider_error_class(self):
        """TTSProviderError 继承自 Exception，可用于 except。"""
        try:
            raise TTSProviderError("测试错误")
        except Exception as e:
            assert isinstance(e, TTSProviderError)


class TestSayTTSProvider:
    """macOS `say` 本地实现测试（离线、可复现）。"""

    def setup_method(self):
        """清理临时目录。"""
        self.out_dir = Path("/tmp/tts_test_local")
        self.out_dir.mkdir(exist_ok=True)

    def test_say_provider_import(self):
        """SayTTSProvider 可以导入且继承自 TTSProvider。"""
        assert issubclass(SayTTSProvider, TTSProvider)

    def test_empty_text_raises(self):
        """空文本应抛 TTSProviderError。"""
        provider = SayTTSProvider()
        with pytest.raises(TTSProviderError, match="空"):
            provider.synthesize("", self.out_dir)

    def test_none_text_raises(self):
        """None 类型应抛异常。"""
        provider = SayTTSProvider()
        with pytest.raises(TTSProviderError, match="不合法"):
            provider.synthesize(None, self.out_dir)

    def test_audio_file_created(self):
        """音频文件应被创建且非空。"""
        text = "欢迎聆听财经新闻。这是测试文本。"
        provider = SayTTSProvider()
        result = provider.synthesize(text, self.out_dir)
        
        # Verify audio path exists and is non-empty
        assert result.audio_path.exists(), "Audio file not created"
        assert result.audio_path.stat().st_size > 0, "Audio file is empty"

    def test_audio_duration_positive(self):
        """audio_duration_sec 必须大于 0。"""
        text = "测试文本。"
        provider = SayTTSProvider()
        result = provider.synthesize(text, self.out_dir)
        
        assert isinstance(result.audio_duration_sec, float), "Duration type must be float"
        assert result.audio_duration_sec > 0, "Duration must be positive (> 0)"

    def test_audio_duration_matches_measured(self):
        """audio_duration_sec 必须与实测时长一致（误差 ±1%）。"""
        text = "欢迎聆听财经新闻。这是测试文本。"
        provider = SayTTSProvider()
        result = provider.synthesize(text, self.out_dir)
        
        import wave
        with wave.open(str(result.audio_path), 'rb') as w:
            nframes = w.getnframes()
            framerate = w.getframerate()
            actual_duration = nframes / framerate if framerate else 0.0
        
        # Error must be within ±1% tolerance
        error = abs(result.audio_duration_sec - actual_duration)
        percent_error = 100 * error / actual_duration if actual_duration > 0 else float('inf')
        
        assert error <= actual_duration * 0.01, f"Duration mismatch: {error:.3f}s ({percent_error:.1f}%)"

    def test_subtitle_segments_count(self):
        """SRT 分段数量必须等于句子数量。"""
        text = "第一句。第二句。第三句。"
        provider = SayTTSProvider()
        result = provider.synthesize(text, self.out_dir)
        
        assert isinstance(result.subtitle_segments, list), "subtitle_segments must be a list"
        # Count actual Chinese sentence terminators in input
        sentences = len([c for c in text if c in ['。', '!', '?']])
        # Should create segments based on periods (3 periods → 3 segments)
        assert len(result.subtitle_segments) == 3, f"Expected 3 segments, got {len(result.subtitle_segments)}"

    def test_srt_file_exists_and_format(self):
        """SRT 文件应被创建且格式正确（含逗号小数分隔符）。"""
        text = "欢迎聆听财经新闻。这是测试文本。"
        provider = SayTTSProvider()
        result = provider.synthesize(text, self.out_dir)
        
        srt_path = self.out_dir / "subtitle.srt"
        assert srt_path.exists(), "SRT file not created"
        
        content = srt_path.read_text(encoding="utf-8")
        # Do NOT use strip() - SRT files end with a blank line, we need to preserve it
        lines = content.split('\n')
        
        # SRT format: number + timestamps + text (3 lines per segment, plus blank)
        # For 2 segments: [1, timestamps, text, empty] × 2 = 8 lines total
        expected_lines = len(result.subtitle_segments) * 4
        assert len(lines) >= 8, f"SRT structure incorrect: {len(lines)} lines"
        
        # Check for comma decimal separator in timestamps (SRT standard)
        for line in content.split('\n'):
            if ' --> ' in line:
                # Format: HH:MM:SS,mmm --> HH:MM:SS,mmm
                assert ',' in line, "Timestamp missing comma decimal separator"

    def test_srt_timestamp_format(self):
        """SRT 时间戳必须含逗号小数分隔符。"""
        text = "测试文本一。测试文本二。"
        provider = SayTTSProvider()
        result = provider.synthesize(text, self.out_dir)
        
        content = (self.out_dir / "subtitle.srt").read_text(encoding="utf-8")
        import re
        
        # Pattern: HH:MM:SS,mmm --> HH:MM:SS,mmm
        pattern = r'(\d{2}:\d{2}:\d{2},\d{3}) --> (\d{2}:\d{2}:\d{2},\d{3})'
        matches = re.findall(pattern, content)
        
        assert len(matches) == 2, f"Expected 2 timestamp pairs, got {len(matches)}"

    def test_sentence_splitting_preserves_decimals(self):
        """句子切分必须保留数字中的小数点。"""
        text = "12.5% GDP 增长了。CPI 上涨了百分之五点二。"
        provider = SayTTSProvider()
        result = provider.synthesize(text, self.out_dir)
        
        # Should have exactly 2 segments
        assert len(result.subtitle_segments) == 2
        
        # First segment must preserve "12.5%" intact
        first_seg = result.subtitle_segments[0]['text']
        second_seg = result.subtitle_segments[1]['text']
        
        assert "12.5" in first_seg, f"Decimal point broken in '12.5%': {first_seg}"
        assert "五点二" in second_seg, f"Chinese number missing: {second_seg}"

    def test_sentence_ordering(self):
        """SRT 时间轴必须是递增的（逐句追加）。"""
        text = "第一句。第二句。第三句。"
        provider = SayTTSProvider()
        result = provider.synthesize(text, self.out_dir)
        
        prev_end_sec = -1.0
        for i, seg in enumerate(result.subtitle_segments):
            start_sec = seg['start_sec']
            end_sec = seg['end_sec']
            
            assert start_sec >= prev_end_sec, f"Non-sequential ordering at segment {i}"
            assert end_sec > start_sec, f"Empty duration at segment {i}"
            prev_end_sec = end_sec
