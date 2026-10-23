"""Build the project-owned Flet client, without modifying global Flet/Flutter caches.

poetry run python scripts/build_native_client.py
Requires Flutter 3.44.9 and the target platform's desktop build tools.
"""

import argparse
import hashlib
import json
import platform
import sys
import shutil
import subprocess
import tarfile
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parents[1]
GENERATED = ROOT / "build" / "native"
PACKAGES = GENERATED / "packages"
APP = GENERATED / "client"
ARCHIVES = {
    "flet": (
        "https://pub.dev/api/archives/flet-1.0.5.tar.gz",
        "b2aa2c8b91291cff43cbff42f68dec94d2ae6d839363f0278ffd2a4674e0ff11",
    ),
    "audioplayers_darwin": (
        "https://pub.dev/api/archives/audioplayers_darwin-6.5.0.tar.gz",
        "1ca553add991384ecf421b9569da850f3ab2472ffb83f6970b0416365abc51be",
    ),
}
AUDIO_BASE = "https://raw.githubusercontent.com/flet-dev/flet/v1.0.5/sdk/python/packages/flet-audio/src/flutter/flet_audio/"
AUDIO_FILES = [
    "lib/flet_audio.dart",
    "lib/src/extension.dart",
    "lib/src/audio.dart",
    "lib/src/utils/audio.dart",
]


def run(*args, cwd=APP):
    subprocess.run(args, cwd=cwd, check=True)


def replace_once(path, before, after):
    source = path.read_text()
    if source.count(before) != 1:
        raise RuntimeError(f"Patch no longer matches {path}: {before[:70]}")
    path.write_text(source.replace(before, after, 1))


def download(url):
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    return response.content


def prepare():
    PACKAGES.mkdir(parents=True, exist_ok=True)
    for name, (url, checksum) in ARCHIVES.items():
        archive = GENERATED / f"{name}.tar.gz"
        if (
            not archive.exists()
            or hashlib.sha256(archive.read_bytes()).hexdigest() != checksum
        ):
            archive.write_bytes(download(url))
        if hashlib.sha256(archive.read_bytes()).hexdigest() != checksum:
            raise RuntimeError(f"Archive checksum mismatch: {name}")
        target = PACKAGES / name
        if target.exists():
            shutil.rmtree(target)
        target.mkdir()
        with tarfile.open(archive) as stream:
            if hasattr(tarfile, "data_filter"):
                stream.extractall(target, filter="data")
            else:
                from flet.utils import safe_tar_extractall

                safe_tar_extractall(stream, target)
    audio = PACKAGES / "flet_audio"
    audio.mkdir(exist_ok=True)
    manifest = ROOT / "native" / "audio-sources.json"
    hashes = json.loads(manifest.read_text()) if manifest.exists() else {}
    for relative in AUDIO_FILES:
        path = audio / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        cache = GENERATED / ("audio-" + relative.replace("/", "_"))
        if not cache.exists():
            cache.write_bytes(download(AUDIO_BASE + relative))
        data = cache.read_bytes()
        checksum = hashlib.sha256(data).hexdigest()
        if relative not in hashes or hashes[relative] != checksum:
            raise RuntimeError(f"Audio source checksum mismatch: {relative}")
        path.write_bytes(data)
    (audio / "pubspec.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "flet_audio",
                "version": "1.0.5",
                "publish_to": "none",
                "environment": {"sdk": ">=3.12.0 <4.0.0"},
                "dependencies": {
                    "flutter": {"sdk": "flutter"},
                    "flet": {"path": "../flet"},
                    "audioplayers": "6.6.0",
                },
            }
        )
    )
    # Keep the Material slider's OverlayPortal within its own traversal subtree.
    replace_once(
        PACKAGES / "flet/lib/src/controls/slider.dart",
        "return LayoutControl(control: widget.control, child: slider);",
        "return LayoutControl(control: widget.control, child: Overlay.wrap(\n"
        "    alwaysSizeToContent: true, clipBehavior: Clip.none, child: slider));",
    )
    darwin = (
        PACKAGES
        / "audioplayers_darwin/darwin/audioplayers_darwin/Sources/audioplayers_darwin"
    )
    shutil.copy2(
        ROOT / "native/patches/BalanceProcessor.swift",
        darwin / "BalanceProcessor.swift",
    )
    replace_once(
        darwin / "AudioplayersDarwinPlugin.swift",
        '      player.eventHandler.onLog(message: "setBalance is not currently implemented on iOS")\n      result(0)',
        '      guard let balance = args["balance"] as? Double else {\n'
        '        result(FlutterError(code: "DarwinAudioError", message: "Missing balance", details: nil))\n'
        "        return\n      }\n      player.setBalance(balance: balance)\n      result(0)",
    )
    replace_once(
        darwin / "AudioplayersDarwinPlugin.swift",
        '    } else if method == "getCurrentPosition" {',
        '    } else if method == "getBalanceDiagnostics" {\n'
        "      result(player.balanceDiagnostics())\n      return\n"
        '    } else if method == "getCurrentPosition" {',
    )
    replace_once(
        darwin / "WrappedMediaPlayer.swift",
        "  private var volume: Double",
        "  private var volume: Double\n  private let balanceProcessor = BalanceProcessor()",
    )
    replace_once(
        darwin / "WrappedMediaPlayer.swift",
        "      self.updateDuration()\n\n      self.setUpSoundCompletedObserver",
        "      self.updateDuration()\n      try await installBalanceMix()\n\n      self.setUpSoundCompletedObserver",
    )
    replace_once(
        darwin / "WrappedMediaPlayer.swift",
        "  func setVolume(volume: Double) {",
        "  func setBalance(balance: Double) { balanceProcessor.setBalance(balance) }\n\n"
        "  func balanceDiagnostics() -> [String: Any] { balanceProcessor.diagnostics() }\n\n"
        "  private func installBalanceMix() async throws {\n"
        "    guard let item = player.currentItem else { return }\n"
        "    let tracks = item.asset.tracks(withMediaType: .audio)\n"
        "    let mix = AVMutableAudioMix()\n"
        "    mix.inputParameters = try tracks.map { track in\n"
        "      let input = AVMutableAudioMixInputParameters(track: track)\n"
        "      input.audioTapProcessor = try makeBalanceTap(balanceProcessor)\n"
        "      return input\n    }\n    item.audioMix = mix\n  }\n\n"
        "  func setVolume(volume: Double) {",
    )
    replace_once(
        audio / "lib/src/audio.dart",
        "import 'dart:async';",
        "import 'dart:async';\nimport 'package:flutter/services.dart';",
    )
    replace_once(
        audio / "lib/src/audio.dart",
        '      case "get_duration":',
        '      case "get_balance_status":\n'
        '        return await const MethodChannel("xyz.luan/audioplayers")\n'
        '            .invokeMethod("getBalanceDiagnostics", {"playerId": player.playerId});\n'
        '      case "get_duration":',
    )
    # Avoid concurrent async property updates and a load event preceding parameter setup.
    replace_once(
        audio / "lib/src/audio.dart",
        '      if (srcChanged) {\n        control.triggerEvent("loaded");\n      }\n',
        "",
    )
    replace_once(
        audio / "lib/src/audio.dart",
        "      // autoplay\n",
        '      if (srcChanged) { control.triggerEvent("loaded"); }\n\n      // autoplay\n',
    )


def build(target):
    if not shutil.which("flutter"):
        raise RuntimeError(
            "Install the Flutter SDK and desktop build tools before building the client"
        )
    APP.parent.mkdir(parents=True, exist_ok=True)
    if not (APP / "pubspec.yaml").exists():
        run(
            "flutter",
            "create",
            "--platforms",
            target,
            "--project-name",
            "simplay_client",
            "--org",
            "dev.simplay",
            str(APP),
            cwd=ROOT,
        )
    prepare()
    flutter_info = json.loads(
        subprocess.check_output(["flutter", "--version", "--machine"], text=True)
    )
    flutter_source = Path(flutter_info["flutterRoot"]) / "packages/flutter"
    patch_info = json.loads(
        (ROOT / "native/patches/flutter-semantics-source.json").read_text()
    )
    original = flutter_source / "lib/src/semantics/semantics.dart"
    if hashlib.sha256(original.read_bytes()).hexdigest() != patch_info["sha256"]:
        raise RuntimeError(
            "The semantics backport requires the validated Flutter 3.44.9 SDK; the global SDK was not changed"
        )
    local_framework = PACKAGES / "flutter_framework"
    if local_framework.exists():
        shutil.rmtree(local_framework)
    shutil.copytree(
        flutter_source,
        local_framework,
        ignore=shutil.ignore_patterns(
            "test", "test_private", "test_fixes", ".dart_tool"
        ),
    )
    with (ROOT / "native/patches/flutter-semantics-3.44.9.patch").open() as patch_file:
        subprocess.run(
            ["patch", "-p1", "--batch", "--forward"],
            cwd=local_framework,
            stdin=patch_file,
            check=True,
        )
    shutil.copytree(ROOT / "native/client/lib", APP / "lib", dirs_exist_ok=True)
    shutil.copytree(ROOT / "native/client/test", APP / "test", dirs_exist_ok=True)
    pubspec = {
        "name": "simplay_client",
        "version": "1.0.5+1",
        "publish_to": "none",
        "environment": {"sdk": ">=3.12.0 <4.0.0"},
        "dependencies": {
            "flutter": {"sdk": "flutter"},
            "flet": {"path": "../packages/flet"},
            "flet_audio": {"path": "../packages/flet_audio"},
        },
        "dependency_overrides": {
            "flutter": {"path": "../packages/flutter_framework"},
            "audioplayers_darwin": {"path": "../packages/audioplayers_darwin"},
        },
        "dev_dependencies": {"flutter_test": {"sdk": "flutter"}},
        "flutter": {"uses-material-design": True},
    }
    (APP / "pubspec.yaml").write_text(yaml.safe_dump(pubspec, sort_keys=False))
    if target == "macos":
        for entitlements in (APP / "macos/Runner").glob("*.entitlements"):
            source = entitlements.read_text().replace(
                "<key>com.apple.security.app-sandbox</key>\n\t<true/>",
                "<key>com.apple.security.app-sandbox</key>\n\t<false/>",
            )
            entitlements.write_text(source)
    lock = ROOT / "native/client/pubspec.lock"
    if lock.exists():
        shutil.copy2(lock, APP / "pubspec.lock")
    run("flutter", "pub", "get")
    shutil.copy2(APP / "pubspec.lock", lock)
    run("flutter", "test", "test/semantics_regression_test.dart")
    run("flutter", "build", target, "--release")
    if target == "macos":
        source = APP / "build/macos/Build/Products/Release/simplay_client.app"
        dest = ROOT / "build/macos/SimplayPlayer.app"
    elif target == "linux":
        source = next((APP / "build/linux").glob("*/release/bundle"))
        dest = ROOT / "build/linux"
    else:
        source = next((APP / "build/windows").glob("*/runner/Release"))
        dest = ROOT / "build/windows"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(source, dest, symlinks=True)
    sys.path.insert(0, str(ROOT))
    from lib.native_client import source_fingerprint

    (ROOT / "build" / target / "client-capabilities.json").write_text(
        json.dumps(
            {
                "flet": "1.0.5",
                "material_overlay": True,
                "semantics_snapshot": True,
                "darwin_balance": target == "macos",
                "fingerprint": source_fingerprint(),
            },
            indent=2,
        )
    )
    print(f"Built native client: {dest}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        choices=["macos", "linux", "windows"],
        default={"Darwin": "macos", "Linux": "linux", "Windows": "windows"}[
            platform.system()
        ],
    )
    args = parser.parse_args()
    build(args.target)
