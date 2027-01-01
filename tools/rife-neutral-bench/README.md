# Neutral transport timing (not frame generation performance)

Explicit development benchmark only. No game, Vulkan submission, vendor
runtime, model run, or physical NPU. Fixed synthetic output is created once
by the native neutral Python fixture, before its request loop. Each path
uses 16 separate one-shot sessions, exact 1920x1080 native BGRA8 A/B,
384x256 reduced FP32, exact monotonic capture A+250ms freshness, and the
real neutral Stage10 ABI + owned seven-pipe supervisor/native protocol.
Each success requires COMPLETE, retired process and consumed handle;
no retries after failed samples or deadline widening. Stop if cleanup
cannot be established. Stage12 polls completion at 1ms; observations
include scheduling delay and are not GPU/scanout timestamps.

Build and run against a trusted existing neutral-test feature library:

```sh
g++ -O2 -std=c++23 -fno-exceptions -ffast-math -Wall -Wextra -Werror -pedantic \
    tools/rife-neutral-bench/benchmark.cpp -ldl -lcrypto -pthread -o /tmp/ally-rife-neutral-bench
timeout 90 /tmp/ally-rife-neutral-bench "$NEUTRAL_LIBRARY" > neutral.csv
```

The existing library embeds its build checkout's fixture path. To explicitly
measure the **current** checkout using that library, the test-only
`ALLY_TEST_PYTHON` selector can use a trusted wrapper whose absolute
paths you choose. Do not select this wrapper in a production context.
Example (trusted path without quotes/newlines; output directory new,
private). Run separately with mode cold and warm:

```sh
root="$(pwd)"
python="$(command -v python3)"
out="$(mktemp -d)"
mode=cold
printf '#!/bin/sh\nexec "%s" "%s/tools/rife-neutral-bench/fixture_probe.py" "%s" "%s" "%s" "$@"\n' \
   "$python" "$root" "$root" "$out" "$mode" > "$out/interpreter"
chmod 700 "$out/interpreter"
ALLY_TEST_PYTHON="$out/interpreter" timeout 90 /tmp/ally-rife-neutral-bench "$NEUTRAL_LIBRARY" > "$out/timing.csv"
```

The optional wrapper instruments only the exact neutral scripts and writes
per-supervisor *timing metadata* in a private local directory after the
protocol exits, never frame data. Timings are nested and not additive.
Warm mode shifts imports that the mock report parser skips to before
ADMITTED, as genuine `report_summary` already imports midpoint
(including NumPy and Python ORT) during valid native admission. This is
a timing experiment, not skipping the real report or importing/running
a model. It does not modify production behavior. Compare separately
logged admission, not only pair latency. No claim that these cloud CPU
measurements predict the ROG's NPU, FPS, or presentation latency.

CSV summary rows use nearest-rank p95, min and arithmetic median for
successful samples; sample rows list all failures. Stage10 ready includes
all source validation/copies, pipe traffic, fixed synthetic fixture,
scheduler and result validation; consume separately measures the final
callback + anchor hashing. Terminal includes process teardown, not
picture latency. Stage12 completed is observation of its metadata count.
Zeros for Stage12 ready/consume mean not observable externally.

The paired `validation_copy.py` microbenchmark runs 64 alternating
preallocated immutable reduced input validations (warm imports, old
discarded serialization versus new validation-only). The actual native
request still independently validates and serializes both arrays.
No changes to shape, numeric bounds, deadline, digest/receipt checks,
or data ownership.

## Measured cloud reference (warm diagnostic transport)

Actual plain CPU-only neutral reference run, 32/32 successful one-shot sessions
(16 Stage10 + 16 Stage12), with warm imports and the original deadline and
cleanup checks:

| Observation | Median | p95 |
|---|---:|---:|
| Stage10 ready | 63.743 ms | 86.048 ms |
| Stage10 completed/consumed | 64.337 ms | 86.625 ms |
| Stage12 completed count | 62.765 ms | 84.553 ms |

These are different observation points, not a controlled end-to-end comparison.
Do not extrapolate them to trained inference, FPS, physical XDNA or picture
latency. The separate validation-only copy microbenchmark is intentionally
narrow; no overall performance improvement is established. To reproduce,
use the warm mode above and preserve the complete CSV, including failures,
admission, consume and terminal measurements; do not widen deadlines or retry.

For smaller alternating A/B comparisons, pass an explicit sample count
1..16 after the trusted library path (default remains 16). The additional
Stage10 phase metrics distinguish first successful submit-state observation
(including the control step) and Ready-state validation step. The interval
between them includes asynchronous Rust/pipe work, scheduling, and poll
granularity; it is not pure inference. The status rows record actual offer
enum, terminal phase and destroy result; failed terminal cleanup or
cancellation remains a failed sample, even if a receipt was consumed before
expiry. After one-shot consumption Stage10 waits for an Idle observation
before its single FINISH request; this is not a retry of the pair or
relaxation of the original deadline.

Use a new private phase-log directory for each comparison. Each probe creates
an exclusive mode-0600 log with a unique random suffix; repeated process IDs
cannot collide. A missing log or nonzero terminal result is not a successful
measurement. No source hash overlap experiment is enabled by these tools.

## Adjacent-pair sustained diagnostic

`sliding.cpp` uses one already admitted Stage10 session and six genuine
adjacent neutral pairs. Each subsequent A is the exact previous B capture
stamp and immutable source content; each new B receives its own current
stamp. The first pair's originals and subsequent synthetic B arrays are
allocated before their respective timing window. The same reduced zero
input is used by the fixed neutral wire peer. Every pair retains the
original A-ready + 250ms deadline, not a fresh 250ms from new B. Elapsed
pair timing starts immediately after the new B observation (not the exact
B-ready timestamp); rows include A age, actual control phase and
whether deadline is still live. The first pair includes lazy fixture
imports if cold; use the explicit warm timing interpreter above for
comparisons. Failure stops that session; no replay/retry of the pair.
Only terminal COMPLETE plus retired process and consumed handle marks
a session successful.

```sh
g++ -O2 -std=c++23 -fno-exceptions -ffast-math -Wall -Wextra -Werror -pedantic \
    tools/rife-neutral-bench/sliding.cpp -ldl -lcrypto -pthread -o /tmp/ally-rife-neutral-sliding
timeout 20 /tmp/ally-rife-neutral-sliding "$NEUTRAL_LIBRARY"
```

This is CPU transport and retained-anchor validation only, not a sustained
game, hardware NPU, renderer, or physical presentation benchmark.
