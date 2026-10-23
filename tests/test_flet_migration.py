"""Regression checks for Flet 1.x event payloads and player workflows."""

import asyncio
import copy
import dataclasses
import inspect
import json
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft
import flet_audio as fa
from flet.controls.context import _context_page
from flet.messaging.connection import Connection
from flet.messaging.session import Session
from flet.pubsub.pubsub_hub import PubSubHub

import player
from i18n import lang
from lib import cfg, update
from lib.work import AudioPlayer


def walk(control):
    yield control
    for field in dataclasses.fields(control):
        if field.metadata.get("skip"):
            continue
        value = getattr(control, field.name)
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, ft.Control):
                yield from walk(item)


class ConnectionStub(Connection):
    def send_message(self, message):
        pass


class MigrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        cfg.loadConfig()
        self.original_config = copy.deepcopy(cfg.cfgData)
        self.work = AudioPlayer()
        lang.loadLang()

    async def asyncTearDown(self):
        cfg.cfgData = self.original_config

    async def test_typed_events_drag_seek_and_completion(self):
        self.work.playAudio = SimpleNamespace(
            pause=AsyncMock(), resume=AsyncMock(), play=AsyncMock(), seek=AsyncMock()
        )
        self.work.audioFile, self.work.audioLoaded = "song.wav", True
        self.work.durationChanged(
            fa.AudioDurationChangeEvent(
                "duration_change", self.work.playAudio, ft.Duration(milliseconds=20000)
            )
        )
        self.work.playStatus = True
        self.work.playAudio.get_current_position = AsyncMock(
            return_value=ft.Duration(milliseconds=5000)
        )
        await self.work.refreshPosition()
        self.assertEqual(self.work.audioProgressStatus_value, "00:05/00:20")
        self.assertEqual(self.work.audioProgressBar_value, 250)
        self.work.autoStopKeepAudioProgress()
        self.work.playAudio.get_current_position.return_value = ft.Duration(
            milliseconds=6000
        )
        await self.work.refreshPosition()
        self.assertEqual(self.work.audioProgressBar_value, 250)
        await self.work.progressCtrl(500)
        self.work.playAudio.seek.assert_awaited_once_with(10000)
        self.assertFalse(self.work.progressChanging)
        await self.work.stateSet(
            fa.AudioStateChangeEvent(
                "state_change", self.work.playAudio, fa.AudioState.COMPLETED
            )
        )
        await self.work.playOrPauseMusic()
        self.work.playAudio.play.assert_awaited_once()
        await self.work.playOrPauseMusic()
        self.work.playAudio.pause.assert_awaited_once()
        self.work.loopOpen = True
        await self.work.stateSet(
            fa.AudioStateChangeEvent(
                "state_change", self.work.playAudio, fa.AudioState.COMPLETED
            )
        )
        self.assertEqual(self.work.playAudio.play.await_count, 2)

    async def test_lyrics_fraction_translation_and_long_tracks(self):
        self.work.parseLyrics(
            [
                "[00:00.50]first",
                "[00:00.500]译文",
                "[01:02.345][02:03.00]later",
                "[ar:artist]",
            ]
        )
        self.work.position_ms = 499
        self.work.lyricsProcess()
        self.assertEqual(self.work.lyricsText, "")
        self.work.position_ms = 500
        self.work.lyricsProcess()
        self.assertEqual(self.work.lyricsText, "first\n译文")
        self.work.position_ms = 62345
        self.work.lyricsProcess()
        self.assertEqual(self.work.lyricsText, "later")
        self.assertEqual(self.work.secondConvert(3601), "60:01")

    async def test_unknown_metadata_clears_previous_cover(self):
        self.work.audioCover_src = b"previous cover"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "无标签.test.WAV"
            with wave.open(str(path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(8000)
                audio.writeframes(b"\0\0" * 8000)
            self.work.audioInfoUpdate(str(path))
            self.assertEqual(self.work.audioTitleText, path.name)
            self.assertEqual(self.work.audioCover_src, "track.png")
            self.assertIsNone(self.work.audioAlbumText)

    async def test_source_service_settings_dialogs_and_empty_folder(self):
        connection = ConnectionStub()
        connection.loop = asyncio.get_running_loop()
        connection.pubsubhub = PubSubHub(connection.loop)
        session = Session(connection)
        page = session.page
        token = _context_page.set(page)

        async def invoke(handler):
            result = handler(None)
            if inspect.isawaitable(result):
                await result
            page.update()

        try:
            # Serialize a real Flet page so control constructors and mounting are checked.
            session.get_page_patch()
            with (
                patch.object(ft.Window, "center", AsyncMock()),
                patch.object(ft.Page, "_invoke_method", AsyncMock()),
                patch.object(ft.Page, "run_task", Mock()),
            ):
                self.work = await player.main(page)
                self.assertIsNone(
                    self.work.playAudio
                )  # native Audio rejects an empty src
                controls = list(walk(page.views[0]))
                self.assertTrue(any(isinstance(c, ft.Slider) for c in controls))
                self.assertTrue(
                    not any(isinstance(c, ft.CupertinoSlider) for c in controls)
                )
                panel = page.views[0].controls[0].controls[0]
                hide_button = next(
                    c
                    for c in controls
                    if isinstance(c, ft.IconButton)
                    and c.icon == ft.Icons.KEYBOARD_ARROW_UP_OUTLINED
                )
                restore_button = next(
                    c
                    for c in controls
                    if isinstance(c, ft.IconButton)
                    and c.icon == ft.Icons.KEYBOARD_ARROW_DOWN_OUTLINED
                )
                menu_bar = next(c for c in controls if isinstance(c, ft.MenuBar))
                for _ in range(3):
                    await invoke(hide_button.on_click)
                    self.assertEqual(panel.height, 0)
                    self.assertTrue(restore_button.visible)
                    self.assertTrue(menu_bar.visible)
                    await invoke(restore_button.on_click)
                    self.assertEqual(panel.height, 44)
                    self.assertFalse(restore_button.visible)
                await page.on_keyboard_event(
                    ft.KeyboardEvent(
                        "keyboard_event",
                        page,
                        key="h",
                        ctrl=True,
                        shift=False,
                        alt=False,
                        meta=False,
                    )
                )
                self.assertEqual(panel.height, 0)
                await page.on_keyboard_event(
                    ft.KeyboardEvent(
                        "keyboard_event",
                        page,
                        key="H",
                        ctrl=True,
                        shift=False,
                        alt=False,
                        meta=False,
                    )
                )
                self.assertEqual(panel.height, 44)

                def menu(label):
                    return next(
                        c
                        for c in controls
                        if isinstance(c, ft.MenuItemButton)
                        and isinstance(c.content, ft.Text)
                        and c.content.value == label
                    )

                def icon(value):
                    return next(
                        c
                        for c in controls
                        if isinstance(c, ft.IconButton) and c.icon == value
                    )

                with patch.object(
                    ft.FilePicker, "pick_files", AsyncMock(return_value=None)
                ):
                    await invoke(menu(lang.menuBar["openFile"]).on_click)
                self.assertIsNone(self.work.audioFile)
                with tempfile.TemporaryDirectory() as directory:
                    with patch.object(
                        ft.FilePicker,
                        "get_directory_path",
                        AsyncMock(return_value=directory),
                    ):
                        await invoke(menu(lang.menuBar["openSonglist"]).on_click)
                self.assertIsNone(self.work.audioFile)
                self.assertTrue(
                    any(isinstance(c, ft.SnackBar) for c in page._dialogs.controls)
                )
                await invoke(menu(lang.menuBar["about"]).on_click)
                self.assertTrue(
                    any(isinstance(c, ft.AlertDialog) for c in page._dialogs.controls)
                )
                await invoke(icon(ft.Icons.SETTINGS_OUTLINED).on_click)
                self.assertEqual(len(page.views), 2)
                from pages.settingsPage import build_settings

                settingsPage = build_settings(page)
                with patch.object(cfg, "saveConfig"):
                    settingsPage.colorMode_dropd.value = "dark"
                    settingsPage.colorModeWrite(None)
                    self.assertEqual(page.theme_mode, ft.ThemeMode.DARK)
                    settingsPage.defaultVolume_slider.value = 37
                    settingsPage.defaultVolumeWrite(None)
                    self.assertEqual(cfg.cfgData["play"][0]["defaultVolume"], 37)
                await invoke(page.on_view_pop)
                self.assertEqual(len(page.views), 1)
                self.assertIs(settingsPage.page, page)
        finally:
            session.close()
            _context_page.reset(token)

    async def test_config_storage_and_unicode_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "应用数据" / "config.json"
            with patch.object(cfg, "configPath", config_path):
                cfg.loadConfig()
                cfg.cfgData["online"][0]["onlineAPI"] = "https://example.test/音乐/"
                cfg.saveConfig()
                cfg.loadConfig()
                self.assertEqual(
                    cfg.cfgData["online"][0]["onlineAPI"], "https://example.test/音乐/"
                )
                self.assertEqual(
                    json.loads(config_path.read_text(encoding="utf-8")), cfg.cfgData
                )

    async def test_players_and_settings_are_not_shared(self):
        first, second = AudioPlayer(), AudioPlayer()
        first.audioTitleText = "first track"
        first.lyrics.append("first lyric")
        first.loopOpen = not second.loopOpen
        self.assertEqual(second.audioTitleText, "")
        self.assertEqual(second.lyrics, [])
        self.assertNotEqual(first.loopOpen, second.loopOpen)
        from pages.settingsPage import build_settings
        from lib import platform_check

        platform_check.detectOS()
        a, b = build_settings(SimpleNamespace()), build_settings(SimpleNamespace())
        self.assertIsNot(a.view, b.view)
        self.assertIsNot(a.defaultVolume_slider, b.defaultVolume_slider)
        self.assertIsInstance(a.defaultVolume_slider, ft.Slider)

    async def test_play_pause_commands_are_serialized(self):
        calls = []

        async def resume():
            calls.append("resume-start")
            await asyncio.sleep(0.01)
            calls.append("resume-end")

        async def pause():
            calls.append("pause")

        self.work.playAudio = SimpleNamespace(resume=resume, play=resume, pause=pause)
        self.work.audioLoaded = True
        self.work.audioFile = "track.wav"
        await asyncio.gather(self.work.playOrPauseMusic(), self.work.playOrPauseMusic())
        self.assertEqual(calls, ["resume-start", "resume-end", "pause"])
        self.assertFalse(self.work.playStatus)

    async def test_stale_and_shutdown_events_do_not_restart(self):
        current = SimpleNamespace(play=AsyncMock(), release=AsyncMock())
        previous = SimpleNamespace()
        self.work.playAudio = current
        self.work.audioLoaded = True
        self.work.loopOpen = True
        await self.work.stateSet(
            fa.AudioStateChangeEvent("state_change", previous, fa.AudioState.COMPLETED)
        )
        current.play.assert_not_awaited()
        self.work.loading = True
        await self.work.stateSet(
            fa.AudioStateChangeEvent("state_change", current, fa.AudioState.COMPLETED)
        )
        current.play.assert_not_awaited()
        self.work.loading = False
        await self.work.close()
        await self.work.stateSet(
            fa.AudioStateChangeEvent("state_change", current, fa.AudioState.COMPLETED)
        )
        current.play.assert_not_awaited()
        current.release.assert_awaited_once()

    async def test_legacy_or_invalid_config_is_preserved_and_completed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            with patch.object(cfg, "configPath", path):
                path.write_text('{"play": []}', encoding="utf-8")
                cfg.loadConfig()
                self.assertEqual(cfg.cfgData["play"][0]["defaultVolume"], 100)
                path.write_text("{broken json", encoding="utf-8")
                cfg.loadConfig()
                self.assertTrue(path.with_suffix(".json.invalid").exists())
                self.assertEqual(cfg.cfgData["language"], "sys")
                cfg.cfgData["play"][0]["defaultVolume"] = 37.5
                cfg.saveConfig()
                cfg.loadConfig()
                self.assertEqual(cfg.cfgData["play"][0]["defaultVolume"], 37.5)

    async def test_material_slider_keeps_its_native_features(self):
        from lib.sliders import slider_row

        handler = AsyncMock()
        slider = ft.Slider(
            min=0,
            max=100,
            value=50,
            divisions=100,
            label="{value}",
            on_change_end=handler,
        )
        wrapper = slider_row(slider, "volume")
        self.assertIsInstance(slider, ft.Slider)
        self.assertEqual(slider.divisions, 100)
        self.assertEqual(slider.label, "{value}")
        self.assertIs(slider.on_change_end, handler)
        self.assertIs(wrapper.controls[0], slider)
        self.assertTrue(slider.expand)
        self.assertEqual(slider.key, "volume")
        self.assertFalse(any(isinstance(c, ft.Semantics) for c in walk(wrapper)))

    async def test_close_during_play_command_does_not_resurrect_state(self):
        entered = asyncio.Event()
        finish = asyncio.Event()

        async def resume():
            entered.set()
            await finish.wait()

        service = SimpleNamespace(resume=resume, play=resume, release=AsyncMock())
        self.work.playAudio = service
        self.work.audioFile = "song.wav"
        self.work.audioLoaded = True
        playing = asyncio.create_task(self.work.playOrPauseMusic())
        await entered.wait()
        closing = asyncio.create_task(self.work.close())
        await asyncio.sleep(0)
        finish.set()
        await asyncio.gather(playing, closing)
        self.assertTrue(self.work.closed)
        self.assertFalse(self.work.playStatus)
        service.release.assert_awaited_once()

    async def test_exact_position_never_regresses_between_polls(self):
        service = SimpleNamespace(
            get_current_position=AsyncMock(
                side_effect=[
                    ft.Duration(milliseconds=1540),
                    ft.Duration(milliseconds=1500),
                    ft.Duration(milliseconds=1810),
                ]
            )
        )
        self.work.playAudio = service
        self.work.audioLoaded = self.work.playStatus = True
        self.work.duration_ms = 12000
        self.assertTrue(await self.work.refreshPosition())
        self.assertEqual(self.work.position_ms, 1540)
        self.assertFalse(await self.work.refreshPosition())
        self.assertEqual(self.work.position_ms, 1540)
        self.assertTrue(await self.work.refreshPosition())
        self.assertEqual(self.work.position_ms, 1810)

    async def test_seek_updates_time_immediately_and_invalidates_previous_position(
        self,
    ):
        service = SimpleNamespace(
            seek=AsyncMock(),
            get_current_position=AsyncMock(return_value=ft.Duration(milliseconds=9000)),
        )
        self.work.playAudio = service
        self.work.audioLoaded = self.work.playStatus = True
        self.work.duration_ms = 20000
        self.work.position_ms = 15000
        previous_revision = self.work.position_revision
        await self.work.seek(3000)
        self.assertEqual(self.work.position_ms, 3000)
        self.assertEqual(self.work.audioProgressStatus_value, "00:03/00:20")
        self.assertGreater(self.work.position_revision, previous_revision)
        service.seek.assert_awaited_once_with(3000)
        self.assertTrue(await self.work.refreshPosition())
        self.assertEqual(self.work.position_ms, 9000)

    async def test_autoplay_is_idempotent_not_a_pause_toggle(self):
        service = SimpleNamespace(
            play=AsyncMock(), resume=AsyncMock(), pause=AsyncMock()
        )
        self.work.playAudio = service
        self.work.audioLoaded = True
        self.work.audioFile = "song.wav"
        await asyncio.gather(self.work.startPlayback(), self.work.startPlayback())
        service.play.assert_awaited_once()
        service.pause.assert_not_awaited()
        self.assertTrue(self.work.playStatus)
        self.assertTrue(self.work.has_started)

    async def test_drag_does_not_poll_and_late_position_is_discarded(self):
        ready = asyncio.Event()
        finish = asyncio.Event()

        async def query():
            ready.set()
            await finish.wait()
            return ft.Duration(milliseconds=6000)

        self.work.playAudio = SimpleNamespace(get_current_position=query)
        self.work.audioLoaded = self.work.playStatus = True
        self.work.duration_ms = 20000
        self.work.position_ms = 5000
        pending = asyncio.create_task(self.work.refreshPosition())
        await ready.wait()
        self.work.autoStopKeepAudioProgress()
        finish.set()
        self.assertFalse(await pending)
        self.assertEqual(self.work.position_ms, 5000)

    async def test_resume_after_seeking_completed_track_keeps_target(self):
        service = SimpleNamespace(
            seek=AsyncMock(), resume=AsyncMock(), play=AsyncMock()
        )
        self.work.playAudio = service
        self.work.audioFile = "song.wav"
        self.work.audioLoaded = True
        self.work.duration_ms = 20000
        self.work.audioStateType = fa.AudioState.COMPLETED
        await self.work.seek(8000)
        await self.work.startPlayback()
        service.seek.assert_awaited_once_with(8000)
        service.resume.assert_awaited_once()
        service.play.assert_not_awaited()
        self.assertEqual(self.work.position_ms, 8000)

    async def test_seek_before_first_play_starts_from_selected_position(self):
        service = SimpleNamespace(
            seek=AsyncMock(), resume=AsyncMock(), play=AsyncMock()
        )
        self.work.playAudio = service
        self.work.audioFile = "song.wav"
        self.work.audioLoaded = True
        self.work.duration_ms = 20000
        await self.work.seek(5000)
        await self.work.startPlayback()
        service.resume.assert_awaited_once()
        service.play.assert_not_awaited()
        self.assertEqual(self.work.position_ms, 5000)

    async def test_update_timeout_and_single_request(self):
        with patch.object(update.requests, "get", side_effect=update.requests.Timeout):
            self.assertEqual(update.update(player.ver), "ERR")
        response = Mock()
        response.json.return_value = [
            {"tag_name": "v" + player.ver, "body": "", "prerelease": False}
        ]
        with patch.object(update.requests, "get", return_value=response) as get:
            self.assertEqual(update.update(player.ver), "NUL")
            get.assert_called_once()
            self.assertNotIn("verify", get.call_args.kwargs)

    async def test_pure_music_and_updated_api_setting(self):
        response = Mock()
        response.json.return_value = {"pureMusic": True}
        self.work.parseLyrics(["[00:00.00]previous"])
        with patch("lib.work.requests.get", return_value=response):
            self.assertFalse(self.work.lyricUrlRead("123"))
            self.assertEqual(self.work.lyrics, [])
        cfg.cfgData["online"][0]["onlineAPI"] = "https://example.test/custom"
        response.json.return_value = {"songs": []}
        with patch("lib.work.requests.get", return_value=response) as get:
            self.assertFalse(self.work.audioFromUrlInfo("123"))
            self.assertEqual(
                get.call_args.args[0], "https://example.test/custom/song/detail"
            )
        with patch("lib.work.requests.get") as get:
            self.assertFalse(self.work.audioFromUrlInfo("bad id"))
            get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
