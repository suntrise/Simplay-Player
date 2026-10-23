"""Opt-in desktop integration check. Opens a real Flet window and plays silent WAVs.

Run with: poetry run python scripts/smoke_native.py
Only picker results are mocked; playback uses the installed native audio backend.
"""

import asyncio
import dataclasses
import inspect
import json
import tempfile
import sys
import copy
import traceback
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import flet as ft
import flet_audio as fa

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import player
from lib import cfg
from lib.work import AudioPlayer
from i18n import lang

result_path = Path(tempfile.gettempdir()) / "simplay-native-result.json"
result_path.unlink(missing_ok=True)


def descendants(control):
    yield control
    for field in dataclasses.fields(control):
        if field.metadata.get("skip"):
            continue
        value = getattr(control, field.name)
        values = value if isinstance(value, list) else [value]
        for item in values:
            if isinstance(item, ft.Control):
                yield from descendants(item)


async def main(page):
    checks = []
    cfg.loadConfig()
    work = None
    original_config = copy.deepcopy(cfg.cfgData)
    cfg.cfgData["play"][0]["immediatelyPlay"] = False
    cfg.cfgData["play"][0]["defaultPlayInLoop"] = False
    try:
        work = await player.main(page)
        checks.append("startup")
        controls = list(descendants(page.views[0]))

        def menu(label):
            return next(
                c
                for c in controls
                if isinstance(c, ft.MenuItemButton)
                and isinstance(c.content, ft.Text)
                and c.content.value == label
            )

        def icon(icon):
            return next(
                c for c in controls if isinstance(c, ft.IconButton) and c.icon == icon
            )

        async def wait_until(predicate, timeout=10):
            async def wait():
                while not predicate():
                    await asyncio.sleep(0.1)

            await asyncio.wait_for(wait(), timeout)

        async def invoke(handler):
            result = handler(None)
            if inspect.isawaitable(result):
                await result
            page.update()

        with tempfile.TemporaryDirectory(prefix="simplay-测试-") as directory:
            path = Path(directory) / "sample.test.WAV"
            with wave.open(str(path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(8000)
                audio.writeframes(b"\0\0" * 8000 * 20)
            path.with_suffix(".lrc").write_text(
                "[00:00.50]first\n[00:10.00]second", encoding="utf-8"
            )
            play_button = icon(ft.Icons.PLAY_CIRCLE_FILLED_OUTLINED)

            async def wait_loaded():
                async def wait():
                    while not work.audioLoaded or not work.duration_ms:
                        await asyncio.sleep(0.1)

                await asyncio.wait_for(wait(), 15)

            with patch.object(
                ft.FilePicker,
                "pick_files",
                AsyncMock(return_value=[SimpleNamespace(path=str(path))]),
            ):
                await invoke(menu(lang.menuBar["openFile"]).on_click)
                await wait_loaded()
                assert work.duration_ms == 20000, work.duration_ms
                assert not work.playStatus
                assert work.audioTitleText == path.name
                assert work.lyrics == ["first", "second"]
                checks.append(
                    "local file / CJK path / uppercase extension / dotted LRC path / duration / paused load"
                )
                await invoke(play_button.on_click)
                await wait_until(lambda: work.playStatus and work.position_ms > 0)
                checks.append("real playback / position tracking")
                await invoke(play_button.on_click)
                assert not work.playStatus
                await work.progressCtrl(500)
                await asyncio.sleep(0.5)
                position = await work.playAudio.get_current_position()
                assert 9500 <= work.milliseconds(position) <= 11000, position
                checks.append("pause / native seek")
                await invoke(menu(lang.menuBar["openFile"]).on_click)
                await wait_loaded()
                checks.append("same source reload")
                cfg.cfgData["play"][0]["immediatelyPlay"] = True
                await invoke(menu(lang.menuBar["openFile"]).on_click)
                await wait_loaded()
                await asyncio.sleep(0.5)
                assert work.playStatus
                checks.append("autoplay after loaded")
                # Change to a second source while the first is playing.
                second_path = Path(directory) / "second.wav"
                second_path.write_bytes(path.read_bytes())
                with patch.object(
                    ft.FilePicker,
                    "pick_files",
                    AsyncMock(return_value=[SimpleNamespace(path=str(second_path))]),
                ):
                    await invoke(menu(lang.menuBar["openFile"]).on_click)
                    await wait_loaded()
                await asyncio.sleep(0.3)
                assert work.playStatus and not work.lyrics
                assert work.audioTitleText == second_path.name
                checks.append("switch playing source / clear previous lyrics")
                await work.progressCtrl(980)
                await wait_until(lambda: work.audioStateType == fa.AudioState.COMPLETED)
                assert not work.playStatus
                await invoke(play_button.on_click)
                await asyncio.sleep(0.3)
                assert work.playStatus
                checks.append("completion / replay")
                work.enableOrDisableRepeat()
                page.update()
                await asyncio.sleep(0.2)
                await work.progressCtrl(980)
                await wait_until(
                    lambda: work.playStatus and 0 < work.position_ms < 5000
                )
                native_position = work.milliseconds(
                    await work.playAudio.get_current_position()
                )
                assert 0 < native_position < 5000, native_position
                work.enableOrDisableRepeat()
                page.update()
                checks.append("single track loop via completion handler")
                await invoke(play_button.on_click)
            hide_button = icon(ft.Icons.KEYBOARD_ARROW_UP_OUTLINED)
            await invoke(hide_button.on_click)
            assert page.views[0].controls[0].controls[0].height == 0
            await (
                page.window.center()
            )  # a native round-trip verifies the client survived
            await invoke(icon(ft.Icons.KEYBOARD_ARROW_DOWN_OUTLINED).on_click)
            assert page.views[0].controls[0].controls[0].height == 44
            checks.append("menu hide / restore without unmounting MenuBar")
            await invoke(icon(ft.Icons.LIBRARY_MUSIC_OUTLINED).on_click)
            playlist = page.overlay[0]
            assert playlist.visible
            rows = list(descendants(playlist))
            assert any(isinstance(c, ft.Text) and c.value == path.name for c in rows)
            checks.append("playlist rendered")
        await invoke(icon(ft.Icons.SETTINGS_OUTLINED).on_click)
        assert len(page.views) == 2 and page.route == "/settings"
        await invoke(page.on_view_pop)
        assert len(page.views) == 1 and page.route == "/"
        checks.append("settings navigation / back")
        await invoke(menu(lang.menuBar["about"]).on_click)
        assert page._dialogs.controls[-1].open
        page.pop_dialog()
        checks.append("about dialog")
        await asyncio.sleep(0.4)
        await invoke(menu(lang.menuBar["getWebMusic"]).on_click)
        with patch.object(AudioPlayer, "audioFromUrlInfo", return_value=False):
            dialog = next(
                c
                for c in page._dialogs.controls
                if isinstance(c, ft.AlertDialog) and c.open
            )
            await invoke(dialog.actions[-1].on_click)
            assert any(
                isinstance(c, ft.SnackBar) and c.open for c in page._dialogs.controls
            )
            await invoke(dialog.actions[0].on_click)
            assert not dialog.open
        checks.append("online validation snackbar / close underlying dialog")
        with tempfile.TemporaryDirectory() as empty:
            with patch.object(
                ft.FilePicker, "get_directory_path", AsyncMock(return_value=empty)
            ):
                await invoke(menu(lang.menuBar["openSonglist"]).on_click)
        checks.append("empty folder")
        result_path.write_text(
            json.dumps({"ok": True, "checks": checks}, ensure_ascii=False, indent=2)
        )
    except Exception:
        result_path.write_text(
            json.dumps(
                {"ok": False, "checks": checks, "error": traceback.format_exc()},
                ensure_ascii=False,
                indent=2,
            )
        )
        traceback.print_exc()
    finally:
        cfg.cfgData = original_config
        try:
            if work:
                await work.close()
        finally:
            await asyncio.wait_for(page.window.destroy(), timeout=3)


if __name__ == "__main__":
    ft.run(main, assets_dir=str(Path(player.__file__).parent / "asset"))
    result = json.loads(result_path.read_text())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["ok"] else 1)
