# AFGP local worker client (Linux)

A standalone Rust transport library for the AFGP v1 DualPyr worker specified
in `../npu-preflight/WORKER.md`. This is not a model backend. A successful
exchange only proves protocol acceptance, **not AMD XDNA execution**.

The caller supplies a trusted local `std::process::Command` (absolute,
reviewed executable and worker/model paths recommended). The transport
forces separate anonymous stdin/stdout pipes and inherited stderr. It will
not interpret commands, paths or model choices from any frame or reply.

For integration, the shape of the API is:

```rust,ignore
use ally_afgp_client::{Reply, WorkerClient};
use std::process::Command;
use std::time::Duration;

// These paths and the Linux EPContexts must be supplied and trusted by
// the application owner. See the NPU worker device-smoke documentation.
let mut child = Command::new("/usr/bin/python3");
child.args([
    "-B", "/trusted/ally-fg/tools/npu-preflight/dualpyr_worker.py",
    "--models", "/trusted/linux-contexts", "--run-trusted-linux-contexts",
]);
let mut worker = WorkerClient::spawn(&mut child, Duration::from_secs(30))?;
// bgra_384x256: the application's packed top-down BGRA8 frame, not
// a demonstration model or an automatically generated fallback.
match worker.request(generation, frame_id, &bgra_384x256)? {
    Reply::Ready { previous, current, textures, .. } => {
        // Find retained originals using these exact IDs; do not assume
        // adjacency. Supply textures.plane(0), plane(1), plane(2) as t2, t3, t4.
        let _ = (previous, current, textures.as_bytes());
    }
    _ => {} // Primed/static/cut/stale do not carry texture data.
}
worker.finish()?;
```

All three texture planes are tightly packed 192×128 RGBA16F, little endian,
with no native-endian conversion. All header fields and lengths are checked
before allocation, every binary16 element must be finite, and the cached
history is advanced only on primed, cut or ready. Static and stale responses
retain the anchor. Normally request IDs increase within a generation; a
stale response is defined relative to the retained anchor, not the last
static request. Change generation on source resets.

One absolute monotonic deadline covers the entire request write and response
read, including initial worker admission; valid early fatal responses are
handled while the input pipe is blocked. A fresh deadline applies to
`finish()`, which closes stdin and requires stdout EOF and exit 0.
Each batch permits at most 65,536 successful requests. Any malformed reply,
invalid local frame, timeout, fatal, unexpected EOF or worker error is
terminal: the direct child is killed if still running and reaped. Dropping
an unfinished client also cleans up the child. This is not a subprocess
sandbox; callers must trust worker behavior and any descendants. There
is no CPU or GPU model fallback. No pixels or texture data are written to
disk or logged by this crate; the trusted worker/runtime may maintain
its own caches.

## Tests

```sh
cargo test --locked --manifest-path tools/afgp-client/Cargo.toml
```

The test-only Python child emits deliberate mock protocol records, not NPU
results, and uses no model, device or inference provider. Tests verify the
wire layout, history, bounded sizes, finite FP16, fragmented records,
early responses, blocked pipes, deadlines, exact EOF, exit status and
process cleanup. Real hardware execution needs the separate device smoke
and device-side verification.
