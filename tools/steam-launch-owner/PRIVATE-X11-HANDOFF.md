# Private X11 listener descriptor staging (neutral prerequisite only)

Exact pinned wlroots gitlink d783533489e1f75d6886c2ab5c5960090ef268f8
(`include/wlr/xwayland/server.h` blob b699b8f4fad4596ea61522c785a67430d136b9c1,
`xwayland/server.c` blob 8401c9e6199bdda555c85241c73c8495dac8fd9d)
does **not** accept caller-supplied listener/authority options. Its
`server_start_display` allocates `open_display_sockets(server->x_fd)`,
`exec_xwayland` unsets CLOEXEC on both hardwired entries and passes two
`-listenfd` (or fallback `-listen`) arguments. It also passes compositor
Wayland/WM/display-notify FDs, takes an ambient WLR_XWAYLAND executable
override and execvp, and starts the actual process behind an intermediary
fork. The existing reaper/restart/display cleanup belongs to that stock
topology. Gamescope's existing XOpenDisplay and DISPLAY publication do not
provide a private per-display authorization or exclusive X11 transport.
See [XWAYLAND-PRIVATE-INGRESS-HOLD.md](XWAYLAND-PRIVATE-INGRESS-HOLD.md)
and the exact source verifier. A generic Popen wrapper cannot retrofit
this ownership safely. No modification of pinned stock behavior is made.

This follow-up to [PRIVATE-X11-LISTENER.md](PRIVATE-X11-LISTENER.md) adds only
`PrivateListener.prepare_neutral_handoff()`: one *staged* descriptor
duplicate from the exact current private listener, allocated atomically
with F_DUPFD_CLOEXEC, minimum FD 3. Parent and duplicate retain CLOEXEC and
the shared nonblocking OFD flags. The retained PID, thread identity,
thread-local token, current pathname/FD identity and duplicate socket
inode/flags must match before the single borrowed integer is exposed.
Staging is consumed even if allocation fails; no retry or replacement.
While staged, parent accept and parent close are refused. Wrong owner,
stale path or unexpected state cannot authorize a duplicate. The staged
borrow is one shot and no command, executable, environment or launch
method is provided.

The **neutral test only** borrows the staged descriptor and uses a fixed
trusted Python child with an explicit one-element pass_fds list and
close_fds=True. Child checks the actual FD's device/inode and socket type
(or SO_ACCEPTCONN for the pathname case); the original parent FD is not
inherited and parent remains CLOEXEC. The trusted neutral child creates
no descendants or descriptor transfers and is actually waited (bounded
subprocess timeout). Only after no transfer happened, or this sole known
neutral child exited without remaining holders, may the caller close
the staged grant; caller is responsible for that fact. This helper
**does not prove** a real child exited, detect inherited descendants,
or make a child-side authority grant. It is not a generic process launcher.
Do not connect it to Xwayland, Steam or any production process.

On retirement, only a still-identical duplicate is closed; a replaced
FD is not closed. Unexpected inheritable or blocking flag, missing/changed FD or
failed close quarantines the parent (no path cleanup, new grant or accept).
A stale path before borrow cannot revive; an unpassed duplicate can still
be safely closed. This requires the same trusted exclusive owner and
no concurrent FD manipulation as the listener itself. No atomic
close-by-inode protection exists, including reusing the same underlying
socket OFD; inspection is not protection against a hostile same-UID caller.
A real handoff must independently prove exact executable, fixed
one-listener argv with no global/abstract alternative, exact private
Wayland/WM/notify endpoints, authenticated child readiness, independent
actual child/group lifetime and all holders gone before pathname cleanup,
fail-closed no-cookie/malformed/missing/reload denial for exact target
Xserver build, private DISPLAY-compatible namespace, and no restart into
stock listeners. No credential file is read/created, no value logged, no
Xserver or user game launched, and no source, NPU or presentation authority
is minted. Actual Xwayland handoff remains HOLD.

## Tests

```sh
python3 -B -m unittest discover -s tools/steam-launch-owner -p 'test_private_x11_*.py' -v
```

Actual unnamed neutral socketpair descriptors test allocation/one-shot,
real child inheritance, wrong PID, stale ownership, allocation failure,
replaced FD and unexpected inheritable or blocking flag quarantine. The path admission
is explicitly replaced in these neutral socketpair cases; they do not
prove listener acceptance or path ownership. A separate actual pathname
listener/child inheritance fixture is required on a normal unrestricted
non-root runner; set ALLYFG_REQUIRE_PATHNAME_TESTS=1 to refuse skipping
that and the five existing pathname cases. Current restricted cloud
returns EPERM for fresh pathname socket creation/bind; no hidden alternate
transport or escalation is used to qualify it.
