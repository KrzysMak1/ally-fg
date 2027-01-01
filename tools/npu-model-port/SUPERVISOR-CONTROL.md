# Private outer-owned supervisor control seam (source only)

This separates native subprocess ownership from the intermediary described in
RS01.md. Exact producer contract d464e51aff93ffd407aceeb8e489ab7c9c8ebb4b.
`supervisor_control.serve_inherited` receives only two native pipe handles,
never a Popen object or numeric native PID/PGID. The future outer trusted
owner directly owns both independent subprocess groups and must terminate
them on any fault. This module has no CLI, vendor launcher, capture,
renderer, production admission or hardware qualification.

## Descriptor contract

Seven distinct anonymous pipes (all fd >=3; no aliases of one another or
stdio, checked by inode before any mutation):

| Endpoint in supervisor | Access |
| --- | --- |
| Native request | write |
| Native response | read |
| Outer request | read |
| Outer cancellation | read |
| Outer status | write |
| RS01 result | write |
| RA01 receipt | write |

Status and receipt records must independently fit PIPE_BUF. All descriptors
become non-inheritable after preflight; control/status are nonblocking.
The existing private result factory validates its own endpoints and retains
the original strict native READY → pinned model → ADMITTED → report → GO
sequence. The supervisor wraps the native request/response fds as binary
stdio-like handles, and does not launch or reap the process. Before
validation failure, descriptors remain caller-owned; after transfer, this
function is one-shot. Its dedicated process **must exit on any error**,
including unexpected partial open/mutation failures, not retry/reuse FDs.
The outer owner must independently clean both groups and never treat a
pipe closure alone as a successful session.

## Wire

All integer lanes little-endian. Fixed request header 84 bytes
(`struct.Struct("<4sHHIQQQQIIQQQQ")`), same identity offsets as RS01
first 84 bytes:

| Offset | Type | Field |
| --- | --- | --- |
| 0 | 4 ASCII | SC01 request / SA01 status |
| 4 | u16 | version 1 |
| 6 | u16 | opcode (below) |
| 8 | u32 | payload length |
| 12 | u64 | generation |
| 20 | u64 | pair |
| 28 | u64 | A source ID |
| 36 | u64 | B source ID |
| 44 | u32 | native width |
| 48 | u32 | native height |
| 52 | u64 | A PTS |
| 60 | u64 | B PTS |
| 68 | u64 | floor midpoint |
| 76 | u64 | exact CLOCK_MONOTONIC deadline |

SC01 opcode 1 PAIR has exactly 2,359,296 payload bytes: two consecutive
little-endian float32 NCHW [1,3,256,384] reduced RGB arrays, A then B.
No protected model/weights or native pixels in the control channel; the
trusted outer caller is responsible for matching original retained
frame provenance and reduction. Exact generation, monotonic pair and
source ordering, geometry, PTS and deadline checks reject before fixed
bounded allocation. Both arrays are immutable snapshots, finite [0,1],
then the existing native input gate independently revalidates them.
One outstanding pair, at most 32 per admitted generation, no queue.

SC01 opcode 2 FINISH has zero payload, exact identity/midpoint of the
last published pair and a new bounded absolute terminal deadline.
Must be followed by actual request EOF; plain EOF or trailing bytes fail.
No successful finish without at least one pair.

The separate cancellation pipe may receive one CX01
(`<4sHHQQ`, magic/version1/flags0/generation/current pair, zero pair for
whole generation). **Any bytes, partial/malformed record, EOF or monitoring
error poison the entire session**; there is deliberately no selective
ignore or success acknowledgment. The monitor independently poisons the
existing result gate (including during an active native Run). It does not
kill the native process or pretend to interrupt vendor Run; only the outer
owner can do that. Request/status polling additionally checks cancellation.
The result factory receives a private nonblocking cancellation-readiness
probe (only able to reject). Inside the existing receipt lock it checks
that pipe directly immediately before RA01 write, even if the cancellation
monitor is descheduled; the probe acquires no monitor lock and never calls
gate.cancel. Independent pipe writes cannot be made atomic with one another:
asynchronous cancellation cannot revoke a receipt already committed or
guarantee ordering after the final readiness poll. Outer current state
must invalidate its use and retire both groups.

SA01 status is 180 bytes: same 84-byte prefix (length 0), followed by
three 32-byte digest fields: report, profile/chain, fields. Each write
is atomic and bounded.

* Opcode 1 ADMITTED: only generation and admission deadline nonzero in
  the identity fields; report digest, other two digest fields zero.
* Opcode 2 PUBLISHED: exact pair/geometry/PTS/deadline, report, actual
  profile and field digests from the existing result factory, after
  complete RS01 and committed RA01. **Not a receipt or substitute for
  RA01**. Outer must drain/stage RS01, read RA01, then read this status
  without blocking producer, independently validate and recheck current
  identity; no status alone grants consumption.
* Opcode 3 DONE: exact FINISH key/deadline, unchanged report digest,
  SHA256 of each complete 180-byte PUBLISHED status concatenated in
  order, zero fields digest. Emitted only after actual request EOF, native
  input closure, exact native DONE marker and native response EOF,
  and final exact compiler report plus all recorded profile rechecks.

The final status is correlation, not an attestation or successful process
exit. The outer owner must still independently observe both exact leader
exits without reaping, terminate their groups before reap, revalidate
cache/profile evidence as required, require status EOF, preserve current
identity/deadline/cancel and never publish on the basis of DONE alone.
It must retain cancellation ownership until it has accepted the terminal
status and completed teardown. This source endpoint has no production
caller; the Rust controller for these three additional control channels
remains unimplemented. Vendor descendant non-escape and actual XDNA
profile/timing/physical proof remain HOLD.

## Neutral verification

```sh
python3 -B -m unittest -v test_supervisor_control test_rife_verified_stream test_native_rife_stream
```

The fixture uses seven real pipe pairs and actual private Python
control/RS01/RA01/native RFS1/RFR1 code with neutral model bytes and
mocked report/profile evidence only; it sends the real request and echoes
the exact deadline/identity, checks native ACK, consumes matching RA01
via the existing decoder, and tests native DONE/EOF and final evidence.
It deliberately returns a complete candidate after observed cancellation
and verifies no result/receipt/status escapes. A separate deterministic
regression holds the cancellation monitor, injects a readable cancellation
during the final receipt report recheck after its initial live check, and
proves a fully staged RS01 receives no RA01. Tests also cover malformed
header/length, alias preflight, nonfinite/expired inputs, unexpected
request/cancel EOF, mismatched FINISH, trailing data and changed final
report/profile. The actual Rust receiver was independently pipe-tested
but is not yet linked to this new control fixture. NumPy and ONNX Runtime
are imported through the existing numeric validator; no ONNX Runtime
session/model, trained inference, GPU/NPU device or actual vendor
process is run.
