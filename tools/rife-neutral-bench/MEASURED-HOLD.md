# Measured transport alternatives — HOLD

These are isolated cloud CPU neutral-fixture experiments, not ROG Ally X
performance, trained model inference, NPU timing, or frame presentation
benchmarks. All original 250ms diagnostic deadlines, independent digest
checks, current-source checks and terminal retirement requirements were
retained. A lower median alone does not justify a default change: tail
latency and successful completion matter more. No experimental transport
or digest-cache code is enabled by these results.

| Isolated alternative | Baseline median / p95 | Candidate median / p95 | Completion |
|---|---:|---:|---|
| Overlap independent native source SHA with Rust exchange (Stage10) | 65.727 / 78.915 ms | 67.185 / 165.271 ms | 8/8 each |
| Same overlap, Stage12 | 62.242 / 71.360 ms | 58.358 / 128.675 ms | 8/8 each |
| Cache freshly computed shared A digest, sliding Stage10 | 46.769 / 73.051 ms | 43.811 / 88.271 ms | 8/8 baseline vs 6/8 candidate sessions |
| Sealed memfd vs anonymous pipes, synthetic Python transport only | 7.812 / 9.983 ms | 6.560 / 11.131 ms | 128/128 exchanges each |

The overlap comparison is the final counterbalanced eight-session batch
per path using stable unique timing-log filenames. A separate twelve-session
batch per path completed all 48 sessions and favored overlap, but the
final batch did not reproduce a tail win; hence HOLD. Earlier runs with
reused PID-only timing-log names were contaminated by log-file collisions
after receipt; they are excluded, not interpreted as transport failures.

The sliding experiment used six actual adjacent pairs per session
(unchanged first-pair path, five shared A/B anchors). Baseline completed
all 40 shared pairs; candidate completed 32, two were canceled before
Ready and six later pairs were not attempted after those failures.
Numbers are successful shared pairs only, not a latency assigned to
failed/dropped work. The candidate performed a fresh SHA of current
immutable owned A to compare previous B, then reused that fresh digest
for the independent Rust-result comparison. Mutation/expiry rejection
tests passed, but the completion regression was not explained by later
successful diagnostic sessions, so HOLD.

The sealed-object experiment alternated eight sessions per transport,
sixteen requests each, with 2,359,296 input and 1,966,080 output bytes.
The Python-only pipe and memfd paths each hash and validate immutable
synthetic data. Thirteen integrity/descriptor tests passed; the candidate's
p95 was worse in repeated runs. This comparison excludes native source
copies/hash, actual Rust receiver, application receipt/status exchange,
model work and renderer. It is not proof of a performance advantage over
the existing real transport. HOLD.

## Control metadata batching: no measured benefit (HOLD)

In the actual neutral warm phase probe, controller receipt/status matching
was approximately **0.005 ms median**; result payload read and SHA were
approximately 0.909 ms and 0.921 ms. These are nested point measurements,
not an additive exact latency decomposition. Control messages are already
fixed small records: SC01 84-byte request header, RA01 212-byte receipt,
SA01 180-byte status, with one final evidence-chain digest. The controller
holds one retained pair through its own RA01 and matching SA01 before
one-shot consumption and only then admits the next pair. Batching or
delaying these per-pair messages would either postpone usable results or
require a different lifetime/current-authority protocol; no measured
bottleneck justifies that change.

The sixteen-pair benchmarks and the actual maximum 32-pair session
bound are not a batch authorization. The neutral fixture substitutes
fixed report/profile metadata and runs no real profiling. Genuine native
per-run profile parsing, exact report rechecks before/after tentative
result, receipt-boundary revalidation, and final rechecks over all accepted
profiles remain mandatory. A future target profile may identify repeated
large file parsing as a cost, but these neutral numbers cannot measure it.
Do not cache across mutable report/profile reads, combine acknowledgments
across pairs, remove strict validation, change deadlines, or assume a
real NPU speedup. Any later batching experiment must independently measure
the complete real evidence path and preserve every individual acceptance
boundary.

## SHA-256 provider and chunk size: HOLD replacement

`source_hash.rs` independently hashes two immutable 1920x1080 BGRA8
patterns (8,294,400 bytes each). It compares the existing Rust sha2
dependency with the same OpenSSL EVP context/init/update/final sequence
used by the C++ boundary, one-shot input versus 64KiB updates. No hashes
are merged or skipped. Each attempt computes two separate SHA-256
digests and validates both against the reference; the two different
pattern digests also matched an independent Python hashlib calculation.
64 counterbalanced timed attempts per mode, two separate batches:

| Mode | Batch 1 median / p95 | Batch 2 median / p95 |
|---|---:|---:|
| Rust sha2 full | 7.619 / 8.084 ms | 7.632 / 8.179 ms |
| OpenSSL EVP full | 7.690 / 8.293 ms | 7.681 / 8.134 ms |
| Rust sha2 64KiB | 7.664 / 8.150 ms | 7.700 / 8.139 ms |
| OpenSSL EVP 64KiB | 7.678 / 8.154 ms | 7.652 / 7.991 ms |

Cloud CPU advertised SHA instructions; OpenSSL 3.5.10 and the same
cached release sha2 dependency were used. All 512 timed attempts matched
both exact digests. Results do not show a stable provider or chunk-size
advantage, and the isolated microbenchmark cannot predict ROG hardware
or complete receipt-to-render performance. Keep the existing independent
implementations; do not introduce Rust OpenSSL linkage solely for this.

Optional developer-only reproduction against already compiled matching
sha2 release dependency and its transitive dependency directory:

```sh
rustc --edition=2021 -C opt-level=3 -L dependency="$RUST_DEPS" \
    --extern sha2="$SHA2_RLIB" tools/rife-neutral-bench/source_hash.rs \
    -o /tmp/ally-rife-source-hash
timeout 30 /tmp/ally-rife-source-hash
```

The benchmark itself links trusted local system libcrypto. It is not
part of the renderer/controller build, changes no production dependency
or cryptographic gate, and emits only synthetic hashes and timings.
