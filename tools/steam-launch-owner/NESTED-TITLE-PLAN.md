# Dedicated per-title nested Gamescope route (inert plan / HOLD)

A separate nested Gamescope instance per **explicitly selected** Steam
AppID is a promising topology for Proton/Xwayland. It means only that
launch's intentional display domain is the candidate, instead of guessing
which game in the global Gaming Mode server owns a shared Xwayland
surface from XRes PID or mutable `STEAM_GAME`. It is not, on its own,
authenticated title ownership, a complete Proton isolation mechanism, or
FG. This code never starts a process, creates a runtime directory/socket,
sets actual environment, modifies Steam options, installs software, or
admits capture. `launch_ready` and `capture_allowed` are always false.

## Exact pinned evidence and first blocker

Gamescope `7b1e43e0d713808195b561b1544a9c37ad6ad2a0` README explicitly
shows per-game Steam `%command%` wrapping on X11/Wayland desktops.
`src/main.cpp` supports `--backend wayland`, `--xwayland-count 1` and
separate nested/output dimensions. It creates its own Wayland display
(`wlserver.cpp:3025–3035`) and one Xwayland server per configured count
(`wlserver.cpp:2140–2155,3083–3104`); after backend initialization it
unsets parent `WAYLAND_DISPLAY`, supplies its own X11 `DISPLAY`, and only
exports native `WAYLAND_DISPLAY` with `--expose-wayland`. The nested
command runs through `gamescopereaper`, not as an untracked shell command;
`steamcompmgr.cpp:10601–10649` launches nonrespawning primary watchdog
and shuts down on primary exit by default. `--keep-alive` would defeat
that intended lifetime. Reaper subreaper/death-signal intent is not proof
that arbitrary Proton descendants cannot escape or that Steam's stop
button works with private IPC; actual owner still has to verify it.

**Outer Gaming Mode host blocker:** the inner Wayland backend's
`CWaylandBackend::Init` (`WaylandBackend.cpp:2057–2077`) requires actual
host compositor, subcompositor, XDG shell, linux-dmabuf, **wp_viewporter**,
presentation, relative pointer, pointer constraints and wl_shm globals.
Pinned outer `wlserver.cpp:2949–3020` creates several of these but does not
register `wlr_viewporter_create` or server `wp_viewporter`; source search
finds viewporter only in the client-side backend. This is a concrete
source indication the stock outer server cannot host this inner backend.
Actual outer registry/version/identity must be verified, not assumed.
Official wlroots [renderer docs](https://wlroots.pages.freedesktop.org/wlroots/wlr/render/wlr_renderer.h.html)
describe renderer display initialization as buffer-factory setup, whereas
[viewporter docs](https://wlroots.pages.freedesktop.org/wlroots/wlr/types/wlr_viewporter.h.html)
require matching surface size and source crop handling by the compositor.
Do not silently remove the inner mandatory check or advertise a server
viewporter global until actual outer surface semantics are implemented and
qualified. Do not silently fall back to SDL/X11 or global DRM. The
ordinary desktop route with a separately verified host remains plausible,
but no host runtime is qualified by this plan.

Other pinned caveats:
- `main.cpp:950–956` allows startup-script `cv_backend` to override even
  the explicit backend argv, so the actual selected backend must be
  verified. The inherited `WAYLAND_SOCKET` FD must not override an
  explicitly chosen outer host socket.
- `steamcompmgr.cpp:11020,11142–11146`: despite the `--ready-fd` name, the
  pinned implementation opens an arbitrary pathname for writing and
  emits two display names. That is not an owned FD/peer credential/ready
  proof, and a FIFO path may block. Do not use it as admission; future
  readiness needs a bounded authenticated owner channel.
- `steamcompmgr.cpp:6475–6491,6721–6737`: ordinary non-Steam nested mode
  uses the X11 window ID as appID; `--steam` changes focus/connector policy
  and relies on mutable app property/cgroup hints. Do not force `--steam`
  just to satisfy static `ALLYFG_RIFE_INPUT_APPID`. A new dedicated-scope
  source selector must use explicit launch tuple + genuine inner owner
  mapping without changing normal global capture or faking stock AppID.

## Inert plan

The proposed *future* per-title Steam launch wrapper takes an explicit
configured numeric AppID, exact trusted binary and game argv after `--`.
The planner emits data only; it is **not** a command to install/use now.
For example the argv shape for an eventual proven 1280×720 inner instance:

```text
/absolute/trusted/gamescope --backend wayland --xwayland-count 1 -w 1280 -h 720 -W 1280 -H 720 -- %command%
```

This is the inner command shape; the actual outer wrapper would bind
its independently verified AppID/launch epoch, private runtime and
owner channel before any execution. The planner preserves exact argv
(no shell, expansion or logging) and projects only environment key
names. It proposes absolute `WAYLAND_DISPLAY` for the *verified outer*
host socket, distinct private `XDG_RUNTIME_DIR` for the inner Wayland
socket, unsets inherited `WAYLAND_SOCKET`, outer `DISPLAY`/`XAUTHORITY`,
stale `STEAM_GAME_DISPLAY_*`, `GAMESCOPE_WAYLAND_DISPLAY` and old
`ALLYFG_*` diagnostic flags. No global process setting changes. Steam
AppID environment may be needed by the game but is never read for
admission. It deliberately omits `--steam`, `--expose-wayland`,
`--keep-alive`, `--mangoapp`, HDR and FG flags. It doesn't cap refresh
or assert VRR; actual pacing admission remains separate.

Absolute host socket is essential because a private runtime directory
would otherwise change name resolution. The owner must open/verify exact
outer kernel peer/namespace/connection identity, not merely trust a path
or inherited display variable. It must create a unique held account-owned
0700 runtime directory, verify actual inner Wayland path/socket and
retire exactly its own endpoint, no global IPC or stale path cleanup.
A separate runtime directory affects Steam IPC, PipeWire/audio, DBus,
Steam Input and controller integration and Proton pressure-vessel; an
explicit compatible per-title IPC allowlist/bridge is required and must be
measured/tested. Don't blindly forward all host sockets or inherited FDs.

## Xwayland ownership and source contract

The pinned Xwayland factory only sets ordinary wlroots options; it does
not show isolated X11 ingress or per-title authentication in Gamescope
source. The extracted pinned tree does not contain its wlroots submodule
implementation, so the actual listener/auth details are not qualified.
A unique display number is not isolation: X11 pathname and Linux abstract
sockets can be reachable by unrelated same-account clients. A private
Wayland runtime directory is not sufficient to make X11 listeners private.
Require either actual isolated listener scope (including abstract sockets)
or verified exclusive authentication/ingress and independently attributed
accepted client lifetimes tied to this exact title. Cookie-only claims or
matching UID/PID/XRes/cgroup text are insufficient. Namespace isolation
needs explicit network/Steam IPC compatibility, never indiscriminately
isolate network or enable a generic authentication bypass. Same-account
cooperation is not security against arbitrary software of that account.

`NestedScopeEvidence` is a typed **external owner** observation contract:
exact plan fingerprint + launch tuple, outer peer, proven mandatory host
protocols/actual backend, nested process and primary-group lifetime,
independently verified IPC compatibility, unique runtime/outer/inner/X11
socket identities, one actual Xwayland server index0 and lifetime epoch,
verified exclusive ingress and every accepted display client attributed
to the title. None of these are supplied by argv or inferred by the
planner. `InnerSource` is exact independently selected real main base
from that server, with owner revision, actual XID/window sequence,
resource/surface/geometry/display lifetime epochs, real commit and ready
time, raw SDR/acquire-release and focus restrictions. It must be linked
to the verified title owner lineage, not merely visible on the inner
server. Unknown/wrong/ambiguous ownership, extra client, overlay/desktop,
override/repeat/generated/screenshot or mismatched identity remain HOLD.
Before each correlation the contract reconstructs the exact bounded plan
from canonical argv, two environment settings and canonical unset set,
recomputing the fingerprint; replaced plan fields cannot reuse older digest.
The contract returns at most a pointer-free diagnostic `ScopeMatch`, with
`capture_allowed=false`; it has no source-lease issuer, no hardware or
presentation admission, and cannot activate any path.

A future actual nested compositor owner must own the verified ingress and
client lineage events, revoke on any launch/peer/primary/server/client/
window/surface/display/geometry/focus/commit or preference invalidation,
and preserve the exact selected raw source and GPU lifetime constraints
of the existing capture path. The QAM backend's independent AppID
preference snapshot and master revision must be locked to this current
launch at each admission/submit/result boundary; control notification
must cancel old Stage10 authority. The outer Gaming Mode server must
identify the nested output window through an actual trusted launch/peer
association, not the inner display number or overlay UI selection. The
inner should not install/own the outer QAM UI or use global desktop
capture; all other games remain untouched.

## Tradeoffs and next gates

Nesting adds another compositor/Vulkan/DMA-BUF import, GPU allocation
pressure, frame queue and presentation boundary. It can cost latency,
additional copies and scheduling jitter, even with zero-copy candidates;
actual GPU import/formatless support, input, audio, HUD/Steam overlay,
frame pacing and end-to-end NPU performance need physical testing. Outer
Steam QAM/overlay should remain above the nested title, not enter model
input. The inner title's game UI/HUD is part of its own frame; separate
Steam overlay handling and Steam Input focus must be tested. Stock
Gamescope removes/restores overlay preload in `LaunchNestedChildren`, so
neither a working overlay nor absence from capture is assumed.
Nested presentation feedback is not physical panel timing; no atomic
M-before-B scheduling or actual VRR guarantee derives from nesting.
The existing ordered-delivery/physical host and mandatory NPU-only gates
remain required. No CPU/GPU model fallback. If the title route is not
verified, leave FG off rather than capture the whole outer desktop.

## Verification

```sh
python3 -B -m unittest discover -s tools/steam-launch-owner -p test_nested_title_plan.py -v
GAMESCOPE_SOURCE_DIR=/path/to/unpatched-pinned-gamescope python3 -B tools/steam-launch-owner/verify_nested_title_source.py
```

Five neutral planner/contract tests verify exact inert options, bounded
arguments/path handling and environment name projection, absence of any
activation, plan replacement/fingerprint replay rejection, strict external evidence and exact stale-source rejection.
The source audit verifies hashes of seven pinned files and 25 exact
source associations/absences. This is not a game launch, actual nested
session, verified host registry, private Xwayland ingress, source
ownership, hardware, performance or renderer test.
