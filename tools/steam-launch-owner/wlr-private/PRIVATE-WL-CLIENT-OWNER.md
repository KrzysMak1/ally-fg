# Private wl_client direct-child identity owner — inactive prerequisite

Pinned wlroots d783533489e1f75d6886c2ab5c5960090ef268f8
`xwayland/server.c` Git blob 8401c9e6199bdda555c85241c73c8495dac8fd9d
creates an unnamed Wayland socketpair, calls wl_client_create **before
fork**, then forks an intermediary which forks the actual Xwayland
grandchild; readiness handler reaps the intermediary. On client destroy
the stock server may automatically restart. A stock wl_client pointer
and server->pid therefore cannot prove an independently retained direct
Xwayland process. Creation-time Wayland credentials name the original
socketpair creator (parent), not necessarily the actual later process
speaking through the socket. Do not infer the child from SO_PEERCRED,
SO_PEERPIDFD or stock wlroots ready/client state.

The existing separate wlroots private one-FD/WM/auth preparation profile
does not launch Xwayland or own its Wayland client. This new standalone
C owner supplies the missing narrow actual private Wayland connection
seam for a future direct private launcher; no stock wlroots source changes,
macro activation, global, legacy association, executable launch,
title lease or production use is provided.

A serialized trusted normal-user owner allocates a fresh zeroed state
that outlives its exact wl_client and display. private_wl_prepare creates
a private CLOEXEC socketpair and the actual wl_client from its server
end, retaining the exact original peer descriptor identity. Only the
explicit private child launcher may borrow that peer, as a specific
inherited FD role, with the exact existing independent executable,
listener/auth/WM/readiness constraints. The owner must start a direct
child and retain its exact PID, process start ticks and live actual pidfd.
private_wl_bind spends the input once, verifies direct-child ownership
with actual pidfd/WNOWAIT (never reaping or signaling it), exact pidfd
fdinfo PID, same-account UID/GID, direct PPid/start tick, and the exact
child's explicitly named FD role inode/dev matching the original peer
socket. Only the helper-owned pidfd duplicate is retained; the original
pidfd remains caller-owned and the helper closes its parent peer end.
The launcher must close all its own other peer aliases. No proc-wide
scan, arbitrary PID discovery, socket payload, user display or environment
lookup is used. PIDFS, pidfd and exact proc metadata unavailable => HOLD.

private_wl_current returns only this exact live privately created
wl_client for the explicit nonzero owner epoch, after rechecking the
retained direct child pidfd, process identity and same socket role.
The creation-time socket credentials are not used to infer child
identity. The owner is same PID, UID/GID and serialized Wayland owner
thread with a retained unique thread-local token; foreign calls fail
without changing state. wl_client destroy callback invalidates and
closes owned descriptors; wrong epoch, child exit, stale process/FD
or explicit owner revoke likewise permanently invalidates and destroys
only its exact private client, no restart. If the internally stored
libwayland server FD no longer has the original socket identity, calling
wl_client_destroy would close an unrelated reused numeric FD. The helper
permanently quarantines that client, retained state/listener and display
instead, closes only independently exact owned peer/pidfd, and reports
uncertain cleanup. It refuses to destroy even if the numeric slot later
looks restored. External owner must keep state/display alive and establish
safe teardown separately; do not destroy the whole display while the
wrong FD remains. No repair is attempted here. Trusted owner must prevent
concurrent external descriptor replacement or libwayland dispatch/teardown
during such uncertainty; this guard is not adversarial FD-table protection.
The external launcher remains
responsible for child/group shutdown/reap and all other FD roles. The
owner must call revoke before dropping the state or its display; callbacks
run on the same serialized owner thread. A replacement child needs a
new separately authorized state/epoch; no automatic recovery/fallback.

This is positive only as an exact **private object/retained direct-child
observation** under the trusted explicit launcher contract. Proc FD
identity is a point-in-time role observation, not proof of exclusive
holder or that every Wayland message was written by that child. Another
holder may inherit or receive a duplicate. The issuer deliberately
checks child liveness independent of socket EOF; no title/current game,
source, shell global, frame capture or presentation authority follows.
Same-account hostile descriptor substitution and concurrent owner
mutation are outside the contract. The future optional shell adapter
must independently bind/recheck this exact private client and epoch,
not advertise to stock wlroots clients, and separately verify live
X11/Wayland association and current intended title.

## Actual neutral self-exec fixture

```sh
bash tools/steam-launch-owner/wlr-private/test-private-wl-client-owner.sh
```

Eight actual strict C11/libwayland neutral direct-child cases: explicit
fixed peer role inherited across exec, real Wayland sync exchange,
creation-time parent PID remains different from actual child, foreign
thread nonmutation; wrong role, stale epoch, child exit despite deliberate
extra peer duplicate, wrong pidfd, wrong birth, real server FD reuse before bind and after current
binding. In the two reuse regressions independently retained original
socket alias permits explicit external test-only restore/retirement;
the helper preserves the unrelated real pipe and never silently drops
its callback/state or retries destroy. Actual wl_client
destroy callback and child-exit invalidation, no caller pidfd close.
No compositor globals, Xwayland binary, actual title, device, model or
user session. Local actual libwayland fixture passed; no actual stock
startup wiring. This is complementary to the earlier original-client
peer credential proof and neutral startup plan, not a substitute for
the future direct private Xwayland child launcher.
