# Original connected client lineage — diagnostic/HOLD only

The existing inactive `LaunchOwner` retains the exact accepted direct child
birth `(PID, start_ticks)`, the original registration peer PID, and the stat
observations (device/inode) of its retained child and registration peer pidfds.
They are cleared with the ordinary owner lease. Nothing in that registration
or this additional diagnostic admits a title, an X11 client, a window, or a
capture source.

`original_client_lineage.corroborate(owner, candidate, original_socket)` is
a read-only **trusted same-account, same-process, exact original owner-thread**
control seam. It is not invoked by the application, the Xserver patch, an
installer or Steam. The only caller-supplied transport is an already connected
borrowed AF_UNIX stream socket in that trusted context. A future real owner
would first have to establish that it is the exact accepted client of the
independently verified private listener; this seam does not establish that
association. There is deliberately no arbitrary caller-provided peer PID or
independently opened peer pidfd path. The helper obtains a fresh kernel
`SO_PEERPIDFD` from the exact socket and checks original `SO_PEERCRED`, same
UID and live exact pidfd. The original owner registration socket/peer, birth,
retained child pidfd and candidate are independently checked. No borrowed
socket/descriptor is closed, modified or retained; no borrowed socket
payload is consumed by the helper, and no owner state is changed even when the existing lease is stale. Ordinary
owner code remains responsible for revocation/cleanup.

Starting from the original peer, the helper reads only its actual `/proc`
PPid edge and follows that chain (at most 16 edges). Every newly opened
ancestor pidfd is owned by this invocation and kept live through the final
check; the exact launch-root pidfd is borrowed, never reopened by numeric PID.
Each observed process is checked for live pidfd and exact PID, stat start
ticks/parent, all four UIDs equal to the normal calling user, and the same
PID and user namespace identities as the caller. Parent birth must not be
later than child birth. The original registration wrapper must remain live
and the exact launch root must still be its direct child. The complete chain,
root/wrapper, retained pidfd stat observations, candidate, registration transport,
original socket inode and connection-time credentials are rechecked before
returning. There is no `/proc` enumeration, command-line/executable/env read,
cgroup modification, process signal or game launch. The helper uses fixed
metadata read bounds, a depth bound, and a checked monotonic 250ms budget;
the latter is a fail-closed check, not a hard bound on a kernel syscall.
Unknown, changed, stale, invisible, namespace/UID-mismatched, excessive depth
or outside/reparented lineage returns `hold` with a fixed reason.

A live path that reaches the exact retained launch root returns only
`corroborated_live_parent_chain`, original-peer-only, depth and all source,
current-holder and exclusive-title authority flags false. This is a pair of
bounded stable userspace observations, not an atomic kernel ancestry snapshot,
not an authentication boundary against hostile same-UID code, and not proof
of original process creation ancestry. Reparenting outside the launch is
refused; a pre-existing reparenting **within** an apparently valid path cannot
be distinguished by PPid snapshots. Even a live correct original peer does
not prove which process currently holds the connected endpoint: inherited or
transferred FDs can be used by another process. A dead original peer is
refused even if a different process keeps the socket live. Device/inode observations are not proof of pidfs or unique FD/open-file-
description identity. Older anon_inode kernels can report one shared identity
for distinct tasks: an observed dev/ino alias between any two simultaneously
held distinct live PIDs is explicitly refused, while same-task aliases are
allowed. Trusted owners must never substitute descriptors or call reentrantly;
same-UID hostile FD-table or proc races are outside this source seam. Delegated cgroup membership is not
verified, and would not by itself prove actual client or exclusive title.

No result can set `launch_ownership_verified`, mint a source lease, admit an
X client, finish Xserver readiness, start frame generation or give authority
to the presentation scheduler. Integrating a real trusted cross-process
owner, establishing actual private endpoint/accepted-listener provenance,
proving the current title transport and exact selected compositor source,
and physical device acceptance remain separate HOLD gates. An inactive
[AXO1 receiver diagnostic](ACCEPTED-OBSERVATION.md) can temporarily borrow
one actual received stream descriptor from an explicitly trusted sender and
invoke this seam; it provides no authority and is not connected to Xserver.

The normal-user Linux tests create actual neutral subprocesses, original
socketpairs inside the direct child and grandchild, and transfer only the
other endpoint to the test owner with kernel SCM_RIGHTS. They cover unrelated
peers, wrong owner, stale launch/birth/retained task identity, namespace swap,
changed revalidation, mocked stat alias between distinct live task PIDs,
bounded walk, a real reparented grandchild outside the
live launch root, and a dead original peer with another live inherited
holder. Only the test controls its own subreaper state to reap all neutral
children. The fixture checks FD counts and unchanged owner state; actual
pending stream data is not consumed by the helper. No title or Xserver runs.

```sh
python3 -B -m unittest discover -s tools/steam-launch-owner -p test_original_client_lineage.py -v
```
