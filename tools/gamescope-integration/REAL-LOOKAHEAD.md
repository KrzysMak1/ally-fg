# Bounded real-frame lookahead decision policy (not wired into Gamescope)

`real_lookahead.hpp` is a pure owner-thread policy, not a frame scheduler or
presentation implementation. Existing `PairGate` validates the exact A/B
source pair and real-A boundary. Existing `HostClockAdmission` validates
reported host timestamps in a separately established clock domain. Neither
one owns a stock real B delay, controls a backend queue, or decides how B
returns to the stock path. AF02's finite diagnostic consumer validates
already-produced real/midpoint/real records; it does not reserve a real
Gamescope frame or a connector opportunity. This module models that missing
bounded decision only. It has no actual clock calls, timer, interpolation,
model execution, texture, queue, app feedback, or recapture behavior.

## Preconditions external to this policy: production HOLD

The caller must bind the trusted `Regular` host admission result to the
exact already-observed real A, process-wide host token, connector/connection
clock epoch and PairGate epoch. Source A, B and reported host timestamps
must be from the independently verified common monotonic clock domain.
Only real, done, non-abandoned, selected SDR BGRA8 base frames qualify;
identities include the surface, geometry and display lifecycle epochs.
The host report is not physical panel evidence. A valid source ticket's
midpoint is the source timestamp midpoint, not a future host presentation
time. For example source PTS A=10 ms, B=26 ms gives M=18 ms even if the
current host time is 27 ms. The module never attempts to present at that
past source PTS.

A future authorized compositor/backend integration must separately prove:

1. It can hold one real B **without changing or indefinitely blocking
   stock application feedback/acquire/release policy**. It owns B and
   guarantees a bounded existing event-loop wake at the decision deadline
   even if the NPU or feedback is absent. If this is not proved, never set
   `verified_real_delay` or use `Hold`.
2. An actual, currently available, connector-specific generated opportunity
   has a verified unique monotonic serial, future local monotonic target,
   decision deadline, and hard real-B release deadline. All of these are
   supplied by a trusted backend, not calculated from guessed host refresh
   intervals by this module. The hard deadline cannot exceed one observed
   A/B source interval after B became ready (and the source interval is
   capped at 250 ms). Real A must remain the last observed real, with no
   competing real frame in flight that can overtake the offered M.
3. The backend can **atomically accept an ordered M-before-B offer** on the
   exact same base-plane presentation path, or refuse/cancel M *before B
   is released to stock*. This must be an actual backend/queue ownership
   guarantee, not a prediction, app callback, Stage 2 log, or wish that a
   queued M can be cancelled later. A missed M may be discarded, but must
   never appear behind B. Without that contract, do not set
   `verified_ordered_pair` and do not return `atomic_slot_available=true`.
4. Model results are exact finite validated XDNA-NPU results for the supplied
   PairTicket and current source ownership. No CPU/GPU model fallback or
   generated-output capture is permitted. Backend admission and source
   ownership are revalidated at offer time; `result()` receives the actual
   current B, not an earlier reconstructed identity.

Current Gamescope Stage 2 metadata and full compile provide none of the
actual backend guarantees in (1)--(3). No verified real B delay, atomic
M-before-B commit/retirement, feedback policy preservation, host connection
lifecycle authority or physical NPU path is established. Production use is
**HOLD** pending independent real nested and embedded backend validation.

## Decisions and bounded failure behavior

- `PassReal`: return incoming real to normal stock policy immediately.
- `Hold`: exactly one real identity B is tentatively delayed until the
  externally supplied decision deadline; no pixels or commit references are
  retained here. The caller must poll with the original context **at or
  before** that deadline; or call `cancel()` if the opportunity, clock,
  ownership, model health or selected source becomes invalid. A pure class
  cannot enforce wake behavior. If the wake/stock-delay guarantee is absent,
  `Hold` must not be used. No deadline extends on later calls.
- `ReleaseHeld` / `ReleaseHeldAndPassReal`: synchronously return B to stock,
  then incoming real if any, without attempting M. If stock accepts,
  coalesces, or discards real commits, that remains stock's responsibility.
  A repeated notification with the same process-unique held B commit ID
  is never a second actual real frame. If its timestamp/domain/eligibility
  metadata changes or its exact ticket/opportunity is replaced, release
  the originally held B alone to the existing stock policy; never return
  the same real ID as both held and incoming. An unchanged notification
  only polls the existing bounded hold.
- `OfferMidpointThenReal`: an immutable, one-shot **conditional transaction
  offer**, not a submitted or displayed M. Caller must immediately apply
  the externally verified atomic backend contract in the same owner action:
  either accept M ahead of B with guaranteed ordering/release, or abandon M
  and release B immediately. The policy does not retain an in-flight M or
  wait for M presentation feedback. In particular do not enqueue M and
  later call `cancel()` expecting to undo it: this policy has no such power.

The state is bounded to one B and its exact A/B ticket/opportunity metadata.
Wrong source, incorrect midpoint, malformed or expired deadline, stale epoch,
clock conflict/discard reported by the caller, model failure, changed A or B,
missing exact slot, and local monotonic regression all fail closed to stock.
A stale NPU reply while a healthy hold remains is ignored, but cannot extend
the fixed deadline. On a distinct arriving real the held B and incoming real
are returned immediately; no second B enters a pending queue. Process-wide
real IDs, host token, opportunity serial and epoch high-water checks prevent
reusing old A or B after returning B to the stock path. An invalid/stale real
input is simply returned to the existing stock policy; this does not create
new real ownership or extra app feedback. Real commit release authority is
not inferred from a snapshot. All times are unsigned checked by ordered
subtraction; source midpoint addition is bounded by the actual later source
time. No timestamp or serial wraps into a new valid epoch.

```sh
g++ -std=c++23 -fno-exceptions -ffast-math -Wall -Wextra -Werror -pedantic \
  tools/gamescope-integration/test_real_lookahead.cpp -o /tmp/ally-real-lookahead
/tmp/ally-real-lookahead
```

Synthetic vectors demonstrate the pure contract only; notably the accepted
backend permission and timings are test inputs, not an actual compositor
or clock attestation. This does not claim live 2X, actual VRR, display latency,
feedback correctness, or physical hardware operation. Next integration must
prove the external guarantees first and retain an ordinary real-only path.
