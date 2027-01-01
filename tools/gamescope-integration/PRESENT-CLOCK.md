# Standalone host presentation clock admission (not wired into Gamescope)

`present_clock.hpp` is a pure, owner-thread policy for a future nested
presentation consumer. It neither reads a live clock nor schedules or
presents a frame. It does not activate the NPU, insert or extrapolate
frames, infer a refresh timer, or prove that a physical display presented
an image. Stage 2's ordinary direct-base metadata alone cannot authorize
this policy: it is separate from PairGate (source A/B and actual real-A
boundary) and the existing synthetic CLI pacing (source timestamp math).

## Why a matching clock ID is not a clock-domain proof

[The Wayland presentation-time protocol](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/stable/presentation-time/presentation-time.xml)
identifies a platform clock by `clock_id`, sends split unsigned seconds,
nanoseconds and refresh-counter words, and reports a terminal `presented`
or `discarded`. The clock stays fixed for that connection; the advertised
identifier says nothing about other timestamps or an independent device.
Refresh is the reported next-refresh interval, not a proof of VRR state.
The sequence can be zero when unavailable. The hw_clock/hw_completion/vsync
flags describe the host's report, not independent evidence of the ROG panel.

Pinned Gamescope uses `clock_gettime(CLOCK_MONOTONIC, ...)`; on Linux a
matching `CLOCK_MONOTONIC` ID only has the same numerical domain when
both processes share the underlying kernel and time namespace/offset.
[Linux time namespaces](https://man7.org/linux/man-pages/man7/time_namespaces.7.html)
can offset the monotonic clock. The protocol expects a directly queryable
clock, but the ID is not independent proof of equivalent namespaces.
Consequently this module accepts only identity mapping of an independently
verified same-domain clock, and explicitly refuses all other IDs, time
namespace offsets, clock conversions or absent evidence. It does not
perform a guessed offset measurement from callback arrival (delivery may
be delayed). The future trusted owner must establish the same-kernel and
namespace/offset evidence (e.g. authorized authenticated local peer and
namespace identity comparison), and bound the host timestamp error.
Nothing here performs that inspection; Stage 2 log text cannot supply it.

## Contract

The caller must bind the exact consumed stock feedback token to the
connector/connection epoch at submission, invalidate on focus, surface,
geometry, output or clock change, and supply actual local monotonic
samples bracketing the callback. Current Stage 2 logs lack these trusted
lifecycle bindings and measured timestamp uncertainty; they are not an
admission input. The supplied independent bound must be positive and no
more than 250 microseconds, with an explicit positive max age no more than
250 milliseconds. These are conservative diagnostic limits, not tuned
hardware parameters. The policy checks raw seconds-to-ns overflow,
ns range, nonzero sequence, uncertainty interval and local receive
bracket (at most 1 ms); on the sequential compositor-owner callback path
its start must be at or after the previous valid same-domain callback bracket end, including discarded or
otherwise rejected feedback (equal
end/start is allowed). It rejects overlapping, future or excessively late
reports.
No unknown v1 flags, and all three vsync/hw_clock/hw_completion bits must
be present. This will deliberately reject many nested presentations.

Strictly increasing process-wide token, commit IDs, valid monotonic
present time and reported sequence prevent replay/regression. A discard
has no timestamp and breaks cadence. A same-epoch clock conflict disarms
until a strictly newer trusted epoch even for duplicate/out-of-order
tokens. A valid fresh conflict token advances the process-wide token
watermark before disarm. The first valid report only seeds;
consecutive reports must have identical explicit nonzero refresh intervals
(1--250 ms), consecutive refresh sequence and nonoverlapping timestamp
intervals, with delta within two supplied error bounds plus one ns rounding.
Any cadence failure drops the current sample and its anchor; future valid
reports start anew without lowering timestamp/sequence watermarks. Old
epoch/connector reports cannot mutate the current cadence. An invalid arm
fails closed; epoch/token saturation never wraps. No extrapolation,
interpolation deadline or physical presentation authority is returned.
`Regular` means only two recent, ordered host reports met this strict
fixed-cadence diagnostic contract. It does not imply actual fixed-refresh
hardware operation, VRR, or permission to schedule generated output.

```sh
g++ -std=c++23 -fno-exceptions -ffast-math -Wall -Wextra -Werror -pedantic \
  tools/gamescope-integration/test_present_clock.cpp -o /tmp/ally-present-clock
/tmp/ally-present-clock
```

Synthetic test inputs are local test fixtures, not a compositor event,
clock attestation, physical timing measurement or inference. Actual
trusted source/output/connection lifetime, clock equivalence and error
bounds are prerequisites to future integration; if any are unavailable,
refuse admission. Actual Stage 2 diagnostic remains unchanged.
