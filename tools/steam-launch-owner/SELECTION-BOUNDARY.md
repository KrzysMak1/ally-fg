# Locked dynamic selection boundary (inactive)

This owner-control prototype joins three existing pieces without turning
any of them into a source or hardware authority: the explicit launch
candidate held by `LaunchOwner`, the per-game preference snapshot locked
by `OwnerPreferenceReader`, and the separately verified current source
selection in `SteamGameCapturePolicy`. Nothing is wired into the stock
render thread, Steam launch configuration, Decky RPC, Stage10 or display.
No physical NPU, active AppID, captured source or production FG is claimed.

## Proposed owner integration

The owner constructs `SelectionBoundary(launcher, reader, port)` on one
exclusive control thread and drives the launch listener and actual source
observation events. The `port` is not a new inference/provider or a
Python authority. It is an independently trusted compositor control-owner
adapter with the following synchronous contract:

- `revoke(reason)` first invalidates the existing C++ source selection,
  cancels/invalidates old Stage8/9/10 pending work and guards against its
  later callback, returning exact `True` only after that logical invalidation
  is established. This may leave resources/process retirement pending, but
  must not permit replacement work until the external owner can safely do
  so. Unknown cancellation causes sticky HOLD, not retries or a new worker.
- `bind(launch_or_none)` sends exact launch tuple or clear to the actual
  C++ policy. The tuple comes only from a live registered direct child,
  not UI-selected AppID. It is not proof of game/surface ownership.
- `apply_preference(snapshot)` applies the locked exact preference for that
  launch using the same actual C++ monotonic event sequencer as source
  events, returning the applied event ID (not the disk revision number).
- `selection()` returns an immutable exact copy of `SteamSelectionStamp`
  as `SourceStamp`, or `None`. It may do this only after actual independent
  source validation: exact launch/source lease, focused/main stock window
  and commit AppIDs, live acquired single real base layer and raw SDR,
  exact window, surface, geometry and display epoch, no overlay/desktop/
  repeat/generated or ambiguous source. It must not mint `source_lease`
  or `launch_ownership_verified` from the socket, PID or AppID alone.

The adapter treats that C++ owner contract as an explicit dependency. No
production C++/Python FFI or source-ownership issuer is supplied here; the
only shared-library implementation is compiled in a temporary directory
by a test, with neutral synthetic source flags. A future implementation
must prove real Steam/Proton launch/source ownership, preference event
serialization, and Stage10 cancel/retirement before use. `active_appid`
remains null in the preferences backend.

## First-boundary invalidation

On every `snapshot()` or `use(stamp, action)`, the controller polls the
exact live launch and refuses use if the launch listener has an unresolved
pending registration (owner must dispatch it before continuing). A new
launch clears old preference/source and binds the reader only to the
current owner-issued session/epoch/AppID. Exit, peer loss or switch
revokes old authority at the first next boundary. No stale preference is
imported from a previous launch.

Inside the reader's **shared nonblocking settings lock**, the adapter
compares persistent revision and exact snapshot, revokes prior work before
applying any change, and refuses use on that same turn. This also handles
off→on between observations, even if the final preference fields match.
Unavailable, conflicted, malformed or rolled-back preferences revoke old
authority. Master/app disabled or unsupported model/profile cannot mint a
candidate. The preference event from C++ must strictly advance and is
kept distinct from the persistent revision. On a subsequent turn with
fresh independent source, it returns an immutable `BoundaryStamp` of the
exact live launcher candidate, disk revision and C++ source selection.
Source loss or replacement changes the exact token and revokes before
use. Only the exact object issued by this owner is accepted; stale or
copied stamp, reentry or other-thread calls cannot invoke the action.
The boundary accepts only the launcher's exact original owner lifetime
(PID, Python/native thread IDs, retained Thread object and private TLS token),
not a reused numeric identifier. It shares that exact guard with the
status publisher; foreign or inherited owners cannot read/use a stamp,
revoke/close the boundary or publish/invalidate another owner's report.
Wrong-owner refusal does not mutate the current legitimate owner's state
or unlink any file. Explicit retirement on the original thread is required;
no automatic ownership transfer or recovery of an abandoned owner.

`use` keeps the shared lock through the bounded synchronous callback and
post-check, so a cooperating writer cannot change prefs within that
boundary. It rechecks exact live launch, unresolved registration and
source immediately before/after use; failure or changed source revokes
before accepting its result. The callback may only perform local neutral
diagnostic work; it must not present, queue a real image, retain authority,
or call into the boundary recursively. Post-check cannot undo an action
already performed. The lock is not hard-real-time, and the render thread
must not execute this control path. An actual compositor integration must
serialize external source focus/epoch events and invalidate/cancel on
owner notifications; use the existing preference inotify watcher as a
wake hint, never a proof. It must recheck the complete boundary before
submit/result/presentation-related stages, not cache a snapshot as
permission. This does not claim instant cross-process cancellation or
physical presentation authority.

## Neutral verification

```sh
python3 -B -m unittest discover -s tools/steam-launch-owner -p test_selection_boundary.py -v
```

Tests use actual local child processes, peer and child pidfds, private
seqpacket socketpairs, actual filesystem reader/writer and nonblocking
flock. A temporary strict C++23 test DSO includes the exact existing
`steam_game_selection.hpp` and returns actual policy stamp fields; the
source ownership flags are synthetic and never production evidence.
The seven fixtures cover lock held during use, off→on revision change,
source spoof/overlay and replacement, exact switch, child exit during
callback, master off, lock conflict/forged stamp, failure poisoning,
reentry and pending control readiness. No real Steam/player/window or
model is accessed. The separate launch owner's actual pathname-socket
acceptance remains HOLD on the restricted cloud runner; socketpair tests
are not substitute evidence for it.


## Optional HOLD-only status publication

`OwnerDiagnosticPublisher` accepts only an exact issued `BoundaryStamp`
through `SelectionBoundary.use(stamp, action)`. Within the held lease it
checks exact launch/source, preference revision and directory, lock and
settings file identities; publishes a bounded versioned diagnostic with
boot/time and exact Linux time-namespace NSFS device/inode, immutable session/launch epoch/AppID and all activation,
physical NPU and generated-present flags false. The phase is a review
hint, not success. Diagnostic I/O failure does not poison the independent
owner boundary. A failed post-write current check invalidates the exact
own report. Explicit invalidation uses the existing lock exclusively and
nonblocking, compares the exact directory/lock/report identity and
does not remove another cooperative publication. It is not an atomic
guarantee against arbitrary same-UID code ignoring the lock. A busy
invalidation may be retried explicitly; expiry remains bounded.

No actual owner hook, daemon, Steam IPC or hardware path is connected.
Decky cannot independently verify the current launch epoch, so it displays
only a recent matching report, never current FG readiness. Tests extend
the neutral exact boundary fixture for publication, forged stamps,
same-AppID relaunch, lock identity/contention, I/O failure and post-write
revocation.

Diagnostic freshness requires the actual `/proc/self/ns/time` descriptor (`NS_GET_NSTYPE` must be `CLONE_NEWTIME`), sampled unchanged around `CLOCK_MONOTONIC`, plus exact monotonic seconds/nanoseconds offset to distinguish recycled namespace identities. Linux exposes the child namespace's offsets in `/proc/self/timens_offsets`; `/proc/self/ns/time_for_children` must match the current namespace before and after the offset read (see [upstream kernel implementation](https://kernel.googlesource.com/pub/scm/linux/kernel/git/liveupdate/linux/+/refs/heads/kexec-next/kernel/time/namespace.c)). Missing or changed namespace or legacy diagnostic schema v1 suppresses the diagnostic; no same-boot-only fallback. Namespace identity is never exposed in the RPC projection. This is a local clock-domain check, not source or hardware attestation.
