"""Summarize installed dependencies and local macOS native crash signatures.

This is read-only and never uploads logs. Pass --symbols with the matching
FlutterMacOS DWARF file to turn engine offsets into source locations on macOS.
"""

import argparse
import json
import platform
import subprocess
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def crash_summary(path, symbols=None):
    # Apple .ips files have a metadata JSON line followed by a second JSON object.
    raw = path.read_text(encoding="utf-8")
    try:
        report = json.loads(raw)
    except json.JSONDecodeError:
        report = json.loads(raw.split("\n", 1)[1])
    thread = next(
        (thread for thread in report.get("threads", []) if thread.get("triggered")), {}
    )
    frames = []
    for frame in thread.get("frames", [])[:12]:
        image = report["usedImages"][frame["imageIndex"]]
        item = {
            "module": image["name"],
            "uuid": image.get("uuid"),
            "offset": hex(frame["imageOffset"]),
        }
        if frame.get("symbol"):
            item["symbol"] = frame["symbol"]
        if symbols and image["name"] == "FlutterMacOS":
            uuid_output = subprocess.check_output(
                ["dwarfdump", "--uuid", symbols], text=True
            )
            if image["uuid"].lower() not in uuid_output.lower():
                raise ValueError("DWARF UUID does not match the crashed Flutter engine")
            item["source"] = subprocess.check_output(
                [
                    "atos",
                    "-arch",
                    image["arch"],
                    "-o",
                    symbols,
                    "-l",
                    "0x100000000",
                    hex(0x100000000 + frame["imageOffset"]),
                ],
                text=True,
            ).strip()
        frames.append(item)
    return {
        "file": str(path),
        "time": report.get("captureTime"),
        "version": report.get("bundleInfo"),
        "exception": report.get("exception"),
        "frames": frames,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--crash-dir", type=Path, default=Path.home() / "Library/Logs/DiagnosticReports"
    )
    parser.add_argument(
        "--symbols", help="Path to the matching FlutterMacOS DWARF file"
    )
    parser.add_argument("--limit", type=int, default=6)
    args = parser.parse_args()
    packages = {}
    for package in ("flet", "flet-audio", "flet-desktop", "tinytag", "requests"):
        try:
            packages[package] = version(package)
        except PackageNotFoundError:
            packages[package] = "not installed"
    output = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "packages": packages,
        "crashes": [],
    }
    paths = sorted(
        [
            *args.crash_dir.glob("Flet-*.ips"),
            *args.crash_dir.glob("simplay_client-*.ips"),
        ],
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in paths[: max(0, args.limit)]:
        try:
            output["crashes"].append(crash_summary(path, args.symbols))
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
            output["crashes"].append({"file": str(path), "error": str(error)})
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
