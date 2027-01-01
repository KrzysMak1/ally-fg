# Stage10 → external RIFE composition (inactive neutral diagnostic)

This standalone C++ control-owner bridge exercises the real Stage10
`NeutralControlBridge::consume` callback against the separate external
RIFE recorder ABI. It has no production entry point, no model execution,
no capture/device/loader/target acquisition, no submit/present, and no
frame export. It requires the explicit neutral-test source define.
It is not the Stage12 owner lifecycle adapter. Do not attach this
bridge to a live compositor.

The host transfers a sole already-created recorder owner by reference,
with exact trusted ABI function pointers and independently issued
`ExactPair` plus bounded current authority callback. The library,
device, queue, target, exclusively begun primary command and callback
context remain host-owned, live and identity-correct. All calls and
destruction are quiescent on the same control thread. The host must
ensure the current callback cannot reenter the bridge or revoke and
then reinstate an old identity.

The private callback can only be invoked through the real Stage10
one-shot consume method, not by accepting arbitrary field spans from
a public caller. Stage10 validates RA01+SA01, copied source SHA256,
field digest and numeric ranges. Bridge separately compares all pair,
domain, revocation and capture stamps with the retained expected
identity and checks current/deadline before, during and after the
recording; never derive authority from the receipt's IDs or from
hardware_verified (must be zero in this neutral path). External
recorder copies native/field bytes synchronously; bridge retains no
borrowed pixel span. Neither diagnostic source ready times nor these
point checks give atomic physical presentation authority.

This intentionally stops before **any submission**. If the callback
records, the command is irrevocably discarded even if Stage10
subsequently rejects the outer consume (e.g. revocation). No ticket
or command is returned to another submitter. The host discard callback
must actually reset/free the exclusively owned, never-submitted
command; returning true without doing that is a caller contract
violation. Before retiring, the bridge queries ABI outstanding and
requires exact owner ID, serial, command and retained pair. OK and RECORDED_EXPIRED require a complete matching returned
record ticket. HOLD requires an entirely zero returned ticket; only a
separately recovered exact outstanding ticket can then be retired.
Unknown ABI statuses or partial output always quarantine, even if a
matching outstanding ticket is available. RECORDED_EXPIRED is never accepted, but still
requires exact discard and retirement. HOLD without a correlatable
ticket conservatively quarantines even if no recording occurred:
internal ABI private outstanding could be unobserved. Failed discard,
retire, incorrect ticket or unexpected outstanding state all permanently
quarantine. The bridge attempts the explicit ABI quarantine once,
then the host callback must retain the actual command, target, device and
loader/resources for process lifetime, even if the opaque ABI handle
remains nonnull. No replacement owner or retry hides unknown cleanup.
If no record was attempted, the begun command remains with the host;
bridge never claims discard occurred. Normal explicit close destroys
only a nonquarantined owner and does not destroy host Vulkan objects.
No new physical or hardware qualification is created.

## Standalone control and lifecycle fixture

From repository root, against a trusted existing **explicit neutral-test**
`tools/rife-ffi` Rust release library and installed Vulkan headers,
OpenSSL, Python/NumPy runtime dependencies:

```sh
g++ -std=c++23 -fno-exceptions -ffast-math -Wall -Wextra -Werror -pedantic \
    tools/rife-composition-bridge/test_bridge.cpp -ldl -lcrypto -pthread \
    -o /tmp/ally-rife-composition-bridge
timeout 90 /tmp/ally-rife-composition-bridge "$NEUTRAL_LIBRARY"
```

Actual Stage10 → Rust C ABI → owned neutral Python supervisor/native
fixture, real seven-pipe control/RS01/RA01/SA01 path; the renderer ABI
functions and host Vulkan discard/quarantine are **mocked**, with no
Vulkan calls or claimed GPU execution in this fixture. Tests verify
all four mutated original caller buffers remain independently owned,
exact flow and mask, one-shot use and exact retained identity,
successful discarding, revocation during record, revocation on outer
consume, RECORDED_EXPIRED, wrong/missing outstanding ticket, failed
discard, failed retirement, malformed zero-owner OK/EXPIRED, partial
HOLD output, unknown ABI status, initial outstanding cancellation,
recoverable clean HOLD, and terminal quarantine. Each actual
neutral Stage10 session completes process cleanup. Actual software
Vulkan shader submission/readback tests remain in the separate
external recorder fixture, not this bridge. Hardware/NPU and real
Gamescope integration remain HOLD.
