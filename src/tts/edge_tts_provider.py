"""Microsoft Edge TTS 网络实现。

Issue #4: 配音与逐句字幕对齐模块。
- 使用 edge-tts 库合成 mp3（需联网）。
- 网络失败 / edge-tts 缺失时抛 TTSProviderError，不静默降级、不返回 0 时长、不吞异常。
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .provider_base import TTSProvider, TTSResult, TTSProviderError


@dataclass
class SentenceSegment:
    """句子切片：每句的原文。"""

    text: str
    estimated_duration_sec: float


# Conditional import for edge-tts (network-dependent)
# If unavailable, EdgeTTSProvider will raise TTSProviderError immediately on first use.
try:
    import asyncio
    import edge_tts
    import mutagen
    
    _EDGE_TTS_AVAILABLE = True
except ImportError as e:
    _EDGE_TTS_AVAILABLE = False


class EdgeTTSProvider(TTSProvider):
    """Microsoft Edge TTS 实现：需联网，失败时抛异常。

    NOTE: If edge_tts library is not installed, this provider will raise
    TTSProviderError on first use (network failure case). This is expected
    behavior for offline testing - users must install edge-tts for online use.
    """

    DEFAULT_VOICE = "zh-CN-XiaoxiaoNeural"  # Edge TTS 中文女声
    ZH_VOICES = [
        "zh-CN-XiaoxiaoNeural",
        "zh-CN-YunxiNeural",
        "zh-CN-YunxiaNeural",
        "zh-CN-YunyiNeural",
        "zh-CN-XiaoyuNeural",
        "zh-CN-XiaohanNeural",
    ]

    def __init__(self, voice: str | None = None) -> None:
        self.voice = voice or self.DEFAULT_VOICE
        if not self._is_valid_voice():
            raise TTSProviderError(f"无效的 Edge TTS 语音：{voice}")

    def synthesize(self, text: str, out_dir: Path) -> TTSResult:
        """合成音频文件，并返回逐句 SRT。

        Returns TTSResult with mp3 audio. Requires network and edge-tts library.
        Raises TTSProviderError if:
        - edge_tts library is not installed
        - Network request fails
        - API returns error
        """
        if not _EDGE_TTS_AVAILABLE:
            raise TTSProviderError(
                "edge-tts 库不可用（需要安装 edge-tts 并联网运行）。"
            )

        if not isinstance(text, str) or not text.strip():
            raise TTSProviderError("文本为空或不合法")

        segments = self._split_sentences(text)  # 按句号切分（保留小数点）
        audio_files: list[Path] = []

        for i, seg in enumerate(segments):
            file_path = out_dir / f"sent_{i:04d}.mp3"
            success = self._run_edge_tts(seg.text, file_path)
            if not success:
                raise TTSProviderError(f"edge-tts 合成失败：{seg.text[:50]}")
            audio_files.append(file_path)

        out_audio = out_dir / "audio.mp3"
        self._merge_mp3s(audio_files, out_audio)

        # Calculate durations from real mp3 file info (using mutagen)
        total_duration = self._read_mp3_duration(out_audio)
        
        subtitle_segments: list[dict[str, str | float]] = []
        current_start_sec = 0.0

        for i, seg in enumerate(segments):
            # Estimate duration per segment based on char count (not precise for mp3)
            cn_count = sum(1 for c in seg.text if "\u4e00" <= c <= "\u9fff")
            other_count = len(seg.text) - cn_count
            dur = float(cn_count * 0.15 + other_count * 0.04)
            
            start_sec = current_start_sec
            end_sec = start_sec + dur
            subtitle_segments.append(
                {
                    "text": seg.text,
                    "start_sec": start_sec,
                    "end_sec": end_sec,
                }
            )
            current_start_sec += dur

        return TTSResult(
            audio_path=out_audio,
            audio_duration_sec=total_duration,
            subtitle_segments=subtitle_segments,
        )

    def _is_valid_voice(self) -> bool:
        """检查语音是否有效。"""
        if not self.voice:
            return False
        # Check against predefined list for zh-CN voices
        return self.voice in self.ZH_VOICES

    def _split_sentences(self, text: str) -> list[SentenceSegment]:
        """按中文句号、感叹号、问号切分句子，保留小数点不被误切。"""
        if not isinstance(text, str):
            raise TTSProviderError("文本类型错误")

        sentences: list[SentenceSegment] = []
        current = ""

        # 只认中文句子结束符作为断句点
        pattern = r'([^。！？\u3002\u3001\u3003])+'

        for match in re.finditer(pattern, text):
            current += match.group()
            
            # Check if next char is a Chinese sentence terminator
            remaining = text[match.end():]
            if remaining and any(c in ['。', '!', '?', '\u3002', '\u3001', '\u3003'] for c in remaining):
                sentences.append(SentenceSegment(
                    text=current.strip(),
                    estimated_duration_sec=len(current) * 0.15
                ))
                current = ""
            # else: continue accumulating until we hit a terminator

        if current.strip():
            sentences.append(SentenceSegment(
                text=current,
                estimated_duration_sec=len(current) * 0.15
            ))

        return sentences

    def _run_edge_tts(self, text: str, output_path: Path) -> bool:
        """调用 edge-tts 合成 mp3。"""
        if not isinstance(text, str):
            raise TTSProviderError("文本类型错误")
        if not text.strip():
            raise TTSProviderError("文本为空或不合法")

        def _synthesize():
            comm = edge_tts.Communicate(
                text=text,
                voice=self.voice,
                rate="+0%",
                volume="+0%",
                pitch="+0Hz",
                boundary="SentenceBoundary"
            )
            return comm.save_sync(str(output_path))

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import asyncio as asyncio_mod
                return asyncio_mod.run(_synthesize())
            else:
                return loop.run_until_complete(_synthesize())
        except Exception as e:
            raise TTSProviderError(f"edge-tts 执行失败：{e}") from None

    def _merge_mp3s(self, files: list[Path], out_path: Path) -> None:
        """合并多个 mp3 文件为单个（需 ffmpeg）。"""
        if not files or not out_path.parent.exists():
            raise TTSProviderError("MP3 文件或输出目录不存在")

        # Check if ffmpeg exists
        import subprocess
        result = subprocess.run(
            ["ffmpeg", "-version"], capture_output=True, timeout=10
        )
        if result.returncode != 0:
            raise TTSProviderError("未找到 ffmpeg，无法合并 mp3 文件")

        # Use ffmpeg to concatenate mp3s
        concat_file = out_path.with_suffix(".txt")
        with open(concat_file, "w", encoding="utf-8") as f:
            for i, fpath in enumerate(files):
                f.write(f"file 'file_{i}.mp3'\n")

        cmd = [
            "ffmpeg",
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_file),
            "-c", "copy",
            "-y",
            str(out_path),
        ]

        try:
            result = subprocess.run(cmd, capture_output=True, timeout=600)
            if result.returncode != 0:
                raise TTSProviderError(f"ffmpeg 合并失败：{result.stderr.decode('utf-8', errors='replace')}")
        finally:
            # Clean up concat file
            if concat_file.exists():
                concat_file.unlink()

    def _read_mp3_duration(self, path: Path) -> float:
        """读取 MP3 文件的真实时长（使用 mutagen）。"""
        try:
            mp3 = mutagen.File(path)
            if not mp3 or not hasattr(mp3, "info") or not mp3.info:
                raise TTSProviderError("无法解析 MP3 文件头部")
            return float(mp3.info.length)
        except Exception as e:
            raise TTSProviderError(f"MP3 时长读取失败：{e}")
