"""macOS `say` 本地 TTS 实现。

Issue #4: 配音与逐句字幕对齐模块。
- 使用 say --file-format=WAVE 生成中文音频（离线、可复现）。
- 支持句子切分（保留小数点，不切碎数字）。
"""

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .provider_base import TTSProvider, TTSResult, TTSProviderError


@dataclass
class SentenceSegment:
    """句子切片：每句的原文。"""

    text: str
    estimated_duration_sec: float


class SayTTSProvider(TTSProvider):
    """macOS `say` 本地 TTS 实现：离线、可复现。

    逐句合成音频文件后，读取每个 WAV 的真实时长用于 SRT 精确对齐。
    """

    DEFAULT_VOICE = "Flo"  # macOS say 默认中文女声
    SAY_CMD = "say --file-format=WAVE --data-format=LEI16@22050 -o"

    def __init__(self, voice: str | None = None) -> None:
        self.voice = voice or self.DEFAULT_VOICE

    def synthesize(self, text: str, out_dir: Path) -> TTSResult:
        """合成音频文件，并返回逐句 SRT。

        每句单独合成，然后合并为单个 audio.wav。
        SRT 的时间轴基于实际测量的音频时长（精确对齐）。
        """
        if not isinstance(text, str) or not text.strip():
            raise TTSProviderError("文本为空或不合法")

        segments = self._split_sentences(text)  # 按句号切分（保留小数点）
        audio_files: list[Path] = []
        segment_durations: list[float] = []

        for i, seg in enumerate(segments):
            file_path = out_dir / f"sent_{i:04d}.wav"
            success = self._run_say(seg.text, str(file_path))
            if not success:
                raise TTSProviderError(f"say 合成失败：{seg.text[:50]}")
            audio_files.append(file_path)
            # Measure real duration from the WAV file
            dur = self._read_wav_duration(file_path)
            segment_durations.append(dur)

        out_audio = out_dir / "audio.wav"
        self._merge_wavs(audio_files, str(out_audio))

        total_duration = sum(segment_durations)
        subtitle_segments: list[dict[str, str | float]] = []
        current_start_sec = 0.0

        # SRT 逐句起始时间基于实际累计时长（精确对齐）
        for i, seg in enumerate(segments):
            start_sec = current_start_sec
            duration_this_seg = segment_durations[i]
            end_sec = current_start_sec + duration_this_seg
            subtitle_segments.append(
                {
                    "text": seg.text,
                    "start_sec": start_sec,
                    "end_sec": end_sec,
                }
            )
            current_start_sec += duration_this_seg

        out_srt = out_dir / "subtitle.srt"
        self._write_srt_file(out_srt, subtitle_segments)

        return TTSResult(
            audio_path=out_audio,
            audio_duration_sec=total_duration,
            subtitle_segments=subtitle_segments,
        )

    def _split_sentences(self, text: str) -> list[SentenceSegment]:
        """按中文句号、感叹号、问号切分句子，保留小数点不被误切。

        使用正则表达式识别句子边界（只认中文标点：。！？）
        英文标点 !?. 不作为断句符。
        """
        if not isinstance(text, str):
            raise TTSProviderError("文本类型错误")

        sentences: list[SentenceSegment] = []
        
        # Split by Chinese sentence terminators: 。！？\u3002\u3001\u3003
        # Use regex to find all terminators and split accordingly
        # This handles cases like "abc。def.ghi" correctly
        terminator_re = r'[。！？] |\u3002|\u3001|\u3003'
        
        # Split the text by terminators, keeping delimiters
        parts = re.split(terminator_re, text)
        
        current = ""
        for i, part in enumerate(parts):
            if not part.strip():
                continue
            
            # Accumulate text between terminators
            # A terminator should be added AFTER the previous segment, NOT as part of this new segment
            # We already removed terminators during split, so we add them back manually
            if i > 0:  # Not the first part, need to check if we need to re-add a period
                current += "。"
            
            current += part

            if current.strip():
                sentences.append(SentenceSegment(
                    text=current.strip(),
                    estimated_duration_sec=len(current) * 0.15
                ))
                current = ""

        return sentences

    def _run_say(self, text: str, output_path: str) -> bool:
        """调用 macOS `say` 合成 WAV 文件。"""
        if not isinstance(text, str):
            raise TTSProviderError("文本类型错误")

        cmd = [
            "say",
            "--file-format=WAVE",
            "--data-format=LEI16@22050",
            "-o",
            output_path,
            text,
        ]

        try:
            result = subprocess.run(
                cmd, check=True, capture_output=True, timeout=300
            )
            return result.returncode == 0
        except subprocess.CalledProcessError as e:
            raise TTSProviderError(f"say 执行失败：{e.stderr.decode('utf-8', errors='replace')}") from None
        except subprocess.TimeoutExpired:
            raise TTSProviderError("say 合成超时")

    def _merge_wavs(self, files: list[Path], out_path: str) -> None:
        """合并多个 WAV 文件为单个（通过 wave concat）。"""
        if not files or not Path(out_path).parent.exists():
            raise TTSProviderError("WAV 文件或输出目录不存在")

        import wave

        # Read first file to get parameters, then set before writing any frames
        with wave.open(str(files[0]), "rb") as w:
            nchannels = w.getnchannels()
            framerate = w.getframerate()
            sampwidth = w.getsampwidth()

        with wave.open(out_path, "wb") as out:
            # Set parameters BEFORE writing any frames
            out.setnchannels(nchannels)
            out.setsampwidth(sampwidth)
            out.setframerate(framerate)

            for inp in files:
                with wave.open(str(inp), "rb") as w:
                    nframes = w.getnframes()
                    frames = w.readframes(nframes)

                out.writeframes(frames)

    def _read_wav_duration(self, path: Path) -> float:
        """读取 WAV 文件的真实时长。"""
        import wave

        with wave.open(str(path), "rb") as w:
            nframes = w.getnframes()
            framerate = w.getframerate()
            if framerate == 0:
                return 0.0
            return float(nframes) / framerate

    def _write_srt_file(self, path: Path, segments: list) -> None:
        """生成 SRT 字幕文件（按给定时间轴）。"""
        if not segments:
            raise TTSProviderError("无有效分段数据")

        lines = []
        for i, seg in enumerate(segments):
            start_ms = int(seg["start_sec"] * 1000)
            end_ms = int(seg["end_sec"] * 1000)

            # Format with comma as decimal separator (SRT standard), ensure 2-digit for all fields
            def fmt_time(ms):
                total_seconds = ms // 1000
                milliseconds = ms % 1000
                hh = total_seconds // 3600
                mm = (total_seconds % 3600) // 60
                ss = total_seconds % 60
                return "{:02d}:{:02d}:{:02d},{:03d}".format(hh, mm, ss, milliseconds)

            lines.append(str(i + 1))
            lines.append("{} --> {}".format(fmt_time(start_ms), fmt_time(end_ms)))
            lines.append(seg["text"])
            lines.append("")

        content = "\n".join(lines)
        path.write_text(content, encoding="utf-8")
