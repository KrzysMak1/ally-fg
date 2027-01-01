# Outer-owned independent native and supervisor groups (neutral)

The actual blocker in the previous single-group owner is that pinned
`native_rife_stream.py::run` launches its vendor process with
`start_new_session=True` and owns its distinct PID/PGID internally.
Outer supervisor-group cancellation cannot safely reach that native group
if the intermediary exits unexpectedly.

A concrete non-injecting ownership topology is now executable in the
neutral `dual` module:

* The outer trusted owner creates four distinct anonymous CLOEXEC pipes.
  It launches the native subprocess **directly** as its own child/group,
  with only native control stdin/stdout and null stderr.
* It launches the separate supervisor directly as another owned group.
  The supervisor inherits only the native control pipe opposite endpoints
  and the result/receipt writer ends. Its standard streams are null.
* The outer owner drops all unused native/control/writer copies immediately;
  only the result and receipt read ends remain. The supervisor never
  gets reaping rights or native PID/PGID. The outer owner owns two distinct
  direct leader leases (unreaped until each group has been terminated).
* On cancellation or intermediary failure, signal both groups before
  waiting for either, with one shared bounded deadline. No numeric group
  ID comes from a worker. An unowned/reaped leader is never signalled;
  independent cleanup of the unaffected group continues. Partial launch
  failures retain the exact owned group for cleanup retry.
* This topology assumes the outer owner remains alive, exclusive reaping,
  and trusted native/supervisor descendants remain in their respective
  groups. It is not a sandbox and cannot clean processes that deliberately
  daemonize/change sessions. Real qualification must prove that behavior
  or use an independently established cgroup owner. No cgroup/device
  operations are attempted.

## Exact future Python seam

Pinned protocol `d464e51aff93ffd407aceeb8e489ab7c9c8ebb4b`
shows `rife_verified_stream.PrivateResultStream.open`,
`native_rife_stream.open_admitted`, and `run_pair_until` access only
`child.stdin` and `child.stdout`; they do not need a Popen object or
native PID. A small future Python IPC endpoint can wrap the two inherited
native pipes as binary file handles with these attributes, and transfer
result/receipt writers into the existing private factory. It must perform
the existing pre-mutation alias validation and noninheritability
transition, not invoke the current summary-only `run` (which spawns its
own native process), and not call terminate_owned_group on any inherited
native PID. The outer direct owner sends cancellation, receives explicit
admission/terminal status, keeps the exact current pair and report,
and separately observes both leader exits without reaping.

The missing external controller request/cancel/acknowledged DONE/EOF and
final report/profile revalidation protocol is not added here. The result
and receipt channels alone do not prove a clean session. A future endpoint
must own the private cache/report lifetime and explicitly communicate
admission/terminal status; do not activate the real model until those
gates and actual VitisAI hardware have been qualified. There is no
production launch API, vendor run or hardware claim in this neutral test.

## Verification

Run the existing crate test/build commands in README. In addition to
single-group fixtures, the real two-process Python fixtures prove:

* Native private control request/reply, explicit EOF/DONE and intermediary
  result/receipt, two successful independently owned group exits.
* Both leaders already exited (supervisor fails with exit 17), and each
  leaves a TERM-ignoring live descendant in a distinct group. Tests hold
  real pidfds for both descendants: both were live before cancellation and
  both report exit afterward. Both result/receipt observe actual EOF.
* Partial supervisor launch failure retires the already-launched native
  group; no fake receipt or fabricated exit status.
* Deliberate external reaping invariant violation refuses the lost group
  and still retires the independent native group.

Fixtures are synthetic byte transport, not production RS01/RA01 or model
inference. Linux pidfd_open is required by these tests, never used to
signal unrelated processes.

## Neutral integrated control launch

`spawn_neutral_control` additionally creates the three application control
pipes and invokes a controller factory on all five owned outer endpoints
with both borrowed native controls before any spawn. It launches the same
two direct owned groups; only the seven exact supervisor endpoints are
inherited. The separate `ally-rs01-controller::owned::OwnedNeutralSession`
exercises this with the actual Python control and Rust receiver, requires
both WNOWAIT exit zero and retire-before-reap after terminal transport,
and retires both on cancellation/failure. This is a neutral fixture API
only; real vendor descendant non-escape and physical provenance remain
unqualified.
