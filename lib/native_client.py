"""Select the project-owned client required by the Material/audio fixes."""

import hashlib
import json
import os
import platform
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def source_fingerprint():
    digest = hashlib.sha256()
    for relative in (
        "scripts/build_native_client.py",
        "native/audio-sources.json",
        "native/client/lib/main.dart",
        "native/client/lib/stable_semantics.dart",
        "native/client/pubspec.lock",
        "native/client/test/semantics_regression_test.dart",
        "native/patches/BalanceProcessor.swift",
        "native/patches/flutter-semantics-3.44.9.patch",
        "native/patches/flutter-semantics-source.json",
    ):
        digest.update(relative.encode())
        path = ROOT / relative
        if path.exists():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def require_native_client():
    target = {"Darwin": "macos", "Windows": "windows", "Linux": "linux"}.get(
        platform.system()
    )
    manifest = ROOT / "build" / str(target) / "client-capabilities.json"
    try:
        capabilities = json.loads(manifest.read_text())
    except (OSError, ValueError):
        capabilities = {}
    client = ROOT / "build" / str(target)
    if (
        capabilities.get("fingerprint") != source_fingerprint()
        or not capabilities.get("material_overlay")
        or not capabilities.get("semantics_snapshot")
    ):
        raise RuntimeError(
            "The project-owned Flet client must be built/rebuilt first:\n"
            "poetry run python scripts/build_native_client.py"
        )
    if target == "macos":
        ready = any(client.glob("*.app/Contents/MacOS/simplay_client"))
    elif target == "windows":
        ready = (client / "simplay_client.exe").is_file()
    else:
        ready = (client / "simplay_client").is_file()
    if not ready:
        raise RuntimeError(
            "Native client binary is missing; run poetry run python scripts/build_native_client.py"
        )
    os.environ["FLET_VIEW_PATH"] = str(client)
    return capabilities
