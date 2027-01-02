# Explicit private post-stock-auth diagnostic startup — HOLD

This adds a separate source preparation path for the earlier local metadata
mailbox, **not** the always-refuse AXO1 provider and not a production server.
Only a fresh exact official Xwayland 26.1.0 source tree is accepted; the
preparation checks nine stock preimages and existing helper hashes, applies
`xserver-post-auth-observation.patch` then `xserver-post-auth-startup.patch`,
and requires six macro-off C/header leaves byte-identical to stock. The
separate Meson option `-Dally_post_auth_observation=true` is default OFF and
sets the C macro globally for consistent `OsCommRec` layout. No workflow or
normal Xserver build enables this here.

## Explicit private startup only

The fixed raw argument list is checked before `ProcessCommandLine`, parsed
roles before `CreateWellKnownSockets`; only `-version` is allowed as a
separate ordinary early exit. A real diagnostic invocation must use:

```
:42 -listenfd 201 -displayfd 204 -auth /proc/self/fd/203 -nolisten tcp -noreset -shm -geometry 640x480 -ally-post-auth-observation-only
```

A future trusted parent must pass only the explicit role subset 200 metadata,
201 private listener, 202 control sender, 203 synthetic sealed read-only
auth, 204 readiness writer, after independently verifying the child process,
private runtime/Wayland and auth. No DISPLAY, WM/initfd, global listener,
reset or alternative argv is enabled. `ListenOnOpenFD` uses the proven short
Xtrans fallback with DISPLAY absent, the exact one listener and `noxauth`
false. After actual Xtrans reopen and before normal `SetNotifyFd`, bootstrap
requires the distinct sealed 64-byte **AXB2** version 2 (same field layout
as AXB1, bytes 0..7 `AXB2`, LE version2/reserved0; prior AXB1 refused).
It checks exact listener/control stamps, non-elevated creator UID/GID, direct
parent PID, kernel control socket creator credentials, actual retained
socket-specific creator pidfd and seals/FD flags. Only child-local CLOEXEC
flags restored. The local mailbox owner is initialized after successful
reopen. Stock client authentication and Setup results remain untouched;
bootstrap failure stops only the explicitly requested diagnostic startup.

## Metadata-only AXP1 event, after the request handler

There is no send in `ClientAuthorized`, `SendConnSetup`, or the post-auth
observation call. The actual `Dispatch` calls the bounded drain only after
`requestVector` returns and `currentClient=NULL`. If the one-record local
mailbox is empty, the drain does no channel or listener syscall. Pending
metadata is consumed once and `send(MSG_DONTWAIT|MSG_NOSIGNAL)` sends one
atomic 88-byte AF_UNIX SOCK_SEQPACKET; never `sendmsg`, no ancillary FD or
explicit credentials, never retry, sleep, poll or alter the stock dispatch
result. A stale creator, failed/partial send, full queue, exhausted sequence
or failed exact snapshot terminalizes the observation endpoint and clears
further local observations; it never changes client auth or closes the
client/listener. Only a temporary accepted-peer pidfd sample from the local
mailbox and the bootstrap's own creator pidfd exist. The accepted client's
socket is neither donated nor duplicated, and no bytes are consumed.

AXP1 fixed little-endian wire (all offsets in bytes):

| Offset | Value |
|---|---|
| 0..3 / 4..5 / 6..7 | ASCII AXP1 / u16 version1 / u16 reserved0 |
| 8..15 | nonzero monotonic u64 observation sequence |
| 16..23 / 24..31 | listener epoch / accept serial |
| 32..39 / 40..47 | accepted socket device / inode |
| 48..55 / 56..63 | original peer task pidfs device / inode |
| 64..67 / 68..71 | server client index / resource ID base |
| 72..75 / 76..79 / 80..83 | original peer PID / UID / GID |
| 84..87 | reserved zero |

A future receiver must pre-enable SO_PASSCRED, refuse PASSPIDFD, verify
its independently retained exact sender PID/birth and per-message kernel
credentials, fixed sequence and fields, reject/close any accidental FD
ancillary, and keep the result observation-only. No receiver, title grant,
actual current FD holder, source authority or production activation is added
here. The record is historic local metadata, not proof the client retained
its source or received Setup. The existing NOXAUTH/InvalidHost paths are
unmodified stock behavior and excluded only by the earlier observation gate.

## Source and neutral fixture

```sh
python3 -B tools/steam-launch-owner/xserver-private/prepare_post_auth_source.py --source /trusted/fresh-xwayland-26.1.0
XWAYLAND_ARCHIVE=/trusted/xwayland-26.1.0.tar.xz python3 -B -m unittest discover \
  -s tools/steam-launch-owner/xserver-private -p test_post_auth_startup.py -v
```

The fixture checks exact source/guard order, macro-off equality, default-OFF
Meson, strict C11 bootstrap TU and actual kernel socketpair fixed AXP1
wire, credentials-only/zero-rights, two ordered events, genuine full send
queue/terminal drop and wrong AXB1 rejection. Its mailbox records are
explicit synthetic test values; not actual Xserver auth. An actual pathname
neutral direct-child AXB2 bootstrap test is mandatory on unrestricted hosts
(`ALLYFG_REQUIRE_PATHNAME_TESTS=1`); restricted cloud may report explicit
skip. Full actual Xwayland profile compilation and a separate trusted parent
runtime/receiver fixture remain HOLD. No real server, game, physical NPU or
presentation is launched by these source tests.
