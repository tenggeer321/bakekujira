"""TTS Provider 抽象定义与实现。

Issue #4：配音与逐句字幕对齐模块。
- TTSProvider: 统一接口，返回 audio_path + duration_sec + subtitle_segments（逐句切分）
- LocalCommandProvider: 走本地可执行命令（如 macOS say）
- EdgeTTSProvider: 走 Microsoft Edge TTS 服务，网络失败时抛 TTSProviderError

依赖注入优先：provider 实例通过参数传入，不在模块里写死全局单例。
"""

from __future__ import annotations

import os
import subprocess
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Sequence


class TTSProviderError(Exception):
    """TTS 合成失败：edge-tts 缺失 / 网络失败 / 可执行命令不可用等。

    offline_strategy: edge provider 在网络失败时抛此异常，不静默降级、不返回 0 时长、不吞异常。
    """

    pass


@dataclass
class TTSResult:
    """TTS 合成结果：音频路径 + 时长 + 逐句字幕信息。"""

    audio_path: Path
    audio_duration_sec: float
    subtitle_segments: Sequence[dict[str, str | float]]


class SentenceSegment(Protocol):
    """句子切片协议：每句的原文与预期时长估算。

    Note: 本模块为 offline-first，duration_sec 来自真实音频测量而非估算。
    """

    text: str
    estimated_duration_sec: float


class TTSProvider(ABC):
    """TTS Provider 抽象基类 / 协议。"""

    @abstractmethod
    def synthesize(self, text: str, out_dir: Path) -> TTSResult:
        """合成音频文件。

        Args:
            text: 要合成的文本。
            out_dir: 输出目录。

        Returns:
            TTSResult: audio_path + duration_sec + subtitle_segments（逐句切分）。
        """
        pass
