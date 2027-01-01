# Actual integrated neutral outer-owned controller

This adds a separate neutral launch wrapper on top of the exact corrected
SC01/SA01 protocol, private RS01/RA01 Rust receiver and existing
`ally-rs01-owner::dual` process-group owner. Source base
`dbb188fc83325f017b3f11e3ca15c87d63d4e91d`.
No vendor launcher, trained model, fallback motion estimation,
compositor activation or NPU/physical hardware qualification.

## Ownership and ordering

* The outer trusted owner creates all seven distinct anonymous CLOEXEC
  pipes. A controller factory transfers five outer endpoints and borrows
  the two native endpoints to validate exact identity/access/atomic
  capacity before either child is spawned. Factory failure launches
  neither child.
* The outer owner itself starts the neutral native peer with private
  native stdin/stdout, and independently starts the intermediary in a
  separate session. The intermediary receives only seven exact private
  endpoints through explicit environment names, its generation and
  admission deadline, and null stdio. The child alone marks every other
  FD CLOEXEC before exec; the parent does not mutate inherited FD flags.
  Unused control/writer ends close immediately. The supervisor gets no
  native PID, waitpid or numeric group authority.
* The controller executes the actual bounded pair wire, concurrent
  request writer and unaccepted result staging, independent RA01
  receipt and exact SA01 corroboration, one-shot diagnostic callback
  and terminal status/RS/RA EOF validation. All current-pair gates remain
  required. The neutral wrapper retains both exact direct leader leases.
* Successful terminal transport does **not** make a session complete.
  Both direct leaders must separately exit zero (WNOWAIT with repeated
  bounded current/deadline checks); then both exact groups are retired
  before reaping under the remaining terminal deadline. A nonzero
  native or supervisor exit fails the whole session even if every
  terminal wire record and EOF already arrived.
* On any transport failure, panic or current cancellation, invalidate
  controller and close/cancel its private endpoints first; immediately
  attempt termination of both owned groups before returning. Cleanup
  failure/timeout retains exact leases for explicit retry; the returned
  error distinguishes transport/process fault from cleanup error.
  Partial launch failures retire only actually owned groups.
  Best-effort Drop is not completion proof.

The trusted neutral fixture paths are caller supplied; this is not a
sandbox, launch authorization engine, hardware attestation or control
of arbitrary existing process groups. Exclusive outer reaping, outer
owner survival and no descendant group escape remain prerequisites.
The actual vendor subprocess/driver descendant behavior, external
cache/report/profile owner and independent evidence checks, physical
NPU execution/timing/quality and compositor presentation remain HOLD.
Neither a clean terminal status nor neutral process exit grants any of
those. No production caller is wired.

## Tests

Use the controller crate commands in README. The owned neutral test
selects absolute Python from ALLY_TEST_PYTHON (if provided) or the first
absolute python3 on PATH. The trusted test script explicitly receives
the caller's optional Python dependency path; the subprocess environment
otherwise remains cleared. The fixture checks its exact inherited FD
set before importing the actual Python supervisor. No model session is
created; model bytes/report/profile are mocked as in the direct
cross-language test. Native RFS/RFR wire, strict numeric validation,
Python RS/RA and Rust controller/receiver are real.

In addition to existing direct pipe tests, new actual group tests
exercise:

* Full seven-pipe cross-language success, exact terminal EOF and both
  independent leader exit zero plus group cleanup.
* Current cancellation while neutral native peer has consumed the full
  request and installed TERM ignore. Also a separate case where the
  native leader has already exited and a TERM-ignoring descendant
  remains in its exact group holding native response open. A private
  test-only readiness marker and real pidfd show the process alive
  before cancellation and exited after group cleanup; no signaling of
  a PID supplied by the fixture.
* Receipt accepted but mismatched SA01, actual intermediary crash after
  complete tentative result and before RA01, and valid terminal wire
  followed by nonzero exit from either exact child: all fail closed and
  retire both groups; no successful session or unreceipted consumption.
* Partial second spawn failure retires the already-launched native
  group; controller preflight failure launches neither child.
