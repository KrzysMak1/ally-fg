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

## Bounded frame stream

Run these commands in `tools/linux-capture/`. The fixture moves an 8×8 square
across a 64×36 background at synthetic 60 Hz. The validator prints width,
height, PTS and payload length. Neither command requires desktop access.

```bash
set -o pipefail
python3 frame_stream.py fixture --count 3 | python3 frame_stream.py check --count 3
```

On a device with the dependencies above, the following command requests
one monitor and sends **raw screen pixels** through a local pipe to the
validator. Use a trusted receiver and only share a safe monitor. No files
are created by the stream. Live streaming still needs hardware validation.

```bash
set -o pipefail
/usr/bin/python3 frame_stream.py portal --count 3 --seconds 10 | python3 frame_stream.py check --count 3
```

The portal producer uses one session, a one-sample dropping appsink and
nonblocking pipe writes. The shared 1–30 second deadline covers sample
waits and writes after authorization. Portal requests have separate 90 s
response timers. Pipeline state changes and cleanup may take additional
time. On timeout or error, discard any partial record and check both exit
statuses. The validator waits for EOF, so close the producer after the run.

### AF01 wire format

Agree on 1–120 records out of band with `--count`. Each starts with a
32-byte little-endian header (`<4s4sIIIIQ`). Read fields individually in
Rust using `from_le_bytes`. Validate all fields before allocating.

| Byte | Type | Value |
|---|---|---|
| 0 | 4 bytes | ASCII AF01 |
| 4 | 4 bytes | ASCII RGBA |
| 8 | u32 | width in pixels, 1–4096 |
| 12 | u32 | height in pixels, 1–4096 |
| 16 | u32 | stride in bytes, exactly width × 4 |
| 20 | u32 | payload bytes, exactly stride × height, at most 32 MiB |
| 24 | u64 | strictly increasing PTS in ns, excluding UINT64_MAX |

Read exactly the declared payload immediately after the header. Pixels
are unsigned 8-bit RGBA in top-to-bottom row order without padding. PTS
uses the source timeline and may start at zero. The fixture uses
`floor(index × 1,000,000,000 / 60)`. Check each record independently for
geometry changes. Require EOF after the last record. Reject truncated,
extra or malformed input. Process incrementally to keep memory bounded.
