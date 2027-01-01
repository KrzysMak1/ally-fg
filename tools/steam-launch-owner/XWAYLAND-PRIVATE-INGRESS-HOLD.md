# Per-title Xwayland private ingress prerequisite — HOLD

A unique nested Gamescope process, display number, `XDG_RUNTIME_DIR` or
XAUTHORITY filename does not establish exclusive title ingress. Do not
turn the inactive nested-title planner into an executable launch, and do
not add an auth-only flag that claims security without evidence. This
stage is a source audit and implementation contract only. No cookie,
credential file, X server, socket namespace, user game, install or
security setting was created, read or modified.

## Exact pinned implementation

Gamescope `7b1e43e0d713808195b561b1544a9c37ad6ad2a0` pins wlroots gitlink
`d783533489e1f75d6886c2ab5c5960090ef268f8` (see build-pinned-gamescope.sh).
The exact wlroots source was recovered from its archived upstream GitHub
mirror by that commit and independently checked against the Git blob IDs:

| Source | Git blob |
|---|---|
| [include/wlr/xwayland/server.h](https://github.com/swaywm/wlroots/blob/d783533489e1f75d6886c2ab5c5960090ef268f8/include/wlr/xwayland/server.h) | `b699b8f4fad4596ea61522c785a67430d136b9c1` |
| [xwayland/server.c](https://github.com/swaywm/wlroots/blob/d783533489e1f75d6886c2ab5c5960090ef268f8/xwayland/server.c) | `8401c9e6199bdda555c85241c73c8495dac8fd9d` |
| [xwayland/sockets.c](https://github.com/swaywm/wlroots/blob/d783533489e1f75d6886c2ab5c5960090ef268f8/xwayland/sockets.c) | `364fbc4773d482c85c69baa5eed45cca27b6d42e` |

- `wlr_xwayland_server_options` contains only lazy, WM, touch-pointer,
  XRandR and terminate-delay policy. No caller auth-file, private listener
  or explicit display FD option exists. `server_start_display` calls
  `open_display_sockets`, which chooses the first available global numeric
  slot 0–32 using `/tmp/.X%d-lock`. `open_sockets` uses both pathname
  `/tmp/.X11-unix/X%d` and on Linux the abstract form of that socket.
  This is independent of `XDG_RUNTIME_DIR`. It checks the global socket
  directory, probes stale lock PIDs and unlinks by display number. These
  are existing ordinary global-display semantics, not an owned isolated
  per-title listener allocation protocol.
- `exec_xwayland` clears CLOEXEC on both socket descriptors and the Wayland
  connection, passes both as `-listenfd` (or older `-listen`), plus the
  existing rootless/core/terminate/displayfd options. It passes no `-auth`
  argument and no explicit `-nolisten` in this code; that absence alone
  does **not** establish whether a target X server also opens TCP. The
  actual executable can be overridden with `WLR_XWAYLAND`, so a command
  vector from one source is not proof of the installed Xserver code.
- `server_start` creates the Wayland socketpair and actual `wl_client`
  in the compositor **before** forking. `server->pid` is the intermediate
  fork, which forks a grandchild that execs Xwayland; the ready handler
  waits/reaps the intermediary. Thus `server->pid` is not a lasting
  Xwayland process identity, and socketpair peer credentials reflect the
  original creator, not an inherited endpoint's current process. The
  process cleanup closes channels and assumes Xwayland exits on broken
  pipe; the client-destroy path may automatically restart the server.
  Neither readiness name nor old numeric PID proves retirement or a
  current title source owner.
- Pinned Gamescope `wlserver.cpp:2140–2155` supplies the ordinary options;
  at `on_xwayland_ready` (349–356) it calls process-global Xlib
  `XOpenDisplay(get_nested_display_name())`. It does not configure
  title-owned XAUTHORITY. `main.cpp:1075–1099` exports inner display
  environment only **after** wlserver init. A future wrapper cannot wait
  for the game command to set its authority file; the inner WM connection
  already needs correct credentials. `XAUTHORITY` is a client-side file
  selection, not an Xserver authorization policy by itself.

## Why adding `-auth` alone remains unsafe

Official X.Org [authentication guide](https://www.x.org/guide/communication/)
explains the server's `-auth` input and client-side Xauthority shared
secret. It is not proof of exclusive sockets or per-client lineage.
The target Xwayland executable/version/build is not pinned in this tree.
Current upstream Xserver [os/auth.c](https://github.com/mirror/xserver/blob/master/os/auth.c)
(blob `611e4efb1c761c6b58c5417a0a2c2be4214e852a`, reference only, **not**
target qualification) illustrates a critical fail-open risk: if no valid
file has initially loaded, or authorization load returns zero records,
it enables local access; a matching recognized authorization scheme is
loaded by protocol rather than trusting its display-name record as a
server-side isolation boundary. [os/connection.c](https://github.com/mirror/xserver/blob/master/os/connection.c)
(blob `a3c8f2a9987251edc14e99ec61e071c7b5ca607e`, reference only) can
accept a connection after authorization failure via host access checks.
Therefore missing, empty, changed, malformed or wrong-display auth input
must not be treated as a fail-closed server state. Do not relax Xserver
access checks, add `-ac`, call `xhost`, pass host credentials, or assume
an auth file mode alone denies an unrelated same-account client.

## Implementable future opt-in contract (not implemented)

1. **Allocate the private display transport before starting the server.**
   An independently trusted per-title owner creates a dedicated runtime
   and actual private X11 ingress with exact held listener identities;
   pathname *and abstract* listeners must be isolated or explicitly
   authenticated with real unauthorized-connection denial. The current
   wlroots implementation would need a separate opt-in allocation API
   rather than using its global `/tmp` paths and numeric stale-lock unlink.
   A private mount namespace alone cannot isolate Linux abstract UNIX
   sockets, and a private network namespace may break game networking/
   Steam IPC. Any chosen domain must preserve intended game network/audio/
   input/IPC and prevent wrong-display fallback; do not make those changes
   automatically. A path-only listener with globally colliding abstract
   display names is not usable proof. Keep all existing default paths and
   authorization behavior unchanged.
2. **Exact title-only authorization lifecycle.** A future trusted owner
   chooses/reserves the actual display before preparing the client record.
   It must supply a fresh dedicated non-host authority file (no cookie
   content in logs, args, diagnostics, hashes or status). Validate the
   exact owner-held 0700 parent and single-link regular 0600 file from one
   no-follow descriptor, bounded record structure, correct title display,
   family/address/protocol and nonempty valid per-title auth entry; no
   wildcard/multiple host records or arbitrary path. Keep file/descriptor
   immutable for the exact server lifetime/reload/reset. A later owner
   may create credentials only in an explicitly authorized real setup;
   this audit does not generate or read them. Auth failure/unsafe path is
   terminal HOLD before serving any title client.
3. **Server and client must use that exact file, not just environment.**
   A future opt-in wlroots API could pass an independently validated
   owner-held auth descriptor/path as actual Xserver `-auth` argument
   using only the explicitly scoped Xwayland child FD inheritance. It
   also needs exact private listener FD ownership and actual installed
   executable hash/version/options, not arbitrary ambient `WLR_XWAYLAND`.
   The inner Gamescope/XWM and primary title must receive that dedicated
   client authority path in their isolated per-title launch environment
   before XOpenDisplay. Do not globally overwrite the outer session's
   DISPLAY/XAUTHORITY or copy its file; the nested process must not open
   an unintended parent X11 connection. A procfd-based server path is
   only viable if the exact target can reopen it through reset/reload and
   lifetime inheritance is verified; do not guess. No implementation here
   edits Xserver auth behavior or disables its existing checks.
4. **Fail-closed proof independent of file presence.** Before allowing
   title/source authority, actual target Xserver semantics and a future
   isolated disposable neutral fixture must establish that an unauthenticated
   connection, malformed/wrong token, missing/empty/unloadable auth file,
   changed/reloaded/reset server and foreign client are denied, including
   local same-UID and both listener routes. No permissive fallback or
   host-based allowlist exception. A stock implementation that cannot
   guarantee this within the chosen transport scope remains HOLD, rather
   than quietly altering its security semantics. No such server connection
   was attempted here. Correct auth alone also cannot prove that every
   accepted client is part of this title; a cooperative same-account cookie
   is not a security boundary against arbitrary software of that account.
5. **Actual title and server lifetime.** Independently verified direct
   nested owner + primary watchdog/tree + exact Xwayland *grandchild*
   process/lifetime (not intermediary PID), listener IDs, accepted X11
   client ownership, selected main real surface/commit and all epoch/raw
   gates are required. On server restart/reset, client loss, auth change,
   unexpected client, launch/master/preference/focus or output revocation,
   immediately invalidate old source and pending Stage10 work before
   any next use. Retain uncertain socket/process/FB ownership until actual
   retirement; do not remove another display's path or re-use old auth.
   No shared global server, inferred active AppID, XRes/UID heuristic or
   desktop fallback. Existing ordered host and physical NPU-only gates
   remain independent.

The stock-source audit therefore does not propose a superficially working
`-auth` patch: it would leave global listeners, ambiguous display assignment,
unchecked reload/refusal and incorrect ownership unresolved. This is a
concrete next implementation boundary, not a feature claim.

## Source-only verifier

```sh
GAMESCOPE_SOURCE_DIR=/path/to/unpatched-pinned-gamescope \
WLR_SOURCE_DIR=/path/to/pinned-wlroots \
python3 -B tools/steam-launch-owner/verify_xwayland_isolation_source.py
```

Verifies the exact two Gamescope file SHA256s and three wlroots Git blob
IDs, then 27 source checks covering options, listeners, argv, process
lifetime, ordinary WM opening, environment and absence of auth arguments.
No external source execution, no real Xserver launch, no secret input,
no install. Upstream target Xserver behavior remains a separately required
actual pinned source/neutral admission test.
