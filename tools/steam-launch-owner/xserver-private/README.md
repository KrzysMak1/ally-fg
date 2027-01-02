# Xwayland actual accepted-client boundary — inspection-only HOLD

The earlier public hosted Arch full-compile job
[164796198396](https://github.com/KrzysMak1/ally-fg/actions/runs/53216233121/job/164796198396)
installed xorg-xwayland **26.1.0-1**, as its package list records.
The upstream X.Org release corresponding to that version is
[xwayland-26.1.0.tar.xz](https://xorg.freedesktop.org/archive/individual/xserver/xwayland-26.1.0.tar.xz);
the public archive was obtained and SHA-256 verified as
`3ae08c201dd7fcdb6bb4f34a9dda502431b3b4159fa5f7ddc5dd78af43445850`.
This is an upstream release source audit, not a claim that downstream Arch
patches or an installed CachyOS executable are bit-identical. No installed
Xwayland or actual local pathname listener is available in this restricted
development environment.

## Exact source seam

In that release, `hw/xwayland/xwayland.c` xwl_add_listen_fd sets
NoListenAll, and listen_on_fds calls ListenOnOpenFD(fd,FALSE). In
`os/connection.c` the real EstablishNewConnections callback resolves
the listened Xtrans object, calls _XSERVTransAccept and obtains the
newly allocated transport FD through _XSERVTransGetConnectionNumber.
Only then does stock set nonblocking, propagate TRANS_NOXAUTH (where
applicable), and call AllocNewConnection (register client/FD in ospoll).
Stock ErrorConnMax/ConnMaxNotify already use _XSERVTransClose on that
accepted transport. This is the ownership boundary, not a numeric FD
discovered from an unrelated process or a client connection after allocation.

The separate `-wm` path uses AddClientOnOpenFD, which explicitly marks
TRANS_NOXAUTH and allocates its existing connected Xtrans transport.
`-initfd` is another listener path. Xwayland also calls
LocalAccessScopeUser(); ClientAuthorized has InvalidHost fallback after
CheckAuthorization rejects. These are explicit remaining private
auth/WM/reset/isolation blockers. Ordinary Xwayland connections cannot
be authorized for a title merely because a cookie or peer UID/PID matches.
Nothing in this overlay changes those other paths or claims they are safe
for private use.

The source-only patch, after exact release source check, inserts a
conditional branch at the actual accepted-client boundary just after
GetConnectionNumber and before nonblocking/TRANS_NOXAUTH/client allocation.
With macro **ALLY_XSERVER_PRIVATE_ACCEPT_INSPECTION_ONLY** it calls an
explicit trusted synchronous owner snapshot and peer observer interface.
There is deliberately **no provider installed or initialized in Xserver**.
A separate [optional source-only AXO1 provider](OBSERVATION-PROVIDER.md)
can supply these exact callback symbols only through explicit trusted setup.
The hook refuses every result, even a successful observation, with stock Xtrans transport close on the original owned
accepted transport. If a borrowed accepted FD's socket inode has unexpectedly changed, it
cannot safely close that numeric FD through Xtrans: retain
that one uncertain transport and stop invoking callbacks permanently in
this inspection process. Detected peer FD identity/flag damage similarly quarantines callbacks
while closing an otherwise still-matching accepted transport. Subsequent
newly owned accepts are refused. No successful client, no auth, no source
lease. The macro is intentionally not a usable server profile. The
default has neither include nor branch (the test verifies original source
byte equality after stripping guarded text). No build script applies it.

## Diagnostic identity contract

The owner must supply an independent exact listener stamp (FD, socket
inode/device, nonzero epoch) from its real private launch lease, not
reconstruct it from untrusted client or PID claims. Only an AF_UNIX stream
listener with a non-abstract pathname and accepted endpoint reporting the
same local pathname is considered; original listener and accepted inode
must be distinct. The observer sees the exact borrowed original accepted
socket, trusted listener stamp, kernel SO_PEERCRED and **socket-specific
SO_PEERPIDFD**. Require actual Linux pidfs 64-bit identity, CLOEXEC and
zero-time liveness before/after; never use pidfd_open of a reusable numeric
PID as fallback. The inspection helper itself performs no client socket
payload reads/waits, flags changes, descriptor transfers, permission changes
or authentication. The returned pidfd is owned by the inspection helper and is closed only
if its pidfs task inode still matches the held one. That inode is not an
open-file-description identity: independently opened pidfds for the same
task can have the same dev+ino, even with different OFD status flags. Borrowed FD identity/epoch checks are
repeated after the synchronous callback; any loss is refusal/quarantine.
The callback must be trusted, bounded, nonreentrant and never close,
modify or retain borrowed descriptors. Only the explicit optional AXO1
provider may create one checked owned accepted-stream duplicate for its
bounded diagnostic send, immediately closing it locally; no listener or
peer pidfd duplication and no actual authorization or provider startup.

[Linux unix(7)](https://man7.org/linux/man-pages/man7/unix.7.html) and the
[pinned native peer audit](../../gamescope-integration/NATIVE-LAUNCH-PEER.md)
explain why connection-time SO_PEERCRED and socket peer pidfd cannot prove
who holds/transmits over an inherited FD. The real neutral socketpair
test deliberately observes identical original peer identity even after a
forked holder sends data. It grants no title authority. No defense against hostile same-process callbacks or same-inode FD
replacement is claimed, including independently opened same-task pidfds
or aliased socket OFDs. The neutral fixture deliberately replaces the
peer descriptor with a separately opened pidfd for the
same task with a different nonblocking status flag, observes the matching pidfs inode and closes that fixture-
owned replacement; this demonstrates the limitation, not safe arbitrary
replacement handling. Trusted callbacks must never make this substitution.
Privileged credential substitution is also outside this diagnostic scope. The actual future owner must prove
exclusive inherited transport ownership and live title mapping separately;
there is no positive admission or source authority in this implementation.

## Verify exact source and fixture

Obtain the official release archive separately, verify its SHA-256 above,
and extract to an isolated local directory. From this fixture directory:

```sh
XWAYLAND_SOURCE_DIR=/path/to/pristine-xwayland-26.1.0 \
  python3 -B -m unittest -v test_accept
```

The test hashes the four reviewed upstream files, patches a temporary copy,
checks exact disabled equivalence and actual insertion order, and compiles
the exact guarded hook plus header with strict C11 and a neutral Xtrans
close stand-in. Actual Linux socketpair peer pidfd identity, inherited
holder, unavailable option refusal, same-task independent pidfd identity
limitation, original accepted-only close and uncertain listener alias
retention are tested without any actual server/client
launch. Three real pathname listener/accepted transport cases (true
observation still refuses, accepted-FD replacement and peer-FD replacement
quarantine) require an unrestricted non-root runner; set
ALLYFG_REQUIRE_PATHNAME_TESTS=1 to reject skips. The cloud denies fresh
pathname AF_UNIX creation with EPERM. A neutral socketpair test or source
patch application does not qualify actual Xtrans/full server build, real
accepted transport, authorization or title isolation. No user DISPLAY,
credentials, Steam, real Xserver launch, NPU or hardware access.

Actual hosted Linux `steam-qam` at ally-fg
`9aec9ccfcb03d0b2b6892f4868cfd22acc6e9455` passed **7/7** accepted-client
fixture tests with zero skips in [run 53224356226/job 164822282858](https://github.com/KrzysMak1/ally-fg/actions/runs/53224356226/job/164822282858).
The workflow verified the official Xwayland 26.1.0 release archive SHA-256
`3ae08c201dd7fcdb6bb4f34a9dda502431b3b4159fa5f7ddc5dd78af43445850`,
then ran the exact source/neutral Xtrans fixture, including actual pathname
accepted-transport refusal and accepted/peer FD replacement quarantine.
This preserves the trusted-callback limitation: matching inode is not
unique OFD identity, and no title admission, authorization, actual server
build/execution or source authority is established. Those remain HOLD.
