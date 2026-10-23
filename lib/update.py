"""Release lookup; called in a worker thread so network I/O cannot freeze Flet."""

import requests

from i18n import lang
from lib import log_init, platform_check


def updateApi():
    host = "api.kkgithub.com" if lang.langInfo["useKKGithub"] else "api.github.com"
    api = requests.get(
        f"https://{host}/repos/WhatDamon/Simplay-Player/releases", timeout=10
    )
    api.raise_for_status()
    allInfo = api.json()
    if not isinstance(allInfo, list) or not allInfo:
        raise ValueError("No releases returned by the update server")
    return allInfo


def versionCheck(ver):
    latest = updateApi()[0]["tag_name"]
    return ver.removeprefix("v") != latest.removeprefix("v")


def update(ver):
    try:
        release = updateApi()[0]
        latestVer = release["tag_name"]
        if ver.removeprefix("v") == latestVer.removeprefix("v"):
            return "NUL"
        content = (
            lang.update["contentCurrentVer"]
            + "v"
            + ver
            + lang.update["contentLatestVer"]
            + latestVer
            + lang.update["contentMore"]
            + (release.get("body") or "")
        )
        if release.get("prerelease"):
            content += lang.update["attention"]
        if platform_check.currentOS in ("darwin", "linux"):
            content += lang.update[platform_check.currentOS + "Compatibility"]
        return content
    except (requests.RequestException, ValueError, KeyError, TypeError):
        log_init.logging.exception("Check for update failed")
        return "ERR"


def get_link():
    if platform_check.currentOS == "windows":
        return "https://github.com/WhatDamon/Simplay-Player/releases"
    if platform_check.currentOS in ("darwin", "linux"):
        return "https://github.com/WhatDamon/Simplay-Player/actions"
    return "https://github.com/WhatDamon/Simplay-Player/releases"
