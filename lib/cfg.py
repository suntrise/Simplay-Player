import json, os
import math
from pathlib import Path
from lib import log_init

log_init.logging.info("Basic libs imported at cfg.py")

configPath = (
    Path(
        os.environ.get("FLET_APP_STORAGE_DATA", Path(__file__).resolve().parent.parent)
    )
    / "config.json"
)
cfgData = None
defaultJSON = """{
    "language": "sys",
    "appearances": [
        {
            "mode": "sys",
            "schemes": "blue",
            "rtl": false
        }
    ],
    "play": [
        {
            "immediatelyPlay": true,
            "defaultPlayInLoop": false,
            "defaultVolume": 100
        }
    ],
    "lyrics": [
        {
            "lyricsDefaultVisible": true
        }
    ],
    "online": [
        {
            "onlineAPI": "https://music.dsb.ink/api/"
        }
    ]
}
"""


def _merge_defaults(value, defaults):
    if isinstance(defaults, dict):
        supplied = value if isinstance(value, dict) else {}
        return {
            **supplied,
            **{
                key: _merge_defaults(supplied.get(key), item)
                for key, item in defaults.items()
            },
        }
    if isinstance(defaults, list):
        supplied = value if isinstance(value, list) and value else [None]
        return [_merge_defaults(supplied[0], defaults[0])]
    if isinstance(defaults, bool):
        return value if isinstance(value, bool) else defaults
    if isinstance(defaults, (int, float)):
        return (
            value
            if isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            else defaults
        )
    return value if isinstance(value, type(defaults)) else defaults


def loadConfig():
    global cfgData
    defaults = json.loads(defaultJSON)
    try:
        supplied = (
            json.loads(configPath.read_text(encoding="utf-8"))
            if configPath.exists()
            else {}
        )
    except (ValueError, UnicodeError):
        # Keep the corrupt file for diagnosis; never silently discard user data.
        backup = configPath.with_suffix(".json.invalid")
        backup.write_bytes(configPath.read_bytes())
        log_init.logging.warning("Invalid config preserved at %s", backup)
        supplied = {}
    cfgData = _merge_defaults(supplied, defaults)
    cfgData["play"][0]["defaultVolume"] = max(
        0, min(100, cfgData["play"][0]["defaultVolume"])
    )
    if cfgData["appearances"][0]["mode"] not in ("sys", "light", "dark"):
        cfgData["appearances"][0]["mode"] = "sys"
    if not configPath.exists():
        saveConfig()
    log_init.logging.info("Config loaded from %s", configPath)


def saveConfig():
    configPath.parent.mkdir(parents=True, exist_ok=True)
    temporary = configPath.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(cfgData, indent=4, ensure_ascii=False), encoding="utf-8"
    )
    temporary.replace(configPath)
    log_init.logging.info("Config saved to %s", configPath)
