# Project-owned Flet client

This client uses the same Flet 1.0.5 protocol as the Python app. It changes two
implementation details that cannot be fixed through the stock Python API:

- Flutter semantics PR #193372 is backported into a project-local copy of the
  framework package. A full-tree semantics submission layer validates and sends
  connected, deduplicated snapshots to the native bridge; labels/actions remain enabled.
  The global Flutter SDK is not modified.
- Material Slider is wrapped in `Overlay.wrap(alwaysSizeToContent: true)` to keep
  the value indicator's OverlayPortal inside its semantics subtree. Material
  labels, divisions, hover, mouse/keyboard interaction and theme remain available.
- audioplayers_darwin 6.5.0's empty `setBalance` is implemented with an
  MTAudioProcessingTap on AVPlayer's decoded PCM. Balance attenuates the opposite
  stereo channel without altering the source, device-wide volume or playback
  timeline. The source must contain at least two channels. A mono source has no
  separate left/right channels to balance.

Build with Flutter **3.44.9** (the checked backport source) and native desktop build tools:

```bash
poetry run python scripts/build_native_client.py
poetry run python player.py
```

The generated `.app` lives in `build/macos/SimplayPlayer.app`, which Flet selects
before its global cache. No cached/global Flet installation is modified. The
build script downloads versioned official sources with checked SHA-256 hashes,
patches only generated copies, and keeps the resolved Dart dependency lock here.
The generated client is a UI host, not a packaged Python distribution. Run
`player.py` to start the application.

Tests:

```bash
poetry run python scripts/check_playback_fixes.py
poetry run python scripts/stress_native.py --seconds 180 --loop --churn --semantics-debug
```

`check_playback_fixes.py` generates stereo tones and reads input/output RMS from
the native PCM tap. It verifies left/center/right gains without asking the user
to judge speaker output or changing system audio settings. The tones are quiet
but audible while that opt-in test runs.

Upstream sources retain their own licenses in the generated package directories:
Flet (Apache-2.0), audioplayers_darwin (MIT). Application patches are MIT.

The native regression test checks that every serialized node remains reachable
from root in both traversal and hit-test order during repeated faded route
transitions with active OverlayPortal and real Material sliders. The build runs
this test before compiling the desktop host.

The desktop semantics snapshot layer deliberately uses one connected traversal
tree for both native traversal and hit testing, matching bounds to traversal
transforms. Exotic overlay accessibility traversal order may differ from stock
Flutter; pointer hit testing and visual overlay placement are unchanged. This is
a local workaround until the framework/engine fixes are available in a validated
stable runtime.

The framework backport is checked against the original `semantics.dart` SHA-256
in `patches/flutter-semantics-source.json`. A different SDK fails before applying
patches, rather than guessing how to patch it. The backport keeps the original
Flutter BSD license; the snapshot binding and audio processing tap are MIT.

Normal startup checks the source fingerprint/capability manifest and the native
binary. A stale or missing client reports the exact rebuild command instead of
silently running the unpatched stock runtime.

Validated on macOS: WAV/MP3/M4A initial autoplay, monotonic displayed position,
forward/backward seek and five balance values (-1, -0.5, 0, 0.5, 1), measured
before/after the PCM tap. Final Material + snapshot builds completed repeated
180-second semantics/route/resize/loop stress runs without new crash reports.
This is a bounded regression result, not a guarantee about every Flutter
accessibility scenario. Windows/Linux builds and streaming/protected media have
not been validated here.
