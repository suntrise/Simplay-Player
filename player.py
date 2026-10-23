import flet as ft
import platform, os, asyncio
from pathlib import Path
from functools import wraps

import requests

from lib import cfg

from lib import log_init, update, platform_check
from lib.work import AudioPlayer, AUDIO_EXTENSIONS
from lib.sliders import slider_row

log_init.logging.info("Basic libs imported at player.py")

from i18n import lang

log_init.logging.info("Languages imported at player.py")

ver = "2.0.0_pre2"
currentDir = os.path.dirname(os.path.abspath(__file__))

log_init.logging.info("Variable initialization complete at player.py")


async def main(page: ft.Page):
    log_init.install_asyncio_logging()
    if cfg.cfgData is None:
        cfg.loadConfig()
    toastImportError = False
    platform_check.detectOS()
    lang.loadLang()
    if platform_check.currentOS == "windows":
        try:
            from windows_toasts import Toast, ToastDisplayImage, WindowsToaster
        except ImportError:
            toastImportError = True
    audioListShown = False
    work = AudioPlayer()
    page.data = work
    work.audioInfo = lang.mainMenu["none"]
    from pages.settingsPage import build_settings

    settings = build_settings(page)
    load_lock = asyncio.Lock()
    menu_lock = asyncio.Lock()
    active_loads = set()
    closing = False
    source_loaded = asyncio.Event()
    progress_task = None
    loading = ft.ProgressBar(visible=False)
    audioTitleText = lang.mainMenu["unknownMusic"]
    audioArtistText = lang.mainMenu["unknownArtist"]

    page.window.left = 200
    page.window.top = 100
    page.window.height = 600
    page.window.width = 800
    page.window.min_height = 360
    page.window.min_width = 540
    page.padding = 10
    page.title = "Simplay Player"
    await page.window.center()
    # page.window.icon = "./asset/spicon.ico"
    # page.window.title_bar_hidden = True
    log_init.logging.info("Window created")

    if cfg.cfgData["appearances"][0]["mode"] == "sys":
        page.theme_mode = ft.ThemeMode.SYSTEM
    elif cfg.cfgData["appearances"][0]["mode"] == "light":
        page.theme_mode = ft.ThemeMode.LIGHT
    elif cfg.cfgData["appearances"][0]["mode"] == "dark":
        page.theme_mode = ft.ThemeMode.DARK

    if cfg.cfgData["appearances"][0]["rtl"] == True:
        page.rtl = True
    else:
        page.rtl = False

    page.theme = ft.Theme(color_scheme_seed=ft.Colors.BLUE)
    if lang.langInfo["font"] == "":
        page.fonts = {"Inter": "Inter.ttc"}
        page.theme.font_family = "Inter"
    else:
        if platform_check.currentOS == "windows":
            page.theme.font_family = lang.langInfo["font"][0]["windows"]
        elif platform_check.currentOS == "darwin":
            page.theme.font_family = lang.langInfo["font"][0]["macos"]
        else:
            page.theme.font_family = lang.langInfo["font"][0]["linux"]
    log_init.logging.info("Assets loaded")

    # 快捷键
    async def keyboardEventTrack(e: ft.KeyboardEvent):
        log_init.logging.info("Keyboard event")
        if f"{e.key}" == " ":
            await playOrPauseMusic(0)
            log_init.logging.info("Press space bar to play/pause audio")
        if (e.ctrl or e.meta) and e.key.lower() == "h":
            await hideShowMenuBar(0)
            log_init.logging.info("Press Ctrl-H to hide/show menu bar")

    page.on_keyboard_event = keyboardEventTrack
    log_init.logging.info("keyboardEventTrack loaded")

    async def windowEvent(e):
        if e.type == ft.WindowEventType.CLOSE:
            await closeWindow(e)

    page.window.prevent_close = True
    page.window.on_event = windowEvent
    log_init.logging.info("windowEvent loaded")

    async def closeWindow(e):
        nonlocal closing
        if closing:
            return
        closing = True
        if progress_task:
            progress_task.cancel()
        log_init.logging.info("Closing window; cancelling pending loads")
        current = asyncio.current_task()
        for task in list(active_loads):
            if task is not current:
                task.cancel()
        try:
            await work.close()
        except (asyncio.TimeoutError, RuntimeError):
            log_init.logging.exception("Audio cleanup failed during shutdown")
        finally:
            await page.window.destroy()

    def reportError(e):
        log_init.logging.error("Flet page error: %s", e.data)

    def disconnected(e):
        nonlocal closing
        closing = True
        work.closed = True
        if progress_task:
            progress_task.cancel()
        work.audioLoaded = work.playWhenLoaded = False
        for task in list(active_loads):
            task.cancel()
        log_init.logging.warning(
            "Client disconnected; pending playback operations invalidated"
        )

    page.on_error = reportError
    page.on_disconnect = disconnected

    async def hideShowMenuBar(e):
        async with menu_lock:
            # Keep the menu subtree mounted; let the pointer-up finish before collapse.
            await asyncio.sleep(0.2)
            if closing:
                return
            hidden = menuBar_panel.height == 0
            menuBar_panel.height = 44 if hidden else 0
            menuBar_panel.opacity = 1 if hidden else 0
            menuBar_panel.disabled = not hidden
            restoreMenuBar_btn.visible = not hidden
            page.update()
            log_init.logging.info("Menu bar %s", "shown" if hidden else "hidden")

    def alwaysOnTop(e):
        if page.window.always_on_top == False:
            page.window.always_on_top = True
            windowOnTop_btn.icon = ft.Icons.PUSH_PIN
            windowOnTop_btn.tooltip = lang.tooltips["cancelAlwaysOnTop"]
        elif page.window.always_on_top == True:
            page.window.always_on_top = False
            windowOnTop_btn.icon = ft.Icons.PUSH_PIN_OUTLINED
            windowOnTop_btn.tooltip = lang.tooltips["alwaysOnTop"]
        page.update()
        log_init.logging.info("Page updated")

    def windowsToastNotify():
        if toastImportError:
            return
        toaster = WindowsToaster("Simplay Player")
        sysToast = Toast()
        image_path = str(Path(currentDir) / "asset" / "simplay.png")
        if os.path.exists(image_path):
            log_init.logging.info("./asset/simplay.png exist")
            sysToast.AddImage(ToastDisplayImage.fromPath(image_path))
            log_init.logging.info("Toast image loaded")
        else:
            log_init.logging.warning("Cannot load toast image")
        sysToast.text_fields = [
            lang.mainMenu["songLoaded"],
            work.audioArtistText + " - " + work.audioTitleText,
        ]
        toaster.show_toast(sysToast)
        log_init.logging.info("Toast Notify")

    def notify(message):
        if closing:
            return
        page.show_dialog(ft.SnackBar(ft.Text(message)))

    async def pickFilesDialogHandler(e):
        result = await pickFilesDialog.pick_files(
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=sorted(ext[1:] for ext in AUDIO_EXTENSIONS),
        )
        if result and result[0].path:
            path = result[0].path
            addSong(path)
            await readSong(path)

    async def pickSonglistDialogHandler(e):
        directory = await pickSonglistDialog.get_directory_path()
        if not directory:
            return
        songs = await asyncio.to_thread(
            lambda: sorted(
                str(path)
                for path in Path(directory).rglob("*")
                if path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS
            )
        )
        if not songs:
            notify(lang.dialog["noAudioFiles"])
            return
        for path in songs:
            addSong(path)
        await readSong(songs[0])

    playlist_paths = set()

    def addSong(path):
        if path not in playlist_paths:
            playlist_paths.add(path)
            songlist_tiles.controls.append(audioTile(path))

    pickFilesDialog = ft.FilePicker()
    pickSonglistDialog = ft.FilePicker()

    def refreshLyrics():
        lyrics_before.value = work.lyricsBefore
        lyrics_text.value = work.lyricsText
        lyrics_after.value = work.lyricsAfter

    def refreshProgress():
        if not work.progressChanging:
            audioProgressBar.value = work.audioProgressBar_value
        audioProgressStatus.value = work.audioProgressStatus_value
        audioProgressBar.label = work.currentLength
        refreshLyrics()

    def audioInfoUpdate():
        nonlocal audioTitleText, audioArtistText
        audioTitleText = work.audioTitleText
        audioArtistText = work.audioArtistText
        audioCover.src = work.audioCover_src
        audioTitle.value = audioTitleText
        audioArtistAndAlbum.value = audioArtistText
        if work.audioAlbumText:
            audioArtistAndAlbum.value += " · " + work.audioAlbumText

    async def prepareSource(source, play_now):
        async with work.command_lock:
            if closing:
                return
            was_loaded = work.audioLoaded
            same_source = (
                work.playAudio is not None
                and work.playAudio.src == source
                and was_loaded
            )
            work.loading = True
            work.source_generation += 1
            work.audioLoaded = False
            try:
                if work.playAudio and was_loaded:
                    await asyncio.wait_for(work.playAudio.pause(), timeout=5)
                previous_duration = work.duration_ms
                work.playWhenLoaded = play_now
                work.audioFile = source
                work.resetProgress()
                if same_source:
                    await asyncio.wait_for(work.playAudio.seek(0), timeout=5)
                    work.duration_ms = previous_duration
                    work.updateProgress()
                    work.audioLoaded = True
                else:
                    source_loaded.clear()
                    previous = work.playAudio
                    if previous:
                        previous.on_loaded = previous.on_duration_change = None
                        previous.on_state_change = previous.on_position_change = None
                        await asyncio.wait_for(previous.release(), timeout=3)
                    # A new service identifies this source's events; late callbacks
                    # from the previous service cannot mutate the new track.
                    work.createAudio(
                        source,
                        on_loaded=loadAudio,
                        on_duration_change=durationChanged,
                        on_state_change=stateChanged,
                    )
                    page.update()
                    await asyncio.wait_for(source_loaded.wait(), timeout=20)
                if closing:
                    return
                work.audioLoaded = True
            finally:
                work.loading = False
        if work.playWhenLoaded and not closing:
            work.playWhenLoaded = False
            await work.startPlayback()
        ctrlRowUpdate()
        refreshProgress()
        page.update()

    def track_load(handler):
        @wraps(handler)
        async def tracked(*args, **kwargs):
            if closing:
                return
            task = asyncio.current_task()
            active_loads.add(task)
            try:
                return await handler(*args, **kwargs)
            finally:
                active_loads.discard(task)

        return tracked

    @track_load
    async def readSong(path, play_now=None):
        async with load_lock:
            if closing:
                return
            loading.visible = True
            page.update()
            try:
                if not Path(path).is_file():
                    raise FileNotFoundError(path)
                metadata = AudioPlayer()
                await asyncio.to_thread(metadata.audioInfoUpdate, path)
                if closing:
                    return
                for field in (
                    "audioTitleText",
                    "audioArtistText",
                    "audioAlbumText",
                    "audioCover_src",
                    "audioInfo",
                ):
                    setattr(work, field, getattr(metadata, field))
                lyricFile = str(Path(path).with_suffix(".lrc"))
                await prepareSource(
                    path,
                    cfg.cfgData["play"][0]["immediatelyPlay"]
                    if play_now is None
                    else play_now,
                )
                if Path(lyricFile).is_file():
                    try:
                        lines = await asyncio.to_thread(
                            Path(lyricFile).read_text, encoding="utf-8-sig"
                        )
                        if not closing:
                            work.parseLyrics(lines.splitlines())
                    except (OSError, UnicodeError):
                        log_init.logging.warning(
                            "Cannot read lyrics: %s", lyricFile, exc_info=True
                        )
                if closing:
                    return
                audioInfoUpdate()
                onlineAudioSign.visible = False
                refreshLyrics()
                notify(
                    lang.mainMenu["songLoaded"]
                    + "\n"
                    + audioArtistText
                    + " - "
                    + audioTitleText
                )
                if platform_check.currentOS == "windows" and not toastImportError:
                    try:
                        windowsToastNotify()
                    except Exception:
                        log_init.logging.warning(
                            "Windows notification failed", exc_info=True
                        )
            except (OSError, asyncio.TimeoutError, RuntimeError):
                work.audioLoaded = work.playWhenLoaded = False
                log_init.logging.exception("Cannot load song: %s", path)
                notify(lang.dialog["audioLoadError"])
            finally:
                if not closing:
                    loading.visible = False
                    page.update()

    async def loadAudio(e):
        if not closing and e.control is work.playAudio:
            source_loaded.set()

    def durationChanged(e):
        if closing:
            return
        work.durationChanged(e)
        refreshProgress()
        page.update()

    async def stateChanged(e):
        if closing:
            return
        try:
            await work.stateSet(e)
        except (asyncio.TimeoutError, RuntimeError):
            work.resetPlay()
            log_init.logging.exception("Could not restart completed track")
        if not closing:
            ctrlRowUpdate()
            page.update()

    @track_load
    async def audioFromUrlInfo(e):
        async with load_lock:
            if closing:
                return
            loading.visible = True
            page.update()
            song_id = songID_input.value or ""
            try:
                metadata = AudioPlayer()
                result = await asyncio.to_thread(metadata.audioFromUrlInfo, song_id)
                if closing:
                    return
                if result is not True:
                    notify(
                        lang.dialog["vipOrNoCopyrightAlert"]
                        if result == "vipSongOrNoCopyright"
                        else lang.dialog["errorPrompt"]
                    )
                    return
                for field in (
                    "audioTitleText",
                    "audioArtistText",
                    "audioAlbumText",
                    "audioCover_src",
                    "audioInfo",
                    "audioUrl",
                ):
                    setattr(work, field, getattr(metadata, field))
                await prepareSource(
                    work.audioUrl, cfg.cfgData["play"][0]["immediatelyPlay"]
                )
                if closing:
                    return
                audioInfoUpdate()
                onlineAudioSign.visible = True
                closeSongWeb_dlg(e)
                try:
                    await asyncio.to_thread(metadata.lyricUrlRead, song_id)
                    if not closing:
                        work.lyrics = metadata.lyrics
                        work.lyric_times = metadata.lyric_times
                        work.lyricsProcess()
                except (requests.RequestException, ValueError):
                    log_init.logging.warning(
                        "Cannot fetch online lyrics", exc_info=True
                    )
                refreshLyrics()
            except (
                requests.RequestException,
                ValueError,
                KeyError,
                asyncio.TimeoutError,
                RuntimeError,
            ):
                log_init.logging.exception("Cannot fetch online song")
                notify(lang.dialog["onlineLoadError"])
            finally:
                if not closing:
                    loading.visible = False
                    page.update()

    def audioTile(song):
        async def play_song(e):
            await readSong(song, play_now=True)

        return ft.Row(
            controls=[
                ft.Icon(ft.Icons.MUSIC_NOTE_OUTLINED),
                ft.Text(
                    Path(song).name, expand=True, overflow=ft.TextOverflow.ELLIPSIS
                ),
                ft.IconButton(ft.Icons.PLAY_CIRCLE_FILLED_OUTLINED, on_click=play_song),
            ],
        )

    # 歌词显示/隐藏
    def lyricShow(e):
        if lyrics_text.visible == True:
            lyrics_before.visible = False
            lyrics_text.visible = False
            lyrics_after.visible = False
            lyrics_btn.icon = ft.Icons.LYRICS_OUTLINED
        elif lyrics_text.visible == False:
            lyrics_before.visible = True
            lyrics_text.visible = True
            lyrics_after.visible = True
            lyrics_btn.icon = ft.Icons.LYRICS
        page.update()

    def ctrlRowUpdate():
        playPause_btn.icon = work.playPause_btn_icon
        page.title = work.page_title

    # 歌曲播放/暂停
    async def playOrPauseMusic(e):
        if closing:
            return
        try:
            if work.audioFile is not None:
                await work.playOrPauseMusic()
                ctrlRowUpdate()
        except (asyncio.TimeoutError, RuntimeError):
            log_init.logging.exception("Playback command failed")
            notify(lang.dialog["audioLoadError"])
        if not closing:
            page.update()

    def autoStopKeepAudioProgress(e):
        work.autoStopKeepAudioProgress(e)

    def previewProgress(e):
        if not work.progressChanging or not work.duration_ms:
            return
        target = int(work.duration_ms * (e.control.value or 0) / 1000)
        audioProgressStatus.value = (
            f"{work.secondConvert(target // 1000)}/{work.totalLength}"
        )
        audioProgressBar.label = work.secondConvert(target // 1000)
        page.update()

    async def pollAudioProgress():
        while not closing:
            await asyncio.sleep(0.25)
            try:
                if await work.refreshPosition() and not closing:
                    refreshProgress()
                    if page.route == "/":
                        audioProgressRow.update()
                        audioProgressStatus.update()
                        lyrics_before.update()
                        lyrics_text.update()
                        lyrics_after.update()
            except (asyncio.TimeoutError, RuntimeError):
                if not closing:
                    log_init.logging.warning(
                        "Could not poll native audio position", exc_info=True
                    )

    async def progressCtrl(e):
        try:
            await work.progressCtrl(audioProgressBar.value)
            refreshProgress()
        except (asyncio.TimeoutError, RuntimeError):
            log_init.logging.exception("Seek failed")
        if not closing:
            page.update()

    # 单曲循环设置
    def enableOrDisableRepeat(e):
        work.enableOrDisableRepeat(e)
        if work.loopOpen == False:
            playInRepeat_btn.icon = ft.Icons.REPEAT_ONE_OUTLINED
        elif work.loopOpen == True:
            playInRepeat_btn.icon = ft.Icons.REPEAT_ONE_ON_OUTLINED
        page.update()
        log_init.logging.info("Page updated")

    # 打开音量面板
    def openVolumePanel(e):
        if volume_panel.visible == True:
            volume_panel.visible = False
            log_init.logging.info("Volume panel not visiable")
        elif volume_panel.visible == False:
            volume_panel.visible = True
            log_init.logging.info("Volume panel visiable")
        page.update()
        log_init.logging.info("Page updated")

    # 改变音量
    def volumeChange(e):
        work.volumeChange(volume_silder.value)
        volume_btn.icon = work.volume_btn
        page.update()

    # 播放列表
    def audioListCtrl(e):
        if audioListShown == False:
            showAudioList(0)
        elif audioListShown == True:
            hideAudioList(0)

    def showAudioList(e):
        nonlocal audioListShown
        audioList_menu.visible = True
        audioList_menu.offset = ft.Offset(0, 0)
        audioListShown = True
        log_init.logging.info("Audio list shown")
        audioList_menu.update()
        log_init.logging.info("audioList_menu updated")

    def hideAudioList(e):
        nonlocal audioListShown
        audioList_menu.visible = False
        audioListShown = False
        log_init.logging.info("Audio list disappeared")
        audioList_menu.update()
        log_init.logging.info("audioList_menu updated")

    # 关闭窗口
    def closeSongWeb_dlg(e):
        if songWeb_dlg:
            songWeb_dlg.open = False
            page.update()

    songID_hint = ft.Text(value=lang.dialog["songIdHint"])
    songID_input = ft.TextField(label="", autofocus=True, on_submit=audioFromUrlInfo)
    songWeb_dlg = None

    def getSongFromWebsite(e):
        nonlocal songWeb_dlg
        songWeb_dlg = ft.AlertDialog(
            adaptive=True,
            title=ft.Text(value=lang.dialog["songIdInput"]),
            content=ft.Column(
                controls=[songID_hint, songID_input], height=100, width=400
            ),
            actions=[
                ft.TextButton(
                    lang.dialog["cancel"],
                    icon=ft.Icons.CLOSE_OUTLINED,
                    on_click=closeSongWeb_dlg,
                ),
                ft.FilledButton(
                    lang.dialog["ok"],
                    icon=ft.Icons.CHECK_OUTLINED,
                    on_click=audioFromUrlInfo,
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        page.show_dialog(songWeb_dlg)
        page.update()
        log_init.logging.info("Song URL dialog opened")

    # 媒体信息
    def openAudioInfoDlg(e):
        audioInfo_dlg = ft.AlertDialog(
            title=ft.Text(value=lang.mainMenu["moreInfo"]),
            content=ft.Text(value=work.audioInfo, size=10),
        )
        page.show_dialog(audioInfo_dlg)
        page.update()
        log_init.logging.info("Dialog audioInfo_dlg opened")

    # 检查更新
    @track_load
    async def checkForUpdate(e):
        def closeFindUpdDlg(e):
            page.pop_dialog()
            page.update()
            log_init.logging.info("Dialog findUpd_dlg closed")

        content = await asyncio.to_thread(update.update, ver)
        if closing:
            return
        if content == "ERR":
            snackbar = ft.SnackBar(ft.Text(value=lang.dialog["updateTimeout"]))
            page.show_dialog(snackbar)
            page.update()
            log_init.logging.info("Snack Bar loaded - updateTimeout")
        elif content == "NUL":
            snackbar = ft.SnackBar(ft.Text(value=lang.dialog["youAreUsingLatest"]))
            page.show_dialog(snackbar)
            log_init.logging.info("Snack Bar pop-up(VLT)")
            page.update()
        else:
            downloadUrl = update.get_link()
            # 定义“发现更新”窗口
            findUpd_dlg = ft.AlertDialog(
                title=ft.Text(value=lang.dialog["findUpdate"]),
                content=ft.Column(
                    controls=[ft.Markdown(content, selectable=True)],
                    scroll=ft.ScrollMode.AUTO,
                    width=450,
                ),
                actions=[
                    ft.Row(
                        controls=[
                            ft.TextButton(
                                content=lang.dialog["cancel"],
                                icon=ft.Icons.CLOSE_OUTLINED,
                                on_click=closeFindUpdDlg,
                            ),
                            ft.FilledButton(
                                content=lang.dialog["update"],
                                icon=ft.Icons.UPLOAD_OUTLINED,
                                url=downloadUrl,
                            ),
                        ],
                        alignment=ft.MainAxisAlignment.END,
                    )
                ],
            )
            page.show_dialog(findUpd_dlg)
            page.update()
            log_init.logging.info("Dialog findUpd_dlg opened")

    # 关于信息
    def openAboutDlg(e):
        about_dlg = ft.AlertDialog(
            title=ft.Text(value=lang.mainMenu["about"]),
            content=ft.Markdown(
                "__Simplay Player__\n\rMaintained by suntrise & open source community\n\rFormally by WhatDamon\n\r- Version: "
                + ver
                + "\n\r- Powered by: Flet, Tinytag\n\r- Python: "
                + platform.python_version()
                + "\n\r- OS: "
                + platform.platform()
                + "-"
                + platform.machine(),
                selectable=True,
            ),
            actions=[
                ft.Row(
                    controls=[
                        ft.TextButton(
                            content=lang.dialog["githubRepo"],
                            icon=ft.Icons.COLLECTIONS_BOOKMARK_OUTLINED,
                            url="https://github.com/WhatDamon/Simplay-Player/",
                        )
                    ],
                    alignment=ft.MainAxisAlignment.END,
                )
            ],
        )
        page.show_dialog(about_dlg)
        page.update()
        log_init.logging.info("Dialog about_dlg opened")

    async def displaySettings(e):
        if len(page.views) == 1:
            page.views.append(settings.view)
        await page.push_route("/settings")
        audioList_menu.visible = False
        page.update()

    async def viewPop(e):
        if len(page.views) > 1:
            page.views.pop()
            await page.push_route(page.views[-1].route)
            audioList_menu.visible = audioListShown
            page.update()

    # 窗口置顶按钮
    windowOnTop_btn = ft.IconButton(
        icon=ft.Icons.PUSH_PIN_OUTLINED,
        tooltip=lang.tooltips["alwaysOnTop"],
        icon_size=20,
        width=40,
        height=40,
        on_click=alwaysOnTop,
    )

    hideMenuBar_btn = ft.IconButton(
        icon=ft.Icons.KEYBOARD_ARROW_UP_OUTLINED,
        icon_size=20,
        width=40,
        height=40,
        tooltip=lang.tooltips["hideMenuBar"],
        on_click=hideShowMenuBar,
    )
    machineTranslateWarning_icon = ft.Container(
        content=ft.Icon(
            ft.Icons.WARNING_AMBER_OUTLINED, size=20, color=ft.Colors.AMBER_700
        ),
        width=40,
        height=40,
        alignment=ft.Alignment.CENTER,
        tooltip=lang.infomation["machineTranslate"],
        visible=lang.langInfo["machineTranslated"],
    )
    menuActions = ft.Row(
        controls=[windowOnTop_btn, hideMenuBar_btn, machineTranslateWarning_icon],
        spacing=0,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        tight=False,
    )

    # 菜单栏
    menuBar = ft.MenuBar(
        expand=True,
        controls=[
            ft.SubmenuButton(
                content=ft.Text(value=lang.menuBar["files"]),
                controls=[
                    ft.MenuItemButton(
                        content=ft.Text(value=lang.menuBar["openFile"]),
                        leading=ft.Icon(ft.Icons.FILE_OPEN_OUTLINED),
                        on_click=pickFilesDialogHandler,
                    ),
                    ft.MenuItemButton(
                        content=ft.Text(value=lang.menuBar["openSonglist"]),
                        leading=ft.Icon(ft.Icons.PLAYLIST_ADD_OUTLINED),
                        on_click=pickSonglistDialogHandler,
                    ),
                    ft.SubmenuButton(
                        content=ft.Text(value=lang.menuBar["getFromMusicWebsite"]),
                        leading=ft.Icon(ft.Icons.TRAVEL_EXPLORE_OUTLINED),
                        controls=[
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["getWebMusic"]),
                                leading=ft.Icon(ft.Icons.MUSIC_NOTE_OUTLINED),
                                on_click=getSongFromWebsite,
                            ),
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["getWebAlbum"]),
                                disabled=True,
                                leading=ft.Icon(ft.Icons.ALBUM_OUTLINED),
                            ),
                        ],
                    ),
                    ft.MenuItemButton(
                        content=ft.Text(value=lang.menuBar["exit"]),
                        leading=ft.Icon(ft.Icons.EXIT_TO_APP_OUTLINED),
                        on_click=closeWindow,
                    ),
                ],
            ),
            ft.SubmenuButton(
                content=ft.Text(value=lang.menuBar["play"]),
                controls=[
                    ft.SubmenuButton(
                        content=ft.Text(value=lang.menuBar["channels"]),
                        leading=ft.Icon(ft.Icons.TUNE_OUTLINED),
                        controls=[
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["balance"]),
                                leading=ft.Icon(ft.Icons.WIDTH_NORMAL),
                                on_click=work.balanceMiddle,
                            ),
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["shiftLeft"]),
                                leading=ft.Icon(ft.Icons.ARROW_BACK_OUTLINED),
                                on_click=work.balanceLeft,
                            ),
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["shiftRight"]),
                                leading=ft.Icon(ft.Icons.ARROW_FORWARD_OUTLINED),
                                on_click=work.balanceRight,
                            ),
                        ],
                    ),
                    ft.SubmenuButton(
                        content=ft.Text(value=lang.menuBar["position"]),
                        leading=ft.Icon(ft.Icons.TIMER_OUTLINED),
                        controls=[
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["forward10s"]),
                                leading=ft.Icon(ft.Icons.ARROW_FORWARD_OUTLINED),
                                on_click=work.audioForward10sec,
                            ),
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["back10s"]),
                                leading=ft.Icon(ft.Icons.ARROW_BACK_OUTLINED),
                                on_click=work.audioBack10sec,
                            ),
                        ],
                    ),
                    ft.SubmenuButton(
                        content=ft.Text(value=lang.menuBar["speed"]),
                        leading=ft.Icon(ft.Icons.SPEED_OUTLINED),
                        controls=[
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["0.5x"]),
                                leading=ft.Icon(ft.Icons.ARROW_BACK_OUTLINED),
                                on_click=work.rateChangeTo05,
                            ),
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["1x"]),
                                leading=ft.Icon(ft.Icons.ONE_X_MOBILEDATA_OUTLINED),
                                on_click=work.rateChangeTo10,
                            ),
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["1.5x"]),
                                leading=ft.Icon(ft.Icons.ARROW_FORWARD_OUTLINED),
                                on_click=work.rateChangeTo15,
                            ),
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["2x"]),
                                leading=ft.Icon(ft.Icons.ROCKET_LAUNCH_OUTLINED),
                                on_click=work.rateChangeTo20,
                            ),
                        ],
                    ),
                    ft.MenuItemButton(
                        content=ft.Text(value=lang.menuBar["volume"]),
                        leading=ft.Icon(ft.Icons.VOLUME_UP_OUTLINED),
                        on_click=openVolumePanel,
                    ),
                    ft.MenuItemButton(
                        content=ft.Text(value=lang.menuBar["lyrics"]),
                        leading=ft.Icon(ft.Icons.LYRICS_OUTLINED),
                        on_click=lyricShow,
                    ),
                    ft.SubmenuButton(
                        content=ft.Text(value=lang.menuBar["mode"]),
                        disabled=True,
                        leading=ft.Icon(ft.Icons.PLAYLIST_PLAY_OUTLINED),
                        controls=[
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["playInOrder"]),
                                leading=ft.Icon(ft.Icons.PLAYLIST_PLAY_OUTLINED),
                            ),
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["loop"]),
                                leading=ft.Icon(ft.Icons.REPEAT_OUTLINED),
                            ),
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["repeat"]),
                                leading=ft.Icon(ft.Icons.REPEAT_ONE_OUTLINED),
                            ),
                            ft.MenuItemButton(
                                content=ft.Text(value=lang.menuBar["shuffle"]),
                                leading=ft.Icon(ft.Icons.SHUFFLE_OUTLINED),
                            ),
                        ],
                    ),
                    ft.MenuItemButton(
                        content=ft.Text(value=lang.menuBar["audioInfo"]),
                        leading=ft.Icon(ft.Icons.INFO_OUTLINE),
                        on_click=openAudioInfoDlg,
                    ),
                ],
            ),
            ft.SubmenuButton(
                content=ft.Text(value=lang.menuBar["help"]),
                controls=[
                    ft.MenuItemButton(
                        content=ft.Text(value=lang.menuBar["update"]),
                        leading=ft.Icon(ft.Icons.UPLOAD_OUTLINED),
                        on_click=checkForUpdate,
                    ),
                    ft.MenuItemButton(
                        content=ft.Text(value=lang.menuBar["about"]),
                        leading=ft.Icon(ft.Icons.QUESTION_MARK_OUTLINED),
                        on_click=openAboutDlg,
                    ),
                ],
            ),
        ],
        style=ft.MenuStyle(
            bgcolor=ft.Colors.TRANSPARENT,
            elevation=0,
            padding=0,
        ),
    )

    restoreMenuBar_btn = ft.IconButton(
        icon=ft.Icons.KEYBOARD_ARROW_DOWN_OUTLINED,
        icon_size=20,
        width=40,
        height=40,
        tooltip=lang.tooltips["showMenuBar"],
        visible=False,
        on_click=hideShowMenuBar,
    )
    audioCover = ft.Image(src="track.png", width=128, height=128, border_radius=8)
    audioTitle = ft.Text(
        audioTitleText,
        weight=ft.FontWeight.BOLD,
        size=25,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    onlineAudioSign = ft.Icon(
        ft.Icons.WIFI_OUTLINED,
        size=16,
        visible=False,
        tooltip=lang.tooltips["onlineMusic"],
    )
    audioArtistAndAlbum = ft.Text(audioArtistText, size=18, opacity=0.9)
    audioProgressStatus = ft.Text("00:00/00:00", size=15, opacity=0.9)
    audioDetail = ft.Column(
        controls=[
            ft.Row(controls=[audioTitle, onlineAudioSign]),
            audioArtistAndAlbum,
            audioProgressStatus,
        ],
        expand=True,
    )
    audioBasicInfo = ft.Container(
        content=ft.Row(
            controls=[audioCover, audioDetail, restoreMenuBar_btn],
            vertical_alignment=ft.CrossAxisAlignment.START,
        ),
        padding=3,
    )

    audioProgressBar = ft.Slider(
        min=0,
        max=1000,
        tooltip=lang.tooltips["audioPosition"],
        on_change_start=autoStopKeepAudioProgress,
        on_change=previewProgress,
        label="00:00",
        on_change_end=progressCtrl,
    )

    audioProgressRow = slider_row(audioProgressBar, "audio-position")

    skipPrevious_btn = ft.IconButton(
        icon=ft.Icons.SKIP_PREVIOUS_OUTLINED,
        tooltip=lang.tooltips["skipPrevious"],
        icon_size=25,
        disabled=True,
    )
    playPause_btn = ft.IconButton(
        icon=ft.Icons.PLAY_CIRCLE_FILLED_OUTLINED,
        tooltip=lang.tooltips["playOrPause"],
        icon_size=35,
        on_click=playOrPauseMusic,
    )
    skipNext_btn = ft.IconButton(
        icon=ft.Icons.SKIP_NEXT_OUTLINED,
        tooltip=lang.tooltips["skipNext"],
        icon_size=25,
        disabled=True,
    )

    volume_btn = ft.IconButton(
        icon=ft.Icons.VOLUME_UP_OUTLINED,
        tooltip=lang.tooltips["volume"],
        icon_size=20,
        on_click=openVolumePanel,
    )
    volume_silder = ft.Slider(
        min=0,
        max=100,
        divisions=100,
        label="{value}",
        value=cfg.cfgData["play"][0]["defaultVolume"],
        scale=0.9,
        opacity=0.9,
        on_change=volumeChange,
    )
    volumeRow = slider_row(volume_silder, "audio-volume")
    volume_panel = ft.Card(
        content=volumeRow,
        visible=False,
        height=46,
        width=200,
        shape=ft.RoundedRectangleBorder(radius=100),
    )

    lyrics_btn = ft.IconButton(
        icon=ft.Icons.LYRICS,
        tooltip=lang.tooltips["lyrics"],
        icon_size=20,
        visible=True,
        on_click=lyricShow,
    )
    playInRepeat_btn = ft.IconButton(
        icon=ft.Icons.REPEAT_ONE_ON_OUTLINED
        if work.loopOpen
        else ft.Icons.REPEAT_ONE_OUTLINED,
        tooltip=lang.tooltips["playRepeat"],
        icon_size=20,
        visible=True,
        on_click=enableOrDisableRepeat,
    )
    audioList_btn = ft.IconButton(
        icon=ft.Icons.LIBRARY_MUSIC_OUTLINED,
        tooltip=lang.tooltips["songList"],
        icon_size=20,
        on_click=audioListCtrl,
    )

    songlist_tiles = ft.ListView(controls=[], height=380, spacing=0)
    audioList_menu = ft.Container(
        content=ft.Column(
            controls=[
                ft.Row(
                    controls=[
                        ft.Text(
                            value=lang.songList["songList"],
                            size=20,
                            weight=ft.FontWeight.BOLD,
                        ),
                        ft.IconButton(icon=ft.Icons.CLOSE, on_click=hideAudioList),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                songlist_tiles,
            ]
        ),
        left=10,
        top=65,
        width=300,
        height=450,
        bgcolor=ft.Colors.SURFACE_CONTAINER_HIGH,
        border_radius=6,
        padding=8,
        offset=ft.Offset(-2, 0),
        visible=False,
        animate_offset=ft.Animation(300, ft.AnimationCurve.EASE_IN_OUT_CUBIC),
    )

    audioInfo_btn = ft.IconButton(
        icon=ft.Icons.INFO_OUTLINE,
        tooltip=lang.tooltips["audioInfo"],
        icon_size=20,
        on_click=openAudioInfoDlg,
    )
    settings_btn = ft.IconButton(
        icon=ft.Icons.SETTINGS_OUTLINED,
        tooltip=lang.tooltips["settings"],
        icon_size=20,
        on_click=displaySettings,
    )

    lyrics_before = ft.Text(size=16, visible=True, color=ft.Colors.GREY)
    lyrics_text = ft.Text(size=20, visible=True, weight=ft.FontWeight.BOLD)
    lyrics_after = ft.Text(size=16, visible=True, color=ft.Colors.GREY)

    playbackCtrl_row = ft.Row(
        controls=[
            skipPrevious_btn,
            playPause_btn,
            skipNext_btn,
            volume_btn,
            volume_panel,
        ],
        spacing=1,
    )
    moreBtns_row = ft.Row(
        controls=[
            lyrics_btn,
            playInRepeat_btn,
            audioList_btn,
            audioInfo_btn,
            settings_btn,
        ]
    )
    btns_row = ft.Row(
        controls=[playbackCtrl_row, moreBtns_row],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
    )

    releaseWarning = ft.Text(visible=False, size=10, color=ft.Colors.GREY)
    if "pre" in ver:
        releaseWarning.value = (
            f"Pre-release version for testing purposes only! Current Version: {ver}"
        )
        log_init.logging.warning("You are using a pre-release version")
        releaseWarning.visible = True
        page.update()
    if "debug" in ver:
        releaseWarning.value = (
            f"Debug version for development use! Current Version: {ver}"
        )
        log_init.logging.warning("You are using a debug version")
        releaseWarning.visible = True
        page.update()
    if "experiment" in ver:
        releaseWarning.value = (
            f"Experimental version for develop and testing! Current Version: {ver}"
        )
        log_init.logging.warning("You are using a experiment version")
        releaseWarning.visible = True
        page.update()

    page.overlay.append(audioList_menu)
    log_init.logging.info("Append audioList_menu")
    # Constrain the outside only when collapsed: the menu stays mounted at 44px.
    menuBar_panel = ft.Container(
        content=ft.Row(
            controls=[menuBar, menuActions],
            spacing=0,
            height=44,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        height=44,
        padding=ft.Padding.symmetric(horizontal=4),
        bgcolor=ft.Colors.SURFACE_CONTAINER_LOW,
        border_radius=8,
        clip_behavior=ft.ClipBehavior.HARD_EDGE,
    )
    main_pageView = ft.View(
        route="/",
        controls=[
            ft.Column(
                controls=[
                    menuBar_panel,
                    loading,
                    audioBasicInfo,
                    releaseWarning,
                    audioProgressRow,
                    btns_row,
                    lyrics_before,
                    lyrics_text,
                    lyrics_after,
                ]
            )
        ],
        scroll=ft.ScrollMode.AUTO,
    )
    page.views.clear()
    page.views.append(main_pageView)
    await page.push_route("/")
    page.update()
    log_init.logging.info("Set to page: main")
    page.on_view_pop = viewPop
    log_init.logging.info("Window initialization complete")

    if cfg.cfgData["lyrics"][0]["lyricsDefaultVisible"] == False:
        lyricShow(0)

    progress_task = page.run_task(pollAudioProgress)
    return work


def run_application():
    from importlib.metadata import version
    from lib.native_client import require_native_client

    try:
        require_native_client()
    except RuntimeError as error:
        import sys

        print(str(error), file=sys.stderr)
        raise SystemExit(2) from error

    instances = []

    async def start(page):
        instances.append(await main(page))

    log_init.logging.info(
        "Program start: %s; Python=%s; Flet=%s; audio=%s; OS=%s",
        ver,
        platform.python_version(),
        version("flet"),
        version("flet-audio"),
        platform.platform(),
    )
    try:
        ft.run(start, assets_dir=str(Path(__file__).resolve().parent / "asset"))
    finally:
        if any(not instance.shutdown_complete for instance in instances):
            log_init.logging.error(
                "Desktop client exited without completing window shutdown; inspect native crash reports with scripts/diagnose_runtime.py"
            )
        log_init.logging.info("Program stopped")


if __name__ == "__main__":
    run_application()
