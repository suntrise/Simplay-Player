"""Per-window audio state, metadata and lyrics for Flet 1.x."""

import asyncio
import bisect
import re
from pathlib import Path
import flet as ft
import flet_audio as ft_audio
import requests
from tinytag import TinyTag, TinyTagException
from i18n import lang
from lib import cfg, log_init

AUDIO_EXTENSIONS = {".mp3", ".flac", ".m4a", ".wav", ".aac"}


class AudioPlayer:
    """State and audio service owned by a single Flet page."""

    def __init__(self):
        self.audioFile = None
        self.playAudio = None
        self.playStatus = False
        self.loopOpen = cfg.cfgData["play"][0]["defaultPlayInLoop"]
        self.progressChanging = False
        self.audioLoaded = False
        self.playWhenLoaded = False
        self.audioStateType = ft_audio.AudioState.STOPPED
        self.audioTitleText = ""
        self.audioArtistText = ""
        self.audioAlbumText = None
        self.audioCover_src = "track.png"
        self.audioInfo = ""
        self.audioTag = None
        self.audioUrl = ""
        self.position_ms = 0
        self.position_revision = 0
        self.has_started = False
        self.duration_ms = 0
        self.audioProgressBar_value = 0
        self.audioProgressStatus_value = "00:00/00:00"
        self.currentLength = self.totalLength = "00:00"
        self.playPause_btn_icon = ft.Icons.PLAY_CIRCLE_FILL_OUTLINED
        self.volume_btn = ft.Icons.VOLUME_UP_OUTLINED
        self.page_title = "Simplay Player"
        self.lyricsBefore = self.lyricsText = self.lyricsAfter = ""
        self.lyrics = []
        self.lyric_times = []
        self.volume_value = cfg.cfgData["play"][0]["defaultVolume"] / 100
        self.balance_value = 0.0
        self.playback_rate_value = 1.0
        self.command_lock = asyncio.Lock()
        self.closed = False
        self.shutdown_complete = False
        self.loading = False
        self.source_generation = 0
        self.restarting = False
        self.resetProgress()

    def createAudio(self, source, **event_handlers):
        """Register only after a source is known: the native service rejects an empty src."""
        self.playAudio = ft_audio.Audio(
            src=source,
            autoplay=False,
            volume=self.volume_value,
            balance=self.balance_value,
            playback_rate=self.playback_rate_value,
            release_mode=ft_audio.ReleaseMode.STOP,
            **event_handlers,
        )
        return self.playAudio

    def secondConvert(self, sec):
        minutes, seconds = divmod(max(0, int(sec)), 60)
        return f"{minutes:02}:{seconds:02}"

    def milliseconds(self, value):
        return int(
            value.in_milliseconds if isinstance(value, ft.Duration) else value or 0
        )

    def resetProgress(self):
        self.audioStateType = ft_audio.AudioState.STOPPED
        self.position_ms = self.duration_ms = 0
        self.position_revision += 1
        self.has_started = False
        self.progressChanging = False
        self.updateProgress()
        self.resetLyrics()
        self.resetPlay()

    def audioInfoUpdate(self, path):
        self.audioTitleText = Path(path).name
        self.audioArtistText = lang.mainMenu["unknownArtist"]
        self.audioAlbumText = None
        self.audioCover_src = "track.png"
        self.audioTag = None
        self.audioInfo = str(path)
        try:
            self.audioTag = TinyTag.get(path, image=True)
        except (TinyTagException, OSError):
            log_init.logging.warning("Cannot read audio tags: %s", path, exc_info=True)
            return
        self.audioTitleText = self.audioTag.title or self.audioTitleText
        self.audioArtistText = self.audioTag.artist or self.audioArtistText
        self.audioAlbumText = self.audioTag.album
        image = self.audioTag.images.any
        self.audioCover_src = image.data if image else "track.png"
        self.audioInfo = "\n".join(
            (f"{key}: {value}" for key, value in self.audioTag.as_dict().items())
        )

    def audioFromUrlInfo(self, audioID):
        audioID = audioID.strip()
        if not audioID.isdecimal():
            return False
        api_url = cfg.cfgData["online"][0]["onlineAPI"].rstrip("/") + "/"
        response = requests.get(
            api_url + "song/detail", params={"id": audioID}, timeout=15
        )
        response.raise_for_status()
        songs = response.json().get("songs") or []
        if not songs:
            return False
        response = requests.get(
            "https://music.163.com/song/media/outer/url",
            params={"id": audioID + ".mp3"},
            timeout=15,
        )
        response.raise_for_status()
        if "/404" in response.url:
            return "vipSongOrNoCopyright"
        song = songs[0]
        album = song.get("al") or {}
        self.audioUrl = response.url
        self.audioCover_src = album.get("picUrl") or "track.png"
        self.audioTitleText = song.get("name") or lang.mainMenu["unknownMusic"]
        self.audioArtistText = (
            "/".join((a["name"] for a in song.get("ar", []) if a.get("name")))
            or lang.mainMenu["unknownArtist"]
        )
        self.audioAlbumText = album.get("name")
        self.audioInfo = f"Album: {self.audioAlbumText}\nArtist: {self.audioArtistText}\nTitle: {self.audioTitleText}\nNetease Cloud Music ID: {audioID}"
        return True

    def resetLyrics(self):
        self.lyrics, self.lyric_times = ([], [])
        self.lyricsBefore = self.lyricsText = self.lyricsAfter = ""

    def parseLyrics(self, lines):
        """Parse all timestamps, preserving fractions and merging translated lines."""
        grouped = {}
        offset = 0
        for line in lines:
            match = re.search("\\[offset:([+-]?\\d+)\\]", line)
            if match:
                offset = int(match[1])
            stamps = list(re.finditer("\\[(\\d+):(\\d{2})(?:[.:](\\d{1,3}))?\\]", line))
            if not stamps:
                continue
            text = line[stamps[-1].end() :].strip()
            for stamp in stamps:
                minutes, seconds, fraction = stamp.groups()
                timestamp = (int(minutes) * 60 + int(seconds)) * 1000 + int(
                    (fraction or "").ljust(3, "0")
                )
                grouped.setdefault(timestamp, []).append(text)
        self.lyric_times = sorted((t - offset for t in grouped))
        self.lyrics = ["\n".join(grouped[t]) for t in sorted(grouped)]
        self.lyricsProcess()

    def lyricRead(self, path):
        self.parseLyrics(Path(path).read_text(encoding="utf-8-sig").splitlines())

    def lyricUrlRead(self, audioID):
        response = requests.get(
            "https://music.163.com/api/song/lyric",
            params={"id": audioID, "lv": 1, "tv": -1},
            timeout=15,
        )
        response.raise_for_status()
        data = response.json()
        original = (data.get("lrc") or {}).get("lyric") or ""
        translated = (data.get("tlyric") or {}).get("lyric") or ""
        self.parseLyrics((original + "\n" + translated).splitlines())
        return bool(self.lyrics)

    def lyricsProcess(self):
        i = bisect.bisect_right(self.lyric_times, self.position_ms) - 1
        self.lyricsBefore = self.lyrics[i - 1] if i > 0 else ""
        self.lyricsText = self.lyrics[i] if i >= 0 else ""
        self.lyricsAfter = self.lyrics[i + 1] if i + 1 < len(self.lyrics) else ""

    async def _start_locked(self):
        if self.audioStateType == ft_audio.AudioState.COMPLETED or not self.has_started:
            self.position_revision += 1
            await asyncio.wait_for(self.playAudio.play(), timeout=5)
            self.position_ms = 0
        else:
            await asyncio.wait_for(self.playAudio.resume(), timeout=5)
        if not self.closed:
            self.has_started = True
            self.playStatus = True
            self.playPause_btn_icon = ft.Icons.PAUSE_CIRCLE_FILLED_OUTLINED
            self.page_title = (
                f"♫ {self.audioArtistText} - {self.audioTitleText} | Simplay Player"
            )
            self.updateProgress()

    async def startPlayback(self):
        """An idempotent play command for loading/autoplay, never a toggle."""
        async with self.command_lock:
            if self.closed or not self.audioFile:
                return
            if not self.audioLoaded:
                self.playWhenLoaded = True
                return
            if not self.playStatus:
                await self._start_locked()

    async def playOrPauseMusic(self, e=None):
        async with self.command_lock:
            if self.closed or not self.audioFile:
                return
            if not self.audioLoaded:
                self.playWhenLoaded = not self.playWhenLoaded
                return
            if self.playStatus:
                await asyncio.wait_for(self.playAudio.pause(), timeout=5)
                self.resetPlay()
            else:
                await self._start_locked()

    async def seek(self, position):
        async with self.command_lock:
            if not self.closed and self.audioLoaded and not self.loading:
                target = max(0, min(self.duration_ms, int(position)))
                self.position_revision += 1
                await asyncio.wait_for(self.playAudio.seek(target), timeout=5)
                self.position_ms = target
                self.has_started = True
                if self.audioStateType == ft_audio.AudioState.COMPLETED:
                    self.audioStateType = ft_audio.AudioState.PAUSED
                    self.has_started = True
                self.updateProgress()
                self.lyricsProcess()

    async def refreshPosition(self):
        """Use precise RPC positions only; Flet's rounded events must not overwrite them."""
        async with self.command_lock:
            if (
                self.closed
                or self.loading
                or not self.audioLoaded
                or not self.playStatus
                or self.progressChanging
                or self.restarting
            ):
                return False
            service = self.playAudio
            generation, revision = self.source_generation, self.position_revision
            position = await asyncio.wait_for(service.get_current_position(), timeout=3)
            if (
                position is None
                or self.closed
                or self.loading
                or self.progressChanging
                or service is not self.playAudio
                or generation != self.source_generation
                or revision != self.position_revision
                or not self.playStatus
            ):
                return False
            value = max(0, min(self.duration_ms, self.milliseconds(position)))
            # Backward movement is valid only after an explicit seek or loop reset.
            if value < self.position_ms:
                return False
            self.position_ms = value
            self.updateProgress()
            self.lyricsProcess()
            return True

    async def close(self):
        self.closed = True
        self.audioLoaded = self.playWhenLoaded = False
        async with self.command_lock:
            if self.shutdown_complete:
                return
            if self.playAudio:
                self.playAudio.on_loaded = None
                self.playAudio.on_position_change = None
                self.playAudio.on_state_change = None
                self.playAudio.on_duration_change = None
                await asyncio.wait_for(self.playAudio.release(), timeout=3)
            self.resetPlay()
            self.shutdown_complete = True

    def resetPlay(self):
        self.playStatus = False
        self.playPause_btn_icon = ft.Icons.PLAY_CIRCLE_FILL_OUTLINED
        self.page_title = (
            f"{self.audioArtistText} - {self.audioTitleText} | Simplay Player"
        )

    async def audioForward10sec(self, e=None):
        if self.audioLoaded:
            await self.seek(self.position_ms + 10000)

    async def audioBack10sec(self, e=None):
        if self.audioLoaded:
            await self.seek(self.position_ms - 10000)

    def setPlaybackRate(self, value):
        self.playback_rate_value = value
        if self.playAudio:
            self.playAudio.playback_rate = value
            self.playAudio.update()

    def rateChangeTo05(self, e):
        self.setPlaybackRate(0.5)

    def rateChangeTo10(self, e):
        self.setPlaybackRate(1.0)

    def rateChangeTo15(self, e):
        self.setPlaybackRate(1.5)

    def rateChangeTo20(self, e):
        self.setPlaybackRate(2.0)

    def updateProgress(self):
        self.audioProgressBar_value = (
            min(1000, self.position_ms / self.duration_ms * 1000)
            if self.duration_ms
            else 0
        )
        self.currentLength = self.secondConvert(self.position_ms // 1000)
        self.totalLength = self.secondConvert(self.duration_ms // 1000)
        self.audioProgressStatus_value = f"{self.currentLength}/{self.totalLength}"

    def durationChanged(self, e):
        if self.closed or (
            self.playAudio is not None and e.control is not self.playAudio
        ):
            return
        self.duration_ms = self.milliseconds(e.duration)
        self.updateProgress()

    def enableOrDisableRepeat(self, e=None):
        # One owner for repetition: completion handling, never both native LOOP and Python.
        self.loopOpen = not self.loopOpen

    def autoStopKeepAudioProgress(self, e=None):
        self.progressChanging = True

    async def progressCtrl(self, value):
        try:
            if self.audioLoaded and self.duration_ms:
                await self.seek(self.duration_ms * max(0, min(1000, value or 0)) / 1000)
        finally:
            self.progressChanging = False

    def volumeChange(self, value):
        self.volume_value = max(0, min(100, value)) / 100
        if self.playAudio:
            self.playAudio.volume = self.volume_value
            self.playAudio.update()
        self.volume_btn = (
            ft.Icons.VOLUME_MUTE_OUTLINED
            if value == 0
            else ft.Icons.VOLUME_UP_OUTLINED
            if value >= 50
            else ft.Icons.VOLUME_DOWN_OUTLINED
        )

    def setBalance(self, value):
        self.balance_value = max(-1.0, min(1.0, round(value, 1)))
        if self.playAudio:
            self.playAudio.balance = self.balance_value
            self.playAudio.update()

    def balanceLeft(self, e):
        self.setBalance(self.balance_value - 0.1)

    def balanceRight(self, e):
        self.setBalance(self.balance_value + 0.1)

    def balanceMiddle(self, e):
        self.setBalance(0)

    async def stateSet(self, e):
        if self.closed or self.loading:
            return
        if self.playAudio is not None and e.control is not self.playAudio:
            return
        self.audioStateType = e.state
        if e.state == ft_audio.AudioState.COMPLETED:
            self.position_revision += 1
            self.position_ms = self.duration_ms
            self.updateProgress()
        elif e.state == ft_audio.AudioState.PLAYING:
            self.has_started = True
        self.playStatus = e.state == ft_audio.AudioState.PLAYING
        if self.playStatus:
            self.playPause_btn_icon = ft.Icons.PAUSE_CIRCLE_FILLED_OUTLINED
            self.page_title = (
                f"♫ {self.audioArtistText} - {self.audioTitleText} | Simplay Player"
            )
        else:
            self.resetPlay()
        log_init.logging.info("Audio state: %s", e.state)
        if (
            e.state == ft_audio.AudioState.COMPLETED
            and self.loopOpen
            and self.audioLoaded
            and not self.restarting
        ):
            self.restarting = True
            try:
                async with self.command_lock:
                    if not self.closed and not self.loading and self.loopOpen:
                        self.position_revision += 1
                        self.position_ms = 0
                        self.updateProgress()
                        await asyncio.wait_for(self.playAudio.play(), timeout=5)
            finally:
                self.restarting = False
