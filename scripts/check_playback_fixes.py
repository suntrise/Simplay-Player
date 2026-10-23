"""Native regression for precise time, initial autoplay, seek, and stereo balance.

Uses a generated stereo WAV. Only the file picker is mocked; balance is measured
inside the PCM tap before output, independent of speakers and system volume.
"""

import argparse
import asyncio
import dataclasses
import json
import math
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flet as ft
import player
from lib import cfg
from i18n import lang


def walk(control):
    yield control
    for field in dataclasses.fields(control):
        if field.metadata.get("skip"):
            continue
        value = getattr(control, field.name)
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, ft.Control):
                yield from walk(item)


async def main(page):
    work = None
    result = {"ok": False, "checks": [], "balance": [], "format": audio_format}
    output = Path(tempfile.gettempdir()) / f"simplay-playback-fixes-{audio_format}.json"
    output.write_text(json.dumps(result))
    try:
        cfg.loadConfig()
        cfg.cfgData["play"][0]["immediatelyPlay"] = True
        cfg.cfgData["play"][0]["defaultPlayInLoop"] = False
        work = await player.main(page)
        controls = list(walk(page.views[0]))
        assert any(isinstance(control, ft.Slider) for control in controls)
        assert not any(isinstance(control, ft.CupertinoSlider) for control in controls)
        open_file = next(
            control
            for control in controls
            if isinstance(control, ft.MenuItemButton)
            and isinstance(control.content, ft.Text)
            and control.content.value == lang.menuBar["openFile"]
        )
        with tempfile.TemporaryDirectory(prefix="simplay-stereo-") as directory:
            path = Path(directory) / "stereo.wav"
            rate = 44100
            pcm = bytearray()
            for sample in range(rate * 50):
                pcm.extend(
                    struct.pack(
                        "<hh",
                        int(1600 * math.sin(2 * math.pi * 440 * sample / rate)),
                        int(1600 * math.sin(2 * math.pi * 880 * sample / rate)),
                    )
                )
            with wave.open(str(path), "wb") as wav:
                wav.setnchannels(2)
                wav.setsampwidth(2)
                wav.setframerate(rate)
                wav.writeframes(pcm)
            if audio_format != "wav":
                encoded = path.with_suffix("." + audio_format)
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-y", "-i", str(path), str(encoded)],
                    check=True,
                )
                path = encoded
            with patch.object(
                ft.FilePicker,
                "pick_files",
                AsyncMock(return_value=[SimpleNamespace(path=str(path))]),
            ):
                await open_file.on_click(None)
            await asyncio.sleep(0.8)
            assert work.playStatus and work.has_started, (
                "First open did not start playing"
            )
            result["checks"].append("Material Slider / autoplay on first open")
            previous = work.position_ms
            positions = []
            for _ in range(35):
                await asyncio.sleep(0.1)
                assert work.position_ms >= previous, (previous, work.position_ms)
                previous = work.position_ms
                positions.append(previous)
            result["checks"].append("displayed progress monotonic while playing")
            result["positions"] = positions
            await work.seek(20000)
            assert work.position_ms == 20000
            await asyncio.sleep(0.5)
            assert 20000 <= work.position_ms < 22000
            await work.seek(4000)
            assert work.position_ms == 4000
            await asyncio.sleep(0.5)
            assert 4000 <= work.position_ms < 6000
            result["checks"].append("forward / backward seek updates time immediately")
            for balance in [-1.0, -0.5, 0.0, 0.5, 1.0]:
                work.setBalance(balance)
                page.update()
                # Allow buffered samples from the previous balance to drain.
                await asyncio.sleep(0.8)
                # Reset stats without changing the source or playback clock.
                work.setBalance(balance)
                work.playAudio.update()
                await asyncio.sleep(0.8)
                stats = await work.playAudio._invoke_method("get_balance_status")
                print("balance", stats, flush=True)
                assert stats["frames"] > 0 and stats["channels"] == 2, stats
                result["balance"].append(stats)
                left, right = stats["output_rms"]
                in_left, in_right = stats["input_rms"]
                assert min(in_left, in_right) > 0.001
                expected_left = 1.0 if balance <= 0 else 1.0 - balance
                expected_right = 1.0 if balance >= 0 else 1.0 + balance
                assert abs(left / in_left - expected_left) < 0.01, stats
                assert abs(right / in_right - expected_right) < 0.01, stats
            result["checks"].append("real stereo PCM left / center / right gains")
            result["ok"] = True
    except Exception:
        import traceback

        result["error"] = traceback.format_exc()
        traceback.print_exc()
    finally:
        output.write_text(json.dumps(result, indent=2))
        try:
            if work:
                await work.close()
        finally:
            await asyncio.wait_for(page.window.destroy(), timeout=3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--format", choices=["wav", "mp3", "m4a", "flac"], default="wav"
    )
    audio_format = parser.parse_args().format
    ft.run(main, assets_dir=str(Path(player.__file__).parent / "asset"))
    result = json.loads(
        (
            Path(tempfile.gettempdir()) / f"simplay-playback-fixes-{audio_format}.json"
        ).read_text()
    )
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["ok"] else 1)
