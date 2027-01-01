# Local Wayland peer process namespace snapshot (not compositor attestation)

The [v4 feedback collector](DMABUF-FEEDBACK-V4.md) can resolve a DRM
node in the diagnostic process's local sysfs, but an inherited connected
Unix socket may have been forwarded. Local device numbering alone does
not establish which namespace the actual compositor uses.

This standalone read-only diagnostic observes additional **local process
identity and namespace preconditions** for exactly one explicitly provided,
connected AF_UNIX stream FD. It does not discover a desktop/socket,
enumerate processes, inspect arbitrary PIDs, send/read Wayland messages,
open DRM devices, or mutate the caller's socket. The caller must supply
the expected process PID, effective UID/GID and trusted executable path
from an independently controlled process owner/launch arrangement. Merely
guessing a compositor from a process name or socket path is not a trusted
expectation.

## Why SO_PEERPIDFD matters

Linux [unix(7)](https://www.man7.org/linux/man-pages/man7/unix.7.html)
describes SO_PEERCRED credentials associated with the connection/socketpair,
not proof of the current endpoint holder. The socket-specific
SO_PEERPIDFD UAPI is present in the official
[Linux v6.5 asm-generic/socket.h](https://github.com/torvalds/linux/blob/v6.5/include/uapi/asm-generic/socket.h)
(Git blob `8ce8a39a1e5f0094146a48779a4580ade7d647df`:
SO_PEERPIDFD=77, SO_DOMAIN=39). It returns a pidfd for the kernel-recorded
peer rather than resolving a potentially reused numeric PID. The probe
requires it; no fallback to pidfd_open on a numeric SO_PEERCRED PID.
A reaped peer may leave a stale pidfd on newer kernels, so a returned FD
alone is insufficient.

The reviewed program is Linux x86-64 only. It also checks actual namespace
FD types with NS_GET_NSTYPE (official
[Linux v6.5 nsfs.h](https://github.com/torvalds/linux/blob/v6.5/include/uapi/linux/nsfs.h),
Git blob `a0c8552b64ee04375cf9409b3a48f1b5230bc11e`:
`_IO(0xb7,0x3)`, value 0xb703 on this architecture; namespace types
from [sched.h](https://github.com/torvalds/linux/blob/v6.5/include/uapi/linux/sched.h)).
The runtime must have its genuine trusted local procfs available.

## Explicit invocation

A controller holding an already connected trusted local socket may invoke
the diagnostic with externally supplied expectations:

```sh
python3 -B tools/gamescope-integration/wayland_peer_namespace.py \
    --probe-trusted-local-peer-fd "$CONNECTED_FD" \
    --expected-pid "$EXPECTED_PID" --expected-uid "$EXPECTED_EUID" \
    --expected-gid "$EXPECTED_EGID" --expected-exe /trusted/absolute/compositor
```

The supplied FD remains caller-owned; the tool duplicates it for read-only
socket option queries and checks that it is connected AF_UNIX SOCK_STREAM
and not a standard-stream alias. It never uses WAYLAND_DISPLAY,
WAYLAND_SOCKET or a filesystem socket path. It reads no socket data.

The probe compares exact SO_PEERCRED expectations, obtains SO_PEERPIDFD
and checks its pollable liveness and the bounded fdinfo Pid value. It
requires the actual procfs self PID view to match getpid(), opens only
that exact peer proc directory and its own directory, and pins namespace
FDs. NS_GET_NSTYPE confirms genuine mount/user/PID namespace handles;
device/inode identity must match for each namespace. Root directory
identity must also match (chroot differences are not ignored).
It compares the peer's executable inode with the explicitly trusted
local expected file, and checks current effective UID/GID from bounded
status data, since connection credentials can predate an identity change.

It then observes the original socket pidfd is still live, rechecks
credentials and fdinfo PID, reopens the exact peer proc directory and
requires its inode to match, repeats current namespace/root/executable
and effective ID comparisons while the previous handles remain pinned,
and confirms the pidfd still refers to the same live peer. On any
unavailable interface, inaccessible proc data, mismatch, stale pidfd
or unknown environment, the result is HOLD.

This is a repeated observed snapshot, not an atomic guarantee against
changes between observations or afterwards. The procfs and expected
executable source must themselves be trusted. No namespace is entered
or modified.

## Limits: original peer identity is not compositor identity

Even complete success uses status `local_socket_peer_snapshot_only`.
It can show the **kernel-recorded original peer process** currently matches
the expected credentials/executable and has the same observed mount,
user, PID namespaces and root directory. It cannot prove:
- the recorded process is still the endpoint's only/current holder
  (inherited or passed sockets retain connection-time credentials);
- that it is not a proxy or forwarded connection, or that its executable
  actually serves the intended compositor role;
- that a compositor's actual DRM allocation/import path uses this local
  device namespace, or that namespaces and process state will remain
  unchanged when the compositor sends subsequent feedback.

It therefore always reports `direct_compositor_verified=false`,
`peer_namespace_equivalence_verified=false`,
`device_identity_verified=false` and `allocator_qualified=false`.
No collector flag is flipped and no allocation is enabled. A future
trusted process owner must independently establish direct connection and
peer role/namespace applicability and maintain the current evidence over
the feedback and allocation lifetimes. Exit 0 here is only success of
these limited snapshot checks; exit nonzero means even those prerequisites
were not established.

## Actual neutral tests

```sh
cd tools/gamescope-integration
python3 -B -m unittest -v test_wayland_peer_namespace
```

Actual tests use private socketpairs only, including a live local peer,
wrong externally expected IDs/executable, missing socket-specific pidfd
(no numeric fallback), neutral namespace mismatch, a reaped original
peer and an inherited endpoint held by another child process. The latter
demonstrates that the original creator's complete snapshot can still pass
while a different process holds the endpoint, so compositor identity
remains false. The borrowed original socket stays open, usable and
unchanged. No desktop, user socket, DRM node, real compositor or NPU
is contacted.
