# AF02 window receiver

From tools/linux-present, with the dependencies in README.md, build and
test against a private socket pair. No desktop is needed for these tests.

```bash
make -f receiver.mk receiver-test
```

For a device smoke test in a Wayland desktop, explicitly open a tiny
synthetic window with two real records and one synthetic midpoint.

```bash
set -o pipefail
python3 -B -c 'import sys,test_receive as t; sys.stdout.buffer.write(b"".join(t.record(i, 320) for i in range(3)))' | .build/receive --window 2
```

For an actual run, pipe a trusted local controller's AF02 stdout into
`.build/receive --window N`, where N counts real records (1–120). Check
the entire pipeline status. A failed producer or receiver invalidates the
run even if earlier frames were visible. Only pipe input is accepted.
Metadata goes to stderr. The receiver performs no capture or inference,
cannot verify NPU provenance and saves no images. Keep the receiver on a
separate uncaptured output or exclude its surface through authorized
source selection. Capturing its own window recursively feeds rendered
pixels back into the pipeline. If isolation is unavailable, use fixtures.

The first header fixes the window dimensions up to 1920×1080. Restart on
geometry changes. Packed RGBA becomes opaque native XRGB8888, ignoring
alpha. Two shared buffers are gated by compositor release. Generated
records wait for the following real header to verify IDs and floor midpoint.
Real IDs start at one and advance by one within each generation.

The first frame anchors relative PTS to CLOCK_MONOTONIC. Intermediate
frames over 100 ms late are skipped. The last real frame is retained.
A 15-second process alarm includes input, connection, pacing and feedback
waits (exit 124). Blocking reads and sleeps can delay dispatch and close
handling. This diagnostic uses ordinary XDG windows with frame callbacks
and optional presentation feedback. A discard fails the run. Simulated
feedback cannot establish physical display timing, VRR or Gamescope support.
