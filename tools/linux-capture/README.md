# Linux one-frame probe

Run from the repository root. The fixture uses only Python 3 and never
opens a desktop session. Expect a 2×2 RGBA frame with checksum `cecee288`.

```sh
python3 tools/linux-capture/probe.py fixture
python3 -B -m unittest discover -s tools/linux-capture -v
```

The portal tests use PyGObject and skip when unavailable. They mock
D-Bus, pass a dummy file descriptor and exercise success and cancellation,
request timeout, cleanup, malformed descriptor replies and stream selection.
A portal-supplied uint64 PipeWire serial requires pipewiresrc with
`target-object` support. Only streams without a serial use a legacy node ID.
They do not load PipeWire or GStreamer.

## On the Ally

Use a normal user in a Wayland session with PipeWire and an active
[xdg-desktop-portal ScreenCast backend](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html).
Use system Python with PyGObject, GStreamer 1.20+ with GstApp and GstVideo
introspection, base plugins and the PipeWire GStreamer plugin. Check with

```sh
gst-inspect-1.0 pipewiresrc
/usr/bin/python3 tools/linux-capture/probe.py portal
```

Only run the second command when ready to share one monitor. Choose a safe
monitor in the portal picker or cancel. The probe requests no persistent
permission. A backend may apply existing permissions. It prints one JSON
record and closes the session without saving pixels. A dedicated Gamescope
session may lack this backend. If the picker is unavailable, test from a
Wayland desktop with a working portal. There is no direct Gamescope,
X11 or privileged capture fallback.

The checksum covers active R,G,B,A bytes in row order, excluding leading
offset and row padding. Stride and offset describe the converted buffer in
bytes. PTS is GStreamer buffer presentation time in nanoseconds, unrelated
to wall time or measured latency. Missing PTS, short frames, unsupported
layouts and unmappable buffers fail. Only CPU-readable packed RGBA output
is supported. This probe does no interpolation, presentation, HDR handling,
GPU import or performance measurement. Live capture needs device validation.
