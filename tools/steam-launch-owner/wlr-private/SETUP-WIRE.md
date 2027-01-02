# Synthetic X11 Connection Setup prerequisite — actual server HOLD

No Xwayland executable, Weston or Xvfb is available in the restricted
development cloud; fresh pathname AF_UNIX creation is also denied.
An exact installed Xwayland/headless Wayland server cannot be independently
qualified here. This inactive test-only prerequisite creates no server,
starts no Xwayland, and has no path-connect or DISPLAY/Xlib interface.
It complements [PRIVATE-X11-LISTENER.md](../PRIVATE-X11-LISTENER.md),
[private plan preparation](README.md) and [neutral child lifecycle](NEUTRAL-SPAWN.md).

The primary [X Window System Protocol, Connection Setup encoding, pp. 139–141](https://www.x.org/releases/current/doc/xproto/x11protocol.pdf#page=147)
specifies the initial byte order, version, authorization name/data lengths
and 4-byte alignment, explicit Failed/Success/Authenticate outcomes and
variable success payload. [X.Org communication guidance](https://www.x.org/guide/communication/)
describes randomly generated 128-bit MIT cookie authorization. This format
does not authenticate a title or process, and a server can ignore supplied
authorization information when another policy admits the connection.

A SyntheticChallenge creates a fresh random 16-byte **synthetic** value in
memory only, not from an existing Xauthority, DISPLAY or user record.
The same challenge can produce an exact FamilyLocal hostname/display
MIT-MAGIC-COOKIE-1 record in an anonymous memfd, seal writing/growth/
shrinking/further seal changes, reopen the exact inode read-only CLOEXEC,
verify ownership/mode/link count/size/flags/seals and close the original
writable FD. No file pathname or authority environment is created. The
test verifies actual kernel seals (even a reopened writable descriptor
cannot write or truncate) and exact framing against the already pinned C
plan parser's internal neutral formatter, including refusal of a different
display number. The public plan constructor still refuses its unnamed
listener; the framing check alone is not a real cookie authorization test.

The wire client accepts only already-connected **unnamed neutral AF_UNIX
socketpairs** whose creation-time SO_PEERCRED matches the non-elevated
fixture. That snapshot cannot prove who currently holds the peer FD.
For each reply chunk it temporarily enables SO_PASSCRED on the already
connected socket (no autobind), uses recvmsg with MSG_CMSG_CLOEXEC and
requires exactly one matching kernel SCM_CREDENTIALS. Mixed sender,
missing credentials, malformed/truncated ancillary data or any other
ancillary type is HOLD. Any delivered SCM_RIGHTS FDs are closed; Linux
closes excess descriptors on control-buffer truncation. Actual inherited
fork and parent-header/child-body regressions reject the child response;
one/right and control-truncating multiple-rights tests verify no FD leak.
See [Linux unix(7)](https://man7.org/linux/man-pages/man7/unix.7.html) and
[recvmsg(2)](https://man7.org/linux/man-pages/man2/recvmsg.2.html).
This is kernel-reported sender attribution for accepted bytes only, not
exclusive peer ownership, future holder proof or defense against privileged
credential substitution. Sole trusted fixture ownership is required; the
original SO_PASSCRED option is restored, and FD flags remain untouched.

It sends exactly one 11.0 Setup request, in either byte order, with the
synthetic value, a deterministically different value, or no authorization.
It never writes an X11 request after Setup and never logs cookie bytes,
server strings, reply payloads or personal data. This synthetic secret
exists in ordinary fixture memory, not a protected credential store;
no memory zeroization claim is made.

One monotonic absolute deadline covers send, header and body, with
nonblocking socket calls and bounded poll; response allocation cannot
exceed the protocol CARD16 length maximum (262140 bytes). SetupFailed
requires its complete reason framing, SetupSuccess requires complete
bounded fixed/variable vendor, formats, screens, depths and visuals
including each root visual and no unexplained body suffix. Other status,
version, incomplete/malformed response, transport EOF or timeout is HOLD,
never inferred denial. An unexpected Success when missing/wrong synthetic
credentials are sent stays Success, never rewritten as a desired result.
These are protocol outcomes, not authentication policy proof. The mock
peer is deliberately synthetic; its success/rejection does not establish
actual Xwayland or Xorg security semantics.

## Local verification

```sh
cd tools/steam-launch-owner/wlr-private
WLR_SOURCE_DIR=/path/to/pristine-pinned-wlroots \
  python3 -B -m unittest -v test_setup_wire
```

All socketpairs, bytes and seals are real neutral Linux operations; the
peer is a bounded test thread with synthetic replies. The exact C
framing cross-check requires the three already pinned wlroots source
blobs (existing test_plan builder); without that local source it
explicitly skips, not a pass. No CI changes are made here.

Actual hosted Linux `steam-qam` at ally-fg
`d370d3a19765d4c08fbd3f74327926834131d901` passed all **30/30** strict
fixtures (plan 11/11, neutral child 8/8, Setup wire 11/11, zero skips)
in [run 53222823619/job 164817338983](https://github.com/KrzysMak1/ally-fg/actions/runs/53222823619/job/164817338983).
The Setup suite exercised the real neutral socketpairs and pinned C
formatter, both byte orders and malformed outcomes, fork-inherited peer
and mixed parent-header/child-body credential refusal, unexpected/truncated
SCM_RIGHTS cleanup/refusal, timeout distinguished from denial, and
unexpected success not rewritten. This is neutral protocol evidence only;
no real Xserver, authorization policy, actual game/client connection or
title/source authority has been established.

## Remaining real hosted integration gate

A normal disposable non-root runner must first pin exact installed
Xwayland executable and dependency/runtime version and implement a
minimal headless Wayland server with the globals/events actually demanded
by that exact build. No ambient DISPLAY, XAUTHORITY or host credentials.
Use the private listener and exact one-FD plan in its own local/namespace
transport, explicit private Wayland/WM/notification channels, bounded
authenticated readiness, direct child/pidfd and complete descendant
retirement. The current neutral codec intentionally lacks a real path
connection interface; a future reviewed child/transport adapter must
supply an independently owner-verified private connected endpoint.

Actual listener inventory must correlate the live exact child and all
relevant descendants' socket FDs to that test namespace's Unix and
INET/INET6 listener tables. Require exactly the intended private socket;
reject every other pathname/abstract or TCP listener and global lock.
A one-time listing cannot rule out transient startup/reset listeners;
prevent global access with actual isolation and verify the exact build's
creation/restart behavior, not by probing unrelated host sockets. Keep
the fixture separate from real Steam and any user display.

Then challenge the genuine server with correct, missing and different
synthetic credentials across initial startup, malformed/missing authority
and reload/reset/restart, keeping policy verification separate from
transport failure. Require an authenticated control success plus
explicit protocol rejection of uncredentialed/incorrect clients; an
unavailable socket or timeout cannot prove cookie enforcement. MIT
authorization by itself does **not** prevent another client possessing
the same cookie from connecting, so same-cookie extra-client isolation
requires a separately implemented trusted transport/title ownership
policy, including the legitimate XWM control channel. Never claim
exclusive title membership from this wire exchange. Only after these
actual tests can a specific installed Xserver/auth/listener configuration
be qualified. This patch supplies no execution of that fixture, real title
ownership, source lease, NPU inference or presentation authority.
