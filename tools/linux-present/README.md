# Native Wayland presentation probe

Build from this directory on Linux with a C11 compiler, Make, pkg-config,
Wayland client development files, wayland-scanner and wayland-protocols.
Python 3 is only needed for tests.

```sh
make
make test
```

In a Wayland desktop session on the Ally, run the following as the normal
desktop user. Expect a brief 320×180 window with red, green and blue
shades. The compositor controls placement and may override the size.
The client never requests fullscreen, input, capture or DRM access.

```sh
./.build/present --window
```

Upstream [Gamescope option parsing](https://github.com/ValveSoftware/gamescope/blob/master/src/main.cpp)
documents `--expose-wayland` for XDG-shell clients. If your installed
Gamescope supports that option, an optional nested test from a desktop is

```sh
gamescope --expose-wayland -- ./.build/present --window
```

This is an ordinary Wayland window. It does not replace game frames, import
game buffers, implement overlays or demonstrate compatibility with an
existing dedicated Gamescope session. The five-second timeout applies
to the client process only.

## What the results mean

The client binds version 1 globals, performs the initial bufferless
[XDG-shell](https://wayland.app/protocols/xdg-shell) commit, acknowledges
configure and submits three immutable XRGB8888 shared-memory buffers.
Each wl_surface.frame callback permits another update. A callback alone
cannot establish that pixels appeared on a physical display.

When [presentation-time](https://wayland.app/protocols/presentation-time)
is available, each commit requests feedback. Output includes the
compositor clock ID, presentation seconds with nine fractional digits,
refresh interval in nanoseconds and raw flags, or a discard indication.
These timestamps do not measure end-to-end latency. Without feedback,
`callbacks=3 feedback=no presented=0 discarded=0` indicates pacing only.

Exit 0 means three callbacks and all requested feedback presented.
Exit 1 indicates failure, early close or discarded content, 2 indicates
incorrect invocation and 124 indicates timeout, including an obscured
window that stops receiving callbacks.

Tests launch the client with an inherited private socket pair and a
minimal Python Wayland peer. They inspect passed memory descriptors and
pixels, exercise configure/ack, optional feedback, discard and timeout.
The peer synthesizes events. These tests do not run a compositor or
validate physical presentation.
