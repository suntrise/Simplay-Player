"""Native playback endurance probe; mock picker input only, keep result on abrupt exit."""

import argparse
import asyncio
import dataclasses
import json
import sys
import tempfile
import time
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flet as ft
import player
from i18n import lang
from lib import cfg


def walk(control):
    yield control
    for field in dataclasses.fields(control):
        if field.metadata.get("skip"):
            continue
        value = getattr(control, field.name)
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, ft.Control):
                yield from walk(item)


async def run(page, args):
    started = time.monotonic()
    result = {"ok": False, "stage": "startup", "elapsed": 0, "samples": []}
    path = Path(args.result)

    def checkpoint(stage):
        result.update(stage=stage, elapsed=round(time.monotonic() - started, 2))
        path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    checkpoint("startup")
    cfg.loadConfig()
    work = None
    try:
        cfg.cfgData["play"][0]["immediatelyPlay"] = True
        cfg.cfgData["play"][0]["defaultPlayInLoop"] = args.loop
        work = await player.main(page)
        if args.semantics_debug:
            page.show_semantics_debugger = True
            page.update()
        controls = list(walk(page.views[0]))
        open_file = next(
            c
            for c in controls
            if isinstance(c, ft.MenuItemButton)
            and isinstance(c.content, ft.Text)
            and c.content.value == lang.menuBar["openFile"]
        )
        with tempfile.TemporaryDirectory(prefix="simplay-stress-") as directory:
            song = Path(directory) / "silence.wav"
            with wave.open(str(song), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(8000)
                wav.writeframes(
                    b"\0\0" * 8000 * (3 if args.loop else args.seconds + 30)
                )
            with patch.object(
                ft.FilePicker,
                "pick_files",
                AsyncMock(return_value=[SimpleNamespace(path=str(song))]),
            ):
                await open_file.on_click(None)
            checkpoint("playing")
            play_started = time.monotonic()
            while time.monotonic() - play_started < args.seconds:
                await asyncio.sleep(1)
                if args.churn:
                    page.window.width = 800 + len(result["samples"]) % 2 * 60
                    page.update()
                    if len(result["samples"]) % 10 == 5:
                        settings_button = next(
                            c
                            for c in controls
                            if isinstance(c, ft.IconButton)
                            and c.icon == ft.Icons.SETTINGS_OUTLINED
                        )
                        await asyncio.wait_for(
                            settings_button.on_click(None), timeout=5
                        )
                        await asyncio.sleep(0.1)
                        await asyncio.wait_for(page.on_view_pop(None), timeout=5)
                    for c in controls:
                        if isinstance(c, ft.IconButton) and c.icon == ft.Icons.LYRICS:
                            c.on_click(None)
                            c.on_click(None)
                            break
                # Native method completion proves the client remains responsive.
                position = work.milliseconds(
                    await asyncio.wait_for(work.playAudio.get_current_position(), 5)
                )
                result["samples"].append(
                    {
                        "position": position,
                        "display_position": work.position_ms,
                        "playing": work.playStatus,
                    }
                )
                checkpoint("playing")
            if not any(sample["position"] > 0 for sample in result["samples"]):
                raise AssertionError("Audio never advanced")
            result["ok"] = True
            checkpoint("complete")
    except Exception as exc:
        result["error"] = repr(exc)
        checkpoint("failed")
        raise
    finally:
        try:
            if work:
                await work.close()
        finally:
            await asyncio.wait_for(page.window.destroy(), timeout=3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=180)
    parser.add_argument("--loop", action="store_true")
    parser.add_argument("--churn", action="store_true")
    parser.add_argument(
        "--semantics-debug",
        action="store_true",
        help="Force Flutter semantics updates during the test",
    )
    parser.add_argument(
        "--result", default=str(Path(tempfile.gettempdir()) / "simplay-stress.json")
    )
    args = parser.parse_args()

    async def main(page):
        await run(page, args)

    ft.run(main, assets_dir=str(Path(player.__file__).parent / "asset"))
    result = json.loads(Path(args.result).read_text())
    print(
        json.dumps(
            {k: v for k, v in result.items() if k != "samples"}, ensure_ascii=False
        )
    )
    raise SystemExit(0 if result["ok"] else 1)
