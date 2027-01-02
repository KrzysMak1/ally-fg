# Local post-stock-auth observation source seam — HOLD

This standalone source overlay targets the **pristine** official Xwayland
26.1.0 source, not the existing always-refuse AXO1 profile. Its distinct
`ALLY_XSERVER_POST_AUTH_OBSERVATION_ONLY` macro is never enabled by this
repository's build or workflow. The two profiles must not be combined.
The macro-off source paths are independently byte-identical to stock after
removing the optional guards. There is no executable/startup provider or
integration with Steam, Gamescope, the NPU or frame generation.

## Exact stock boundary

Ordinary `_XSERVTransAccept` yields the accepted transport. The optional
OS-layer stamp captures the exact independently configured listener epoch,
listener and accepted socket device/inode, accepted FD identity, connection-
time peer credentials and monotonic process-lifetime accept serial. The
stamp belongs to the `OsCommRec` allocated by real `AllocNewConnection`,
not to a global numeric client slot; the alternate `AddClientOnOpenFD`
(e.g. WM/initfd flow) explicitly supplies no stamp. `CloseDownFileDescriptor`
clears it before stock teardown. No extra accepted-socket FD is opened,
retained, read, repaired, closed or transferred.

The existing stock `ProcEstablishConnection` and `ClientAuthorized` are
unchanged. The separate diagnostic call sits in the stock **success**
branch of `SendConnSetup`, after the stock Setup bytes have been queued and
`ClientStateRunning` is assigned, before `ClientStateCallback`. This is a
server-side success-path observation, not proof the client received the
bytes. It verifies the real current `ClientPtr` table identity, live state,
nonzero exact resource base/index, existing connection FD and a nonzero
normal authorization ID; `TRANS_NOXAUTH` and the stock `InvalidHost`/host
fallback (`auth_id=0`) are excluded only from observation. Those paths keep
exactly their ordinary stock results. Malformed or rejected Setup never
calls the observation hook. Nothing changes auth, response, resource
creation, client lifetime, stock callbacks or display behavior.

## Bounded local mailbox, no AXO1 socket donation

An explicit future trusted same-process owner could initialize the separate
local observer only with independently stamped exact nonblocking CLOEXEC
private pathname listener and epoch after reopen. Init is one-shot in the
process; use is bound to the exact original C thread/PID. No current source
or launch authority is minted. The ordinary accept stamp is consumed once,
then the hook checks exact listener, accepted socket and original peer,
obtains a fresh socket-specific original-peer pidfd and checks liveness and
pidfs identity. It closes the owned pidfd before copying the fixed metadata
record. No raw FD, ClientPtr, cookie, pathname or payload enters the record.
The record contains a serial, epoch, socket/task inode/device observations,
original peer credentials, client index and resource ID base. This does not
establish current socket holder, exclusive title ownership or an actual
current window/resource after the observation.

The one-record thread-local mailbox drops new observations while occupied;
there are no external callbacks, sends, waits, allocations or retained
socket duplicates. A matching stock close invalidates pending data before
transport destruction; observed listener mismatch or explicit revoke clears the
mailbox terminally (restoring flags cannot revive it). Read-only
`owner_take` returns only the historic fixed metadata record; it cannot
approve auth or carry a mutable ClientPtr. This avoids donating the FD of
an *admitted* client via SCM_RIGHTS: an unconsumed duplicate could otherwise
prolong connection lifetime or prevent normal EOF. The source seam leaves
all normal client behavior untouched even when diagnostic capture fails.
A future actual private-instance startup owner, normal auth and independent
real title/holder/source proof remain separate HOLD gates; no consumer or
profile activation is added here. Local nonblocking metadata syscalls are
not a real-time guarantee.

## Exact source and neutral fixture

Use the already verified official release archive:

```sh
XWAYLAND_ARCHIVE=/trusted/xwayland-26.1.0.tar.xz python3 -B -m unittest discover \
  -s tools/steam-launch-owner/xserver-private -p test_post_auth_source.py -v
```

The test extracts only four fixed source files, verifies their hashes,
applies the optional patch and copies the existing reviewed
`ally_private_accept.h` helper. It checks exact macro-off identity, unchanged
stock auth and actual hook order, builds a strict C11 metadata fixture, and
exercises original-peer pidfd lifetime with real neutral socketpairs. The
positive pathname fixture is required on an unrestricted host (set
`ALLYFG_REQUIRE_PATHNAME_TESTS=1`); it checks one-shot/drop/no-queue, exact
record, no client-byte consumption or FD leak, pending close invalidation,
reused FD refusal and revocation. Restricted cloud may explicitly skip that
one test; no actual pinned Xserver TU compilation, real Setup or game/source
runtime is claimed by these tests.
