# Private stock headless two-window XRes qualification — not title authority

The successful stock Xwayland 26.1.0 private listener/authentication fixture
is unchanged by default. A separate hosted step explicitly requests the
two-window extension after the ordinary strict stock qualification. It
creates another disposable private headless instance; it must again pass
correct-cookie SUCCESS and wrong/missing-cookie FAILED before the extension.

Two independently retained direct normal-user synthetic child processes
each open their own connection to the exact fresh 0700 runtime directory's
0600 listener, use the existing sealed/read-only synthetic auth credential,
and create one mapped InputOutput window on the root. The fixture is a
small bounded raw X11 wire client (no XCB/Xlib dependency or ambient DISPLAY);
the existing checked Setup parser and per-message kernel response
credentials are reused. It independently validates actual QueryTree and
GetWindowAttributes resource/root/viewability before XRes lookup, uses the
exact returned resource bases/masks and actual retained child PIDs, and
sets each window's writable `_NET_WM_PID` to the other synthetic process.
Both children then query actual XRes 1.2 QueryClientIds LOCAL_CLIENT_PID and
property on both windows, and require the former to remain the actual
connection-origin PID while the latter is swapped. No unrelated client
enumeration, credential or response payload logging. Final DestroyWindow
and a roundtrip, bounded private control pipes, direct-child/pidfd lifecycle
and process-group retirement; stock private listener inventory rechecked.

Source evidence from the exact pinned Xwayland 26.1.0 release:

- `Xext/xres.c` ConstructClientIds selects `CLIENT_ID(spec.client)` (not
  actual resource existence), and ConstructClientIdValue emits the
  resource base and cached `GetClientPid`, not a window property. The
  separate exact window checks are therefore essential.
- `os/client.c` DetermineClientPid uses GetLocalClientCreds when the
  client connects; the cached PID is not necessarily the current holder,
  sole owner, original process launch identifier or game title.
- `hw/xwayland/xwayland-window.c` rootful realization registers damage
  for the root only; rootless direct-child windows have separate treatment.
  The actual `xwl_window` stores its toplevel/surface, creates a Wayland
  surface and sends WL_SURFACE_SERIAL (or legacy WL_SURFACE_ID), with
  teardown breaking that association. This rootful fixture does not prove
  a separate Wayland surface for each X11 window. A future trusted
  rootless/compositor owner must correlate exact Xserver connection epoch,
  actual live window resource, actual server-provided surface serial and
  compositor `wl_client`/surface lifetime, with launch/holder authority
  separately verified. A property or a numeric PID/XID alone never grants
  title or capture authority.

Three local neutral parser/credential tests are strict hosted prerequisites.
Actual two-window runtime results remain pending until this new hosted step
runs. No user DISPLAY, Steam/game, real screen capture, NPU, model, or
presentation. No changes whatsoever to stock Xserver security or source.
