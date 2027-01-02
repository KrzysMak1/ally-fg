# Explicit internal rootless WM wire prerequisite — HOLD

Pinned Xwayland 26.1.0 `hw/xwayland/xwayland.c` schedules `add_client_fd`
for the explicitly inherited `-wm` connection, which uses stock internal
`AddClientOnOpenFD` (stock sets TRANS_NOXAUTH for this role). With a WM
present, ordinary private `listen_on_fds()` is delayed until the stock
`wm_selection_callback` sees a `SelectionSetOwner` for `WM_S0`.
This does **not** make NOXAUTH appropriate for any ordinary client/listener.
There is no change to Xserver or to the working stock/diagnostic workflows.

This standalone Python helper borrows only a caller-created connected unnamed
AF_UNIX stream socketpair with PASSCRED enabled before server output,
nonblocking+CLOEXEC, and the independently retained actual direct child's
pidfd and birth. It does not discover DISPLAY, connect to a pathname, read a
cookie, create a compositor or infer any title. Every received chunk is
attributed to the expected kernel sender PID/UID/GID, using the existing
bounded credential-aware Setup codec; actual child PID/birth/liveness are
rechecked around reads/writes. The original socket's numeric FD/device/inode,
kernel domain/type/protocol, connected unnamed endpoints, nonblocking+CLOEXEC
and PASSCRED are rechecked before and after each bounded IO (including poll)
and before success. Additional credential/security/timestamp ancillary options
must be disabled; an observed discrepancy is terminal even if restored.
No repair or closing of foreign replacement occurs. Unexpected SCM_PIDFD
as well as SCM_RIGHTS are closed before rejection. These are point-in-time
checks under the trusted single-owner FD contract, not an atomic kernel lease
against concurrent malicious same-process replacement. The caller must independently verify this is
the actual private internal `-wm` role; the wire helper cannot establish
that from a socketpair alone. No external auth or source permission arises.

One fixed little-endian empty-auth Setup obtains exact root/resource base.
Within a single five-second bootstrap budget, QueryExtension Composite,
QueryVersion >=0.2 (major0), CompositeRedirectSubwindows Manual, root
SubstructureRedirect|SubstructureNotify, one own InputOnly selection window,
InternAtom WM_S0, then SetSelectionOwner and GetSelectionOwner verify exact
owner. The ordered InternAtom reply checks preceding no-reply requests did
not return errors before opening ordinary listeners. The actual stock
selection callback checks WM_S0 SetOwner, not the other WM prerequisites;
the latter are necessary separate WM behavior, not proof of actual listener
registration. Unknown events/errors/replies/credentials or timeouts fail
closed. At most64 requests and16 buffered recognized core events.

A separate one-shot two-second map test takes an independently selected
exact synthetic ordinary-client XID, requires a matching non-SendEvent
MapRequest from the exact root, issues MapWindow and verifies
GetWindowAttributes IsViewable. This is not a general window manager,
actual Wayland surface/presentation, rootless compositor, or game scheduler.
No arbitrary-client automatic map policy, title ownership or physical result.

```sh
python3 -B -m unittest discover -s tools/steam-launch-owner/xserver-private -p test_rootless_wm_wire.py -v
```

Six actual kernel socketpair/direct-child neutral peer tests verify exact
request bytes and credentialled replies, correct bootstrap/map, wrong
selection owner refusal, mismatched MapRequest refusal, terminal flag/FD
replacement detection after restoration (including kernel F_GETFL rather
than Python's cached blocking state), and disposal of a real unexpected
kernel-delivered pidfd. The peer is
synthetic, not Xwayland. Real rootless run requires a trusted private shell
compositor, exact inherited WM/Wayland/ordinary listener roles and real
stock auth/ordinary listener snapshots after bootstrap. All remain HOLD.
