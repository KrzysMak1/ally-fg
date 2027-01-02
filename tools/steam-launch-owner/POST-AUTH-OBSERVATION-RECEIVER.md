# Private AXP1 retained-origin receiver — observation only

The separate hosted [post-auth runtime fixture](xserver-private/POST-AUTH-RUNTIME.md)
qualifies the fixed AXP1 metadata packet after ordinary stock Setup.
`PostAuthReceiver` reuses that exact packet decoder and the existing
`ObservationReceiver`'s independently retained sender/channel and
`LaunchOwner` checks; it does not invoke its AXO1 receive path, run an
Xserver, or create a new worker or endpoint. No production caller is added.

The caller must supply the original exact current `LaunchOwner` candidate,
its private caller-owned observation channel, independently retained
trusted sender pidfd/birth, and independently selected positive listener
epoch. The existing owner provides the held launch-root and registration-
wrapper pidfds/identities and original root birth. Both root and wrapper
are additionally snapshotted for live PID/UID/GID, birth, parent relation
and namespace, and their exact retained descriptor identities are checked
again before/after each packet. The sender is independent, as are the three
retained task identities. There is no `pidfd_open` or `/proc` access based
on the supplied original peer PID, no process discovery or chain walk.

Only exact 88-byte AXP1, kernel sender credentials and zero received FDs
are accepted. The common decoder closes any unexpected delivered rights
before later checks can fail. The receiver requires exact contiguous
observation sequence from 1, exact listener epoch, strictly increasing
accept serial (gaps are permitted because stock rejected auth produces no
observation) and expected UID/GID. A record's original peer PID and pidfs
device/inode must both match either the independently retained launch root
or registration wrapper. A partial match is sticky terminal HOLD. A valid
record from another origin is HOLD but spends its sequence/serial: it does
not inspect that PID or infer a descendant or title. A sender/origin alias
is refused. Missing packets do not advance sequence. Wrong-thread calls
never read the socket or mutate receiver state.

The returned metadata is deliberately narrow: historical observation
status, sequence/accept serial and retained role (root/wrapper) only. No
packet fields, resource IDs, accepted socket FD or process identifiers are
exposed to a renderer, and all source/current-holder/exclusive-title flags
remain false. Matching original-peer identity is not proof of the current
socket holder, current X11 window/resource, Wayland surface, exclusive game
identity or display authority. The caller retains its channel/pidfd
ownership and must close the channel on terminal HOLD to retire unread
queued ancillary rights. No handle or ownership is transferred here.

```sh
python3 -B -m unittest discover -s tools/steam-launch-owner \
  -p test_post_auth_observation.py -v
```

Neutral tests use actual owned child processes, actual independently
retained root/wrapper pidfds and kernel credential packets over socketpairs.
They exercise valid root/wrapper, unretained-origin sequence consumption,
wrong known pidfs identity, sequence/epoch/serial mismatch, actual unwanted
SCM_RIGHTS cleanup and stale candidate refusal. No real Xserver/title or
physical NPU is run. Integration of a future independent real window/surface
owner and title/current-holder proof remains HOLD.
