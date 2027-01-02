# Deferred fresh report binding — private transport prerequisite

The existing neutral controller pins a nonzero expected compiler report
before spawning either child. A real fresh-cache native compiler report does
not yet exist then. `Controller::new_awaiting_report` and the corresponding
receiver constructor preflight all seven pipe identities before spawn as
before. An unbound receiver cannot stage bytes; attempting to do so poisons
it. The existing pinned constructor/admit pair remains available unchanged.

`admit_independent` waits for exact structural SA01 ADMITTED, then calls
the independent trusted cache owner with **no wire bytes or path supplied**.
The callback must independently inspect the actual fresh private compiler
report of the exact owned session and validate pinned model, strict all-NPU
assignment, SDK/device/config/owner identity; returning a supplied or prior
wire digest is not trusted. This bounded callback returns only its own
nonzero SHA256. The controller checks current/deadline before and after the
callback, compares exact SA01 including the independent hash, then binds that
hash exactly once to the receiver before entering Idle; checks current/deadline
again. Missing/zero/mismatching evidence, wrong API use, cancellation, timeout
or panic poisons/cancels the controller; actual outer owner must retire both
trusted direct leader groups. No inference or hardware attestation is made.

The existing Python private physical native owner already independently
reads actual compiler report/profiles and correlates exact owned XDNA process
counters. This API makes the Rust report binding practical but **does not**
wire that physical owner, launch a model, establish same-session GPU source
ownership, or replace its model/SDK/counter gates. Stage10/12 remains neutral.
A future reviewed direct Rust host needs to provide the genuine independent
fresh-cache verifier and owned native/supervisor process setup. RetainedPair
already retains native pixel ownership in Rust and only reduced bytes go into
SC01; no Python copy of full pixels is required by that transport. Actual
trusted source/epoch/lease/reservation and output/presentation remain HOLD.

Neutral tests create a new report file in the actual separate supervisor
process after spawn, before ADMITTED. The controller callback reads the
separate file and hashes its exact intentionally synthetic contents, then
exercises actual SC01/RS01/RA01/SA01 and terminal cleanup. No vendor compiler
or NPU is involved. Other tests cover wrong/zero report, invalid API use,
current loss during independent read, unbound stage and repeated bind.

## Neutral private owned-pair performance evidence

Development cloud, actual existing private seven-pipe Python neutral
fixture, distinct 1920x1080 native BGRA buffers and fixed 384x256 FP32 reduced
buffers. Four fresh sessions, one warmup each, then 16 interleaved baseline
and owned requests each (32/32 samples), monotonic timings, original 250ms
owned deadline, every session FINISH/EOF/two owned child exits. No real model,
GPU capture or NPU. Reported p95 is the observed floor-index empirical
percentile, not a runtime guarantee.

| Stage milliseconds | Baseline median | Owned median |
|---|---:|---:|
| Total | 7.766 | 16.974 |
| Duplex transfer | 6.243 | 6.438 |
| Receipt decode | 1.268 | 1.304 |
| RA01 read | 0.043 | 0.036 |
| SA01 read | 0.005 | 0.007 |
| Profile check | 0.081 | 0.096 |
| Report check | 0.031 | 0.032 |
| Owned input validation | — | 8.933 |

Baseline total p95 9.043/max 11.761ms; owned p95 18.323/max 20.474ms.
A separate two-session instrumented run (16/16 samples) measured owned
validation median 8.869ms, of which full SHA pair 7.679ms and reduced SHA
pair 1.083ms; total owned 16.524ms vs baseline 7.422ms. Callback was a
neutral constant-time identity check (median 81 calls/pair), not a physical
owner. No meaningful readiness optimization established; hashing distinct
full buffers dominates. Do not remove independent byte verification, renew
a deadline or infer physical FPS. The direct Rust ownership route is useful
to avoid otherwise unnecessary full-pixel FFI transfer, not to skip required
independent trust-boundary hashes. No benchmark thresholds or claims.
