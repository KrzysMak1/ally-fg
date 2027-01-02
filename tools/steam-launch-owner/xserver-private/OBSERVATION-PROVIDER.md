# Explicit AXO1 provider for the refusal hook — source-only HOLD

`observation_provider.{h,c}` supplies the existing two callback symbols for
`ALLY_XSERVER_PRIVATE_ACCEPT_INSPECTION_ONLY` as a separately compiled,
optional provider. **No Xserver binary/build script/launcher links or
initializes it.** The pinned `xserver-private-accept.patch` is unchanged:
its actual accepted transport is still refused and closed through Xtrans,
including after an observed packet. This is diagnostic plumbing, not usable
Xwayland, authorization, a title lease, current socket-holder proof, frame
generation or a production activation switch.

## Explicit owner lifecycle

The trusted launcher/control owner would need to create the private unnamed
AF_UNIX SOCK_SEQPACKET pair, enable PASSCRED/disable PASSPIDFD on its
receiver endpoint **before** any send, and independently retain the child
sender pidfd/birth for the existing Python receiver. Neither this provider
nor the AXO1 sender discovers a descriptor from environment, arbitrary
command-line FD, PID, display or client claim. No endpoint is opened here.

An independently trusted child entry point must explicitly supply the
`ally_observation_config` value: its exact sender PID, separately retained
private listener socket FD/dev/ino/nonzero epoch, injected control socket
FD/dev/ino, and expected original socketpair creator credentials from the
actual trusted parent. The config must originate in the caller's validated
handoff, not be reconstructed from unknown inherited descriptors. Listener
and channel are distinct, caller-owned, CLOEXEC and nonblocking. The
provider checks exact listener identity, AF_UNIX SOCK_STREAM listening
shape and a bounded absolute pathname, plus unchanged descriptor/status
flags; the accepted hook checks matching local accepted pathname. It does
not reopen/authorize the pathname or prove underlying socket-node ownership.
The existing `axo_init` independently checks the exact control endpoint
identity, unnamed connected AF_UNIX SOCK_SEQPACKET and flags. The normal
same-account original creator `SO_PEERCRED` must match the independent
config. The provider obtains and retains the **socket-specific kernel
SO_PEERPIDFD** for that original creator, requiring actual pidfs identity,
CLOEXEC and liveness; no `pidfd_open` numeric fallback. This proves neither
the current receiver holder nor actual authenticated game/source ownership.
The complementary receiver must validate actual per-message credentials
and its independently retained sender pidfd/birth.

There is one initialization attempt per process (success or failure).
The active state is thread-local and tied to the original process PID;
foreign/replacement threads or fork-inherited state cannot send, revoke, or
claim a new provider, and cannot close the original owner's descriptors.
The original owner must explicitly revoke before leaving its thread; no
abandoned-thread recovery or reinitialization. The serialized provider checks
normal sender UID/GID, current listener, control and original live creator
around every observation. An invalid/stale identity or send failure stops
observations. It closes only its retained owned creator pidfd if that exact
pidfs task inode still matches, without restoring flags or retrying close.
Unexpected flags report uncertain cleanup even if the exact FD was closed;
a changed inode is not closed. Caller must quarantine/retire the process on
uncertain cleanup. Listener and control FDs remain caller-owned throughout.
Task/socket inode identity is not unique FD/open-file-description identity;
trusted caller must not substitute or mutate borrowed resources, nor run
reentrant or hostile same-process code. No assertion against credential
forgery by privileged code is made.

## Actual refusal-hook observation

The existing hook's snapshot callback returns only the independently
retained listener stamp. For the `ally_peer_candidate` from the exact
synchronous hook it rechecks the stamp, accepted/peer identities, connected
path and same-account original client credentials. It invokes only the
existing `axo_offer` with the exact accepted socket inode, allocating one
short-lived checked CLOEXEC duplicate for the bounded AXO1 SCM_RIGHTS send.
No borrowed descriptor is kept, closed or changed, and no client/cookie
payload is read/written. No listener or peer pidfd is duplicated. This
explicit narrow duplicate allowance is the only extension of the trusted
observer callback contract. The provider returns true solely for a queued
observation, which the existing hook classifies `ALLY_OBSERVED_REFUSE` if
its remaining checks pass. Even that result closes/refuses the original
Xtrans transport. Sequence, kernel-delivered sender credentials and duplicate
ownership are handled by AXO1 and the receiver; no ACK or permission is sent.
If a send queues a packet and a later check fails, the provider stops and
cannot retract that packet; the receiver can only produce bounded diagnostic
metadata, never positive authorization. Caller owns control-channel retirement.

## Exact remaining activation HOLD

The pinned Xwayland 26.1.0 `hw/xwayland/xwayland.c` `listen_on_fds()` calls
`ListenOnOpenFD(listen_fds[i], FALSE)`, and `os/connection.c`
`ListenOnOpenFD()` uses `_XSERVTransReopenCOTSServer`, stores the listener FD
and registers `EstablishNewConnections` via `SetNotifyFd`. The inspection
provider would need a separate reviewed private child startup and configure
**before** that registration can dispatch, while proving the exact inherited
listener remains the same after Xtrans reopen and restoring only child-owned
CLOEXEC as appropriate. The existing wlroots private plan/neutral spawn
fixture does not transfer a trusted AXO1 config or provide that executable
entry point. A concrete future route is a dedicated child-only explicit FD
allowlist plus separately validated/sealed bootstrap config from the parent,
with exact receiver identity/creator and listener stamp and an independently
pinned child executable; never ambient environment or numeric FD discovery.
That bootstrap, child supervisor, actual listener mapping/retirement and
full normal-owner runtime have **not** been implemented. Also `-wm` uses
`AddClientOnOpenFD()` and `-initfd` has its own path; `TRANS_NOXAUTH`,
`InvalidHost`/authorization/reset, exclusive title/current FD holder and
actual compositor source remain separate HOLD gates. The inspection macro
only intercepts ordinary accepts, not every existing Xserver client path.
Do not launch a server with this provider or turn on authorization/FG.

## Source tests

Use the exact upstream Xwayland 26.1.0 release source and hashes described in
[README](README.md), from this directory:

```sh
XWAYLAND_SOURCE_DIR=/path/to/pristine-xwayland-26.1.0 \
  python3 -B -m unittest -v test_observation_provider test_accept
```

The fixture checks the four exact upstream file hashes, applies the
unchanged accept patch, verifies disabled byte equality and extracts the
actual refusal hook. It separately compiles the complete provider source
with strict C11 and tests the source hook linked to the provider. A trusted
neutral parent creates control socketpair with PASSCRED and captures
independent expected stamps before fork; the child binds its PID and invokes
the provider. The receiver obtains real AXO1 sequence/SCM_RIGHTS/credentials,
then exercises only a neutral byte to prove the temporary received duplicate
survived the original Xtrans close. The provider never consumes that byte.
Tests cover one-shot rejection, bad listener/control/creator/sender identity,
foreign thread and fork-inherited state, explicit revoke, terminal send
failure followed by another refusal, changed listener flags without repair,
creator pidfd identity/flag damage and exact owned-descriptor cleanup. No
Xserver process runs. In restricted environments only the local listener
pathname/accept shape is simulated on actual kernel socketpairs; the
original peer pidfd, creator pidfd, AXO1 wire, receiving descriptors,
credentials and ownership/refusal code are real. Strict mode uses actual
pathname listener/accept; set `ALLYFG_REQUIRE_PATHNAME_TESTS=1` to forbid
skips. No build script or CI is changed here; actual unrestricted pathname
and full runtime remain unqualified by the development cloud.
