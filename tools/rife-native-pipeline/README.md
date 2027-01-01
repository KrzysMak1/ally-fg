# Offline RIFE batch qualification

Linux 5.11+ and Rust 1.89+ are required. Use a trusted AMD Python environment
configured as in MIDPOINT.md with the reviewed worker tree at 43e3b7c.
That tree is a separate prerequisite until integrated. The isolated Python
bridge checks the three source digests. Supply a trusted, immutable worker
directory, Python installation, model, runtime environment and validated
compiler outputs. The digests do not secure an untrusted Python installation
or bytecode cache. The worker pins the model. SPIR-V is trusted executable
input and must come from the reviewed shader compilers.

From this crate, with absolute paths in shell variables and AF01 on stdin,

```sh
cargo run --locked -- "$PYTHON" "$WORKER_DIR/qualification_pipe.py" "$MODEL" "$RQ_VERTEX" "$RQ_FRAGMENT" 2
```

RQ_VERTEX is vs_main.spv and RQ_FRAGMENT is rife_compose.spv. Supply N+1
consecutive packed AF01RGBA records and EOF for 1–8 adjacent pairs. Use a
single-reader blocking pipe. Keep geometry fixed from 2×2 to 1920×1080 and
PTS gaps from 2 to 250000000 ns. The parent retains up to nine native frames
and eight field pairs. It emits one metadata line only after all draws,
listing alternating native and midpoint PTS including both endpoints.
No AF02, pixel files, playback, fallback or model execution in Rust.

The child redirects diagnostics to stderr. Its private readiness channel
closes after the first read request following strict VitisAI admission.
A separate inherited anonymous blocking pipe carries RQ01. The parent checks
exact pairing, displacement limits ±383 horizontally and ±255 vertically,
mask range, EOF and exit status before composition. The five-minute deadline
covers admission, pipe transfers and worker exit. Failure triggers direct
child cleanup and group termination while the leader is running. OS stalls,
process reaping and Vulkan calls can outlast the deadline. Use an external
supervisor for a hard job limit. No result attests physical XDNA execution.

Run cargo test --locked for fixture transport and failure cases. To include
the synthetic worker and actual Vulkan midpoint pixel check, export RQ_VERTEX
and RQ_FRAGMENT and run cargo test --locked -- --include-ignored with the
desired Vulkan ICD and validation layer. Fixture code is test-only.
