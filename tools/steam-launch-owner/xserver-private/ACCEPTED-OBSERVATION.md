# AXO1 neutral accepted-socket observation sender (inactive)

The prior pinned Xserver accepted-client inspection still refuses every
client and is not modified here. The separate optional [source-only
provider](OBSERVATION-PROVIDER.md) has no real Xserver startup or link wiring.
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
production authority is tested. The sender-only fixture is now covered by the hosted step below.

## Actual cross-language neutral fixture

`test_accepted_observation_native.py` compiles the fixed neutral C child
`xserver-private/observation_integration.c` against this actual header with
strict C11 warnings. It supplies exactly the connected control and neutral
original peer's accepted-stream descriptors, retains the real child pidfd
and original launch owner, and checks the actual Python receiver twice
(seq1 and seq2). The receiver validates real kernel per-message credentials
and lineage depth zero, never source authority. Sender and receiver check
descriptor counts and original ownership; the original pending synthetic
byte is still available after both observations and the receiver sends no ACK.
A second session deliberately reinitializes the C sender (a prohibited
production transition used only for the test) and proves its actual replay
is rejected permanently, including a subsequently queued valid packet.
The owner closes its channel to retire the unreceived kernel rights.

The existing Steam-QAM CI separately requires the native C sender's eight
neutral cases and both cross-language tests with no skips. It does not
execute Xserver, a game, or hardware; no stock callback provider is added.

### Shortest next actual Xwayland runtime qualification (still HOLD)

The existing pinned Xwayland 26.1.0 source confirms
`xwl_add_listen_fd` sets `NoListenAll` and passes `FALSE` to
`ListenOnOpenFD` (not the no-auth option), and the rootful path does not
require the rootless WM integration. A separate disposable normal-user
runner with exact trusted installed Xwayland 26.1.0 and headless Weston
(or an explicitly verified equivalent compositor) could therefore first
qualify one private, owner-held pathname listener in a fresh 0700 runtime
directory and a rootful, software-only Xwayland started with exact
`-listenfd`, explicit `-auth` and a private readiness pipe. Use a unique
synthetic cookie only, never host DISPLAY, WAYLAND_DISPLAY or XAUTHORITY.
Retain direct child and compositor ownership/pidfds, assert bounded readiness,
explicit application-authenticated Setup success, wrong/missing-cookie
negative Setup responses, independently check no extra pathname/abstract/TCP
listeners, then terminate/reap both children and remove only owned artifacts.
Xserver's pinned `ClientAuthorized` still has an `InvalidHost` fallback,
so the negative tests must be observed (not assumed); accepting them is a
HOLD. An extra same-cookie same-account client is not excluded by cookie
authentication alone. This is a separate qualification of transport and
authentication, not a title-source grant or AXO1 callback integration.
The present cloud lacks Xwayland/Weston/Xvfb and denies pathname socket
bind; no actual display launch or runtime result exists here.
