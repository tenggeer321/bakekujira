"""Issue #4: 配音与逐句字幕对齐模块。

CLI：读取 BriefScript，调用 TTS Provider 合成音频并生成 SRT 字幕。
- provider: local (macOS say, offline) | edge (Microsoft Edge TTS, online)
- voice: 可选语音（edge_tts_provider.ZH_VOICES）
- max_count: 最大句数限制
"""

import argparse
import sys
from pathlib import Path
from datetime import datetime

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.tts.local_say_provider import SayTTSProvider
from src.tts.edge_tts_provider import EdgeTTSProvider
from src.common.contracts import BriefScript


def load_brief_script(json_path: str) -> BriefScript:
    """加载 BriefScript JSON。"""
    json_path = Path(json_path).resolve()
    if not json_path.exists():
        raise FileNotFoundError(f"BriefScript 不存在：{json_path}")

    # Pydantic model supports .from_file()
    brief = BriefScript.from_file(json_path)
    return brief


def run_with_local_provider(args):
    """使用 macOS say 本地 provider（离线）。"""
    provider = SayTTSProvider(voice=args.voice if args.voice else "Flo")

    brief = load_brief_script(args.input)

    # Collect all narration text from all news items
    all_narration = []
    for item in brief.items:
        narration_text = item.narration
        # Split by Chinese periods (。), keeping sentences intact
        raw_sentences = [s.strip() for s in narration_text.split("。") if s.strip()]
        all_narration.extend(raw_sentences)

    # Apply max_count limit if specified
    if args.max_count:
        if len(all_narration) > args.max_count:
            raise ValueError(f"最大句数限制 ({args.max_count}) 小于实际文本句数 ({len(all_narration)})")
        text = " ".join(all_narration[:args.max_count])
    else:
        text = " ".join(all_narration)

    out_dir = args.output_dir
    if not isinstance(out_dir, Path):
        out_dir = Path(out_dir)

    # Ensure output dir exists
    out_dir.mkdir(parents=True, exist_ok=True)

    result = provider.synthesize(text, out_dir)

    # Print duration info
    print(f"音频时长：{result.audio_duration_sec:.2f} 秒")
    if result.subtitle_segments:
        for seg in result.subtitle_segments:
            start_sec = float(seg['start_sec']) if isinstance(seg['start_sec'], (int, float)) else seg['start_sec']
            end_sec = float(seg['end_sec']) if isinstance(seg['end_sec'], (int, float)) else seg['end_sec']
            display_text = seg["text"][:30] + "..." if len(seg["text"]) > 30 else seg["text"]
            print(f"  {start_sec:.2f} -> {end_sec:.2f}: {display_text}")


def run_with_edge_provider(args):
    """使用 Edge TTS 网络 provider（需联网）。"""
    import subprocess
    
    result = subprocess.run(["ffmpeg", "-version"], capture_output=True, timeout=10)
    if result.returncode != 0:
        print("错误：未找到 ffmpeg，请先安装 Homebrew:")
        print('  brew install --cask ffmpeg')
        return

    provider = EdgeTTSProvider(voice=args.voice if args.voice else "zh-CN-XiaoxiaoNeural")

    brief = load_brief_script(args.input)

    # Collect all narration text from all news items
    all_narration = []
    for item in brief.items:
        narration_text = item.narration
        # Split by Chinese periods (。), keeping sentences intact
        raw_sentences = [s.strip() for s in narration_text.split("。") if s.strip()]
        all_narration.extend(raw_sentences)

    # Apply max_count limit if specified
    if args.max_count:
        if len(all_narration) > args.max_count:
            raise ValueError(f"最大句数限制 ({args.max_count}) 小于实际文本句数 ({len(all_narration)})")
        text = " ".join(all_narration[:args.max_count])
    else:
        text = " ".join(all_narration)

    out_dir = args.output_dir
    if not isinstance(out_dir, Path):
        out_dir = Path(out_dir)

    # Ensure output dir exists
    out_dir.mkdir(parents=True, exist_ok=True)

    result = provider.synthesize(text, out_dir)

    # Print duration info
    print(f"音频时长：{result.audio_duration_sec:.2f} 秒")
    if result.subtitle_segments:
        for seg in result.subtitle_segments:
            start_sec = float(seg['start_sec']) if isinstance(seg['start_sec'], (int, float)) else seg['start_sec']
            end_sec = float(seg['end_sec']) if isinstance(seg['end_sec'], (int, float)) else seg['end_sec']
            display_text = seg["text"][:30] + "..." if len(seg["text"]) > 30 else seg["text"]
            print(f"  {start_sec:.2f} -> {end_sec:.2f}: {display_text}")


def main():
    parser = argparse.ArgumentParser(description="Issue #4: TTS 配音与 SRT 字幕生成")
    parser.add_argument("--input", required=True, help="BriefScript JSON 文件路径")
    parser.add_argument("--output-dir", "-o", required=True, help="输出目录")
    parser.add_argument("--provider", default="local", choices=["local", "edge"],
                        help="TTS Provider: local (macOS say) or edge (Microsoft Edge TTS)")
    parser.add_argument("--voice", help="语音（可选，默认：edge 用 zh-CN-XiaoxiaoNeural, local 用 Flo）")
    parser.add_argument("--max-count", type=int, help="最大句数限制")

    args = parser.parse_args()

    if args.provider == "local":
        run_with_local_provider(args)
    else:
        run_with_edge_provider(args)


if __name__ == "__main__":
    main()