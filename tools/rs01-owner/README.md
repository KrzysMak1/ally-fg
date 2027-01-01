# Linux private result/receipt process owner diagnostic

This source-only candidate exercises the transport and process lifetime
needed by the RS01/RA01 receiver. Exact upstream contract:
`d464e51aff93ffd407aceeb8e489ab7c9c8ebb4b`,
`tools/npu-model-port/RS01.md`, `rife_verified_stream.py`,
`native_rife_stream.py`, and `native_rife_admit.py`. No production
supervisor launcher, CLI, NPU inference, graphics or device access.

The neutral launch API creates two distinct anonymous pipes with atomic
CLOEXEC creation. The receipt writer must support PIPE_BUF >= 212.
In the child only it creates a fresh session (group ID = leader PID),
marks every descriptor >= 3 CLOEXEC with Linux close_range, then clears
CLOEXEC for only the two exact writer descriptors. The child receives
their numbers in ALLY_DIAG_RESULT_FD and ALLY_DIAG_RECEIPT_FD, an empty
inherited environment, and three /dev/null standard descriptors. The
parent never alters inherited descriptor flags; it closes its unused
writer copies immediately after successful exec and owns the readers.
No standard stream is a result or receipt path. Linux close_range with
CLOSE_RANGE_CLOEXEC is mandatory; no unsafe fallback on older kernels.

A future receiver can take the two readers by value. For a real private
supervisor, its entry point must validate writer pipe identity, make both
non-inheritable/nonblocking with the existing private_writers before a
subsequent native exec, establish exact local control and current pair
ownership and follow the existing model/report/profile checks. No report
or receipt authority is minted by this launch layer.

The neutral process owner checks WEXITED | WNOHANG | WNOWAIT rather than
poll/wait, allowing the direct child to be observed without surrendering
its PID/group identity. It sends TERM, then KILL to the exact same group
before reaping the leader. A second cleanup cannot signal after reaping.
It rejects SIGCHLD auto-reap and refuses to signal if ownership is lost
(ECHILD). **Exclusive reaping is an owner invariant:** other threads or
signal handlers must not independently wait for this child. Descendants
must remain in its private group; this is not containment of untrusted
executables. The API never modifies global signal handlers. Calls use
bounded wait deadlines; a timeout preserves explicit ownership for retry.
Drop is only best-effort bounded cleanup, not a way to report success; a
pathologically uninterruptible child may remain unreaped if the caller
discards the owner instead of retrying. Group termination is not a
guarantee that every orphan will be reaped by the system's init.

## Why production remains disabled

The exact existing Python native diagnostic launches its vendor child
with start_new_session=True and owns that **distinct** native group via
terminate_owned_group(child). Killing an outer supervisor group cannot
clean that other group if the supervisor crashes or is abruptly killed.
Real readiness needs an independent trusted group/control owner that
still retains cleanup authority for the exact native group, explicit
request/cancel/acknowledged DONE/EOF state, and final report/profile
revalidation. Anonymous result/receipt pipes and a process exit code
alone cannot prove those properties. This patch deliberately does not
provide a vendor launch path or assume outer group kill covers its
separately sessioned child. Do not start a trained/vendor process with
spawn_neutral. It accepts a caller's trusted absolute neutral fixture
path; this API is not a sandbox or authorization engine.

## Actual tests

```sh
cargo test --locked --manifest-path tools/rs01-owner/Cargo.toml
cargo build --release --locked --manifest-path tools/rs01-owner/Cargo.toml
```

Linux with close_range(CLOSE_RANGE_CLOEXEC) and /usr/bin/python3.
The Python fixture checks its exact inherited descriptor set and null
standard streams. Tests prove parent flag preservation on a deliberately
inheritable stray descriptor, distinct output streams, normal exit and
EOF, and real same-group cleanup after the leader already exited while
a descendant still owns both writers. A TERM-ignoring live child also
requires KILL. Double cleanup, invalid path and bounded wait refusal are
checked. These are neutral byte/ownership tests, not RS01/RA01 acceptance
or NPU/hardware proof.
