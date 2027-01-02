# Independent fresh native compiler report owner callback — inactive

The Rust deferred-admission controller must independently obtain the fresh
compiler report digest after structural ADMITTED, without using any path or
hash supplied by the supervisor. `_FreshReportVerifier` is a private Python
callable for the **existing trusted direct outer owner**. It does not open an
NPU session, launch a child, execute a model, transfer pixels or enable
streaming/presentation. It returns only a 32-byte report SHA256 on success.
No CLI, wire input, production startup or model fallback is added.

1. After existing physical SDK/device `_prepare` and explicit counter-tool
   qualification, the owner creates its own `_Owner` and calls the verifier
   constructor *before* spawning any child. It requires the exact held
   private empty cache directory FD/path/inode/UID/mode0700, normal original
   owner thread, pinned SDK/tool snapshots and independently supplied exact
   canonical local model path. The existing stable file pin verifier checks
   the pinned graph SHA and 64MiB bound (no model execution).
2. The actual owner spawns two separate direct unreaped groups using the
   existing private native stream machinery. `arm()` is one-shot: it captures
   exact live native/supervisor child objects, direct group IDs and process
   PID/start/boot identities, and selected device identity. Aliasing one child
   or process/group ID under both roles is rejected before observation. A failed arm
   cannot be retried. No process identity comes from a worker message.
3. After structural SA01 ADMITTED, the trusted owner may call the verifier
   with **no arguments**. It independently revalidates exact model/file
   identity and SHA, SDK/device/counter pins, both live owned groups and the
   original held private cache. Existing strict all-NPU report semantics
   and fixed requested VAIML config verification are reused, not duplicated.
   No unexpected config is accepted for an omitted requested level.
4. Held-dirfd mode opens `.` against the retained directory and traverses by
   bounded directory-relative nofollow opens, rejecting unexpected cache
   objects and requiring exactly one report. The optional strict evidence
   reads reject hardlinks, wrong UID or group/other writable source files,
   changed size/inode/mode/timestamps, and path identity changes across a
   read. Report relative directory ancestry/stat identity and exact file
   identity, config identity and digest are rechecked before/after SDK/model
   and live-group verification. This corroborates the exact current fresh
   cache under the trusted owner contract, not protection against hostile
   same-UID code copying old contents into a freshly created regular file or
   changing mount/FD identity undetectably between userspace observations.
5. The verifier is consumed even on error/deadline expiry. It checks the
   original owner thread and immutable admission deadline, does not renew
   it, and returns no digest until every check succeeds. It never signals
   or reaps a child; the existing outer owner must cancel and retire both
   exact groups on error. Rust independently checks its current/deadline
   around the callback, then compares exact SA01 and one-shot binds RS/RA
   before any pair. This report is compiler assignment only: no per-run
   profile, receipt, physical counter delta, BF16 quality or title authority
   can be inferred from it. Existing live-stream HOLD remains.

## Cross-language integration HOLD

This callable is intentionally in the *outer* trusted process that actually
owns the current cache and both direct children. The existing Rust direct
process owner and Python actual physical diagnostic owner are still separate
architectures. Do not run a verifier inside the supervisor/worker, reopen a
numeric child PID, or accept a path/hash over SA01 as a workaround. A future
explicit local bounded owner request can carry only a fixed one-shot request
and this digest from the exact retained outer owner to the Rust closure;
first establish actual process/FD transfer and unified direct group/cache
ownership. That IPC, real native launch, GPU-only retained source texture
handoff and actual physical receipt/quality/presentation gates remain HOLD.
No positive renderer output follows from this callable.

Neutral tests use actual local fresh cache files and actual two unreaped
neutral children, actual stable model/artifact hashing and strict report
parser with synthetic model bytes; only SDK/device physical evidence is
mocked. Test cases include nonempty/replaced cache, wrong or same-byte replaced
model, actual one-child alias, replaced owned group, wrong config, CPU placement, hardlink, duplicate
report, same-byte inode replacement between reads, foreign thread, expired
and already-consumed callback. They are not vendor/compiler execution tests.
