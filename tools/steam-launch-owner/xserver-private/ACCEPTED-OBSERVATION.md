# AXO1 neutral accepted-socket observation sender (inactive)

The prior pinned Xserver accepted-client inspection still refuses every
client, has no trusted owner callback provider, and is not modified here.
This standalone C helper is a prerequisite for a separately authorized,
trusted diagnostics receiver, **not** an Xserver/Steam launch, source
lease or positive admission hook. It does not open a socket, discover an
endpoint from environment, read a cookie, consume X11 bytes, or connect to
a real display.

An explicit trusted serialized normal-user owner supplies one already
connected **unnamed** AF_UNIX SOCK_SEQPACKET endpoint and its independently
held expected socket inode/device. Endpoint must already be nonblocking
and close-on-exec. Init requires exact identity/type/connected endpoints
and records the current process PID and descriptor flags. Caller owns
the control endpoint throughout. A fork-inherited sender state cannot
offer; an actual future child launch must establish its own explicitly
authorized control endpoint and independently verified process ownership.
This helper neither authenticates the socketpair's holder nor claims
protection against hostile same-process code, descriptor transfers,
same-inode replacement or concurrent use. The single trusted owner must
not close/replace/alter the borrowed FD between checks.

For one attempted observation, the owner supplies the exact accepted
stream socket FD plus expected device/inode from the original owned
transport. Only a distinct connected AF_UNIX SOCK_STREAM nonlistener is
considered. No source pixels, protocol data, auth strings, peer PID,
cookie or pathname are read into the message. The helper allocates one
fresh local CLOEXEC duplicate, verifies its exact socket inode/flags and
rechecks the original/endpoint. It sends exactly one atomic sequence-
packet with one explicit SCM_RIGHTS ancillary integer via
sendmsg(MSG_DONTWAIT|MSG_NOSIGNAL), never waits, polls, reads, retries or
writes to the accepted socket. Then it closes only its own duplicate;
the original accepted socket and control FD remain caller-owned. A
trusted receiver that accepts the message owns its independent FD and
must close it. The receiver must not inspect actual X11 payload or
credentials from the donated connection, retain or transfer it beyond
the explicitly bounded observation, or infer title membership merely
because it received a socket.

## Exact wire

16 bytes, explicitly little-endian (not a packed native C struct):

| Offset | Size | Value |
|---|---:|---|
| 0 | 4 | ASCII AXO1 |
| 4 | 2 | version 1 |
| 6 | 2 | reserved 0 |
| 8 | 8 | nonzero monotonic sequence, starting 1 |

Exactly one SCM_RIGHTS accepted stream FD. No manually constructed
SCM_CREDENTIALS. A separately implemented receiver can pre-enable
SO_PASSCRED and strictly verify the actual kernel sender credentials
against its independently retained trusted process before any receive.
No other ancillary or wire payload is sent. No ACK, admission result,
remote response, or transfer of listener ownership.

An attempt consumes its sequence before validation/transmission. Invalid
identity, failed duplicate/close, partial/unexpected send, disconnect,
would-block or exhausted sequence is sticky terminal HOLD; **no retries
or fallback**. If the kernel accepted the packet but a subsequent check
failed, sender reports HOLD without pretending the previously queued
packet was revoked. SENT means only the kernel queued this observation;
not proof of receipt, peer title identity, callback authority or any
right to display generated frames. The original Xtrans owner must
continue its independent always-refuse policy; this helper does not
install its callback or change its cleanup.

## Neutral verification

From this fixture directory:

```sh
work=$(mktemp -d)
cc -std=c11 -Wall -Wextra -Werror -pedantic test_accepted_observation.c -o "$work/axo-sender"
timeout 5 "$work/axo-sender"
```

Actual Linux private socketpairs: exact 16-byte/one-right wire and kernel
credential ancillary with receiver SO_PASSCRED, descriptor lifetime after
closing original, unchanged flags, wrong identity/type/flags, endpoint
replacement, genuinely full send queue/no retry, disconnected peer/no
SIGPIPE, fork-inherited state rejection and final u64 sequence boundary
(artificially seeded in test only). Every isolated case checks open FD
count before/after. The one synthetic byte transfer after original FD
closure is performed by the **test peer** solely to prove the received
duplicate's lifetime; the sender itself never consumes or writes any X11
payload. No real Xserver launch, display, game, NPU, presentation or
production authority is tested. No build or CI integration is added here.
