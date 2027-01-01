# Native direct-launch connection correlation (inactive diagnostic)

There is no launch-to-actual-source proof in pinned Gamescope
`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`. The previously added per-game
launch owner and locked preference boundary still need an independent
compositor-authorized source. This diagnostic narrows one practical case:
a native XDG toplevel whose kernel-recorded connecting process is exactly
the registered, still-live **direct child**. It does NOT turn that
correlation into `launch_ownership_verified`, a `source_lease`, an active
AppID, capture, NPU inference, or presentation. No stock code is modified.

## Why ordinary stock metadata is insufficient

The exact unpatched pinned sources and test `verify_native_launch_peer.py`
show:

- `wlserver.cpp:2277–2310`, `waylandy_type_surface_new`: stock native app
  ID is inferred using numeric `wl_client_get_credentials` PID and
  `Process::GetAppIdFromPid`. `xdg_toplevel_new` (2379–2404) supplies the
  actual XDG client and surface, but no launch ownership token. Layer
  shell enters the common helper without a client at line 2407.
- `Utils/Process.cpp:782–803`: app ID is derived first from cgroup naming
  and then reaper/process-hierarchy heuristics. Neither proves title
  identity or exact client lifetime; don't reuse those as proof.
- `steamcompmgr.cpp:6637–6656`: XRes supplies a numeric X11 client PID.
  The Xwayland path in `wlserver.cpp:4465–4508` resolves main surfaces
  through the shared Xwayland server's Wayland client. The kernel peer
  for that transport is Xwayland, not an individual Proton game.
- `steamcompmgr.cpp:7913–7928`: `STEAM_GAME` property mutation changes the
  stock AppID; commit construction at 1857 copies it. Equality of stock
  app IDs, focus and UI preferences is necessary context, not authority.
- `wlserver.cpp:3025–3035` creates the shared pathname Wayland endpoint;
  it is not a dedicated, one-title authenticated connection.

## Implemented narrow proof input

`native_launch_peer.hpp` is a Linux 64-bit, inactive owner-side API. The
caller must borrow the **actual previously verified** launch child pidfd
from the explicit launch owner, not reopen a numeric PID or recreate an
AppID. It supplies the actual live, independently selected XDG toplevel
main surface's `wl_client*` and `wl_resource*` on the compositor owner
thread, with owner-issued nonreusable client/window/surface/geometry/
display epoch tokens. The role is an observed owner fact, not a string or
flag exported from a game. The API rejects any role other than native XDG
toplevel, non-game/Steam shell/unsupported geometry, resource not owned
by that client, or non-`wl_surface` resource.

It obtains the actual borrowed `wl_client_get_fd`, verifies an AF_UNIX
connected stream (not a listener), requires kernel `SO_PEERCRED` and
libwayland cached credentials to agree on PID/UID/GID, with the numeric
PID matching the explicit child and UID matching the same ordinary account. It then asks the kernel for the
**socket-specific SO_PEERPIDFD**, and checks both open/live descriptors
belong to pidfs and have the same nonzero inode identity (device+inode).
No `/proc` PID reopening, scan, signal, socket read, executable inspection,
network, or numeric-only fallback. Only its new peer pidfd is owned/closed;
borrowed socket and launch pidfd flags remain unchanged. The correlation
is refused on disconnect, peer/child exit, wrong object, absent UAPI,
old anonymous-inode pidfds or insufficient 64-bit inode representation.
The output is pointer-free, bound to actual owner epochs, the exact
resource ID and kernel process object. `current_native_launch_peer`
recomputes the proof against fresh owner observations; old tokens are not
valid after a launch/client/surface/domain change.

Kernel basis: upstream Linux [v6.12 fs/pidfs.c](https://github.com/torvalds/linux/blob/v6.12/fs/pidfs.c)
associates the pid object with the pidfs inode and reuses its stashed
path for pidfd creation; [current upstream fs/pidfs.c](https://github.com/torvalds/linux/blob/master/fs/pidfs.c)
explicitly describes 64-bit inode comparison for pidfds and generation
handling on 32-bit, which is deliberately not admitted here. The actual
kernel used in the neutral fixture supports PID_FS_MAGIC and SO_PEERPIDFD.
Do not substitute ordinary anon_inode inode equality.

## Remaining independent source owner gate

A successful correlation says which process originally connected the
native transport. It cannot say which process is writing requests now:
FDs can be inherited or passed while that connector stays alive. Nor can
it say an entitled process's particular surface represents the intended
Steam game; one client can own multiple surfaces. The actual neutral test
holds an extra copy of the peer endpoint and verifies correlation still
succeeds while the original child lives. After child exit it fails even
with that duplicate held. This is intentionally a negative proof of the
limitation, not an ownership bypass. Same-account trusted coordination is
not a security boundary against arbitrary same-account processes.

An implementable **future owner-side** native path must add a dedicated
launch transport and a trusted per-title source association, not reuse
stock shared-client hints. For a direct native title, the owner would
explicitly create a per-launch endpoint and admit only the known child
with its already retained kernel pidfd, then track the precise accepted
`wl_client` and actual main `xdg_toplevel`/`wlr_surface` resource and
lifetime under the wlserver owner. This additionally requires an explicit
cooperative no-handoff transport/producer contract, exact title mapping
and a unique selected main surface, and source ownership on every
capture/commit boundary. If the required transport/producer exclusivity
is not established, do not issue an ownership lease. A generic existing
shared Wayland socket or an inherited `WAYLAND_SOCKET` alone does not
establish exclusivity. The explicit launcher currently does not export a
trusted kernel-FD transfer to the compositor; that integration still needs
an owner-bound FD handoff and lifetime protocol, not a copied integer FD.

At actual pinned source insertion points, `xdg_toplevel_new` can register
on the wlserver owner thread; unmap, destroy, client destroy, replacement
and focus changes must synchronously revoke and invalidate the source
before any stale work crosses the control boundary. The compositor must
use exact selected main surface, live real commit and current stock and
commit AppID (plus all existing raw SDR/acquire/release and overlay gates).
Pass only immutable correlated lifetime stamps across threads, never
borrowed Wayland pointers. The source owner must independently establish
`launch_ownership_verified` and issue a source lease before
`SteamGameCapturePolicy` can admit; the current diagnostic deliberately
has no such issuer. `SelectionBoundary` must still hold the exact current
preference lock and cancel old Stage10 authority on any revocation.

The general Proton/Xwayland case remains HOLD. XRes numeric PID matching
and matching AppID/cgroup/UID cannot identify the original title's actual
Wayland transport. A separately proven title-owned Xwayland server and
verified per-X11-client process/connection lifetime (or an explicit trusted
renderer-side association from the title launch owner) would be required.
No process-tree or shared-display heuristic, desktop-wide capture or
fallback is acceptable. The current direct-child diagnostic is not that
implementation and cannot enable production FG for either path.

## Verification

```sh
# Actual private libwayland fixture, no real game or compositor session:
g++ -std=c++23 -Wall -Wextra -Werror -pedantic \
    tools/gamescope-integration/test_native_launch_peer.cpp \
    $(pkg-config --cflags --libs wayland-server) -o /tmp/native-launch-peer
/tmp/native-launch-peer
# Exact *unpatched* pinned Gamescope source tree:
GAMESCOPE_SOURCE_DIR=/path/to/gamescope-7b1e43e0d713808195b561b1544a9c37ad6ad2a0 \
    python3 -B tools/gamescope-integration/verify_native_launch_peer.py
```

The test uses actual private libwayland `wl_client` and `wl_resource`
objects and a disposable child-created stream socketpair transferred to
the test owner over a private bootstrap socket. It exercises exact two
live pidfs references, wrong/ordinary descriptor, wrong PID/AppID,
client/resource mismatch, layer/Xwayland rejection, old epoch and second
surface, borrowed descriptor preservation, extra endpoint holder and
child exit. No pathname socket acceptance, real game, wlroots surface
ownership, Steam integration or physical NPU is qualified by this fixture.
The separate source-check script validates SHA256 of three exact pinned
stock files and twelve source associations; it is source evidence only.
