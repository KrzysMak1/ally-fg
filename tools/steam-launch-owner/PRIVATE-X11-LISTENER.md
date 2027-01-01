# Private pathname listener lease (inactive Xwayland prerequisite)

The pinned source audit in [XWAYLAND-PRIVATE-INGRESS-HOLD.md](XWAYLAND-PRIVATE-INGRESS-HOLD.md)
shows why stock global pathname/abstract listeners plus an auth option cannot
establish per-title isolation. This standalone Linux helper is one narrower
prerequisite, not a wlroots patch or a working Xwayland backend. Nothing imports
it from the existing launcher, planner, Steam or Gamescope.

`PrivateListener.open(directory)` requires an **already-created**, canonical
absolute, exact 0700 directory owned by the non-elevated caller. The only name
is `title-x11.sock`; a pre-existing file, symlink or socket is refused, never
removed. The public canonical path and private anchored path both fit
Linux's 107-byte pathname limit. A no-follow open and fstat pin the directory,
then verify its current canonical pathname and the actual procfd anchor.
The kernel's exclusive pathname bind is through that exact held directory FD;
there is no abstract socket, global `/tmp/.X11-unix`, stale lock cleanup,
environment mutation or fallback. A separate O_PATH descriptor pins the
actual filesystem socket inode (not the listening socket's kernel FD inode).
The owner sets mode 0600 through the matching procfd inode before listen;
the original private directory already excludes other UIDs during creation.
Both held and named inode/mode/UID are checked before listen and each borrow.
The listening FD is nonblocking, close-on-exec, SOCK_STREAM with backlog 8,
and its actual bound pathname, SO_ACCEPTCONN and kernel-FD identity are checked.

The lease is serialized on the sole owner thread and process. Exact PID,
Python thread object, Python ident, native TID and a retained thread-local
token are required for borrow/accept/close; recycled numeric thread IDs or
fork-inherited Python objects cannot use the API. This is not a sandbox
against a child deliberately using an inherited raw FD before close-on-exec.
Keep the lease in a try/finally and call terminal `close()`. `borrow_fd()` is a diagnostic borrowed integer
only: do not close, alter, duplicate, make inheritable, spawn with or transfer
it. A future explicit owner-controlled child handoff will need a separate
FD duplication and lifetime contract. A detected directory, path, mode or
FD mismatch permanently revokes the existing lease; restoring metadata does
not resurrect it. Cleanup unlinks only a still-identical pinned owned socket
node relative to the held directory. A missing/replaced/uncertain node is
preserved, and close returns false; there is no stale-file deletion retry.
A reused borrowed FD is detached without closing the unrelated replacement.
There is no atomic inode-conditioned unlink syscall: a trusted exclusive
same-UID owner and trusted directory ancestors are **required** throughout.
The point checks do not protect against a hostile same-UID process racing
filesystem changes, passing descriptors or holding existing connections.

`accept_same_uid()` is for the neutral fixture only: one nonblocking accept,
actual Linux SO_PEERCRED, positive PID and caller effective UID, followed by
another lease check. The returned connected FD belongs to the caller, which
must close it. No arbitrary connection is authorized by this UID check,
which is not a live process/launch/title proof. Closing/revoking the listener
does not revoke already-accepted independent FDs or inherited copies. A future
Xserver inherited FD route must separately own all accepted connection,
actual exec/restart/teardown and authorization lifetimes.

## Still HOLD for X11

Xlib's ordinary local DISPLAY transport uses canonical display-number socket
addresses, not this arbitrary pathname. The actual nested server and each
title client need an explicitly isolated compatible local transport/namespace
and a private per-display authorization contract. The previous pinned audit
also identified actual target Xserver missing/malformed/expired/reloaded auth
and local-access fallback checks. No global or abstract alias may be created
as a workaround. Do not copy host authority data or mutate global environment.
This helper creates, reads and logs no Xauthority secrets, launches no
Xserver, Steam/game or compositor, and mints no source-selection, NPU or
presentation authority. It is not a full X11 security boundary.

## Neutral tests

From repository root, run without any active Xserver, credential or game:

```sh
python3 -B -m unittest discover -s tools/steam-launch-owner -p test_private_x11_listener.py -v
```

In a normal unrestricted **non-root** neutral Linux CI runner, require the
real pathname tests, not skips:

```sh
ALLYFG_REQUIRE_PATHNAME_TESTS=1 python3 -B -m unittest discover -s tools/steam-launch-owner -p test_private_x11_listener.py -v
```

The optional skip applies only to actual permission refusal during fresh
AF_UNIX socket creation/bind, not chmod, identity or protocol failures.
The restricted development cloud denies fresh pathname AF_UNIX with EPERM;
no escalation or alternative hidden listener is attempted. Actual unnamed
socketpair FD-reuse cleanup, simulated recycled thread identity and inherited
PID refusals, and filesystem refusal tests run there, while
the five pathname behavior cases require the unrestricted runner. A skip
is not real pathname listener qualification.
