# Stage 2 proposed nested feedback identity diagnostic

Source-pinned diagnostic candidate, **included in the compile-only
workflow, not installed or enabled in a compositor session**. Apply after
the existing stage 0 and stage 1
patches on upstream Gamescope 7b1e43e0d713808195b561b1544a9c37ad6ad2a0,
using corrected stage 1 from ally-fg 524ef9e0d332c8e8a1c8621a089b1ec3c0071435,
after stock stage 0+1 compile qualification. The combined Stage 0–2
source build actually passed on
[run 53195257969](https://github.com/KrzysMak1/ally-fg/actions/runs/53195257969)
(see [COMPILE-CI.md](COMPILE-CI.md)); this was compile-only.
This is not a GPU/model
handoff, generated-frame scheduler, physical scanout, VRR or timing
qualification.

The missing evidence is the precise ordinary game base commit associated
with a host Wayland `wp_presentation_feedback` object. The stock nested
backend requests feedback before attaching the buffer, can return while
unmapped, and can call libdecor before its explicit surface commit. Mere
feedback creation or the aggregate connector counters cannot identify
the game buffer.

The candidate uses a separate default-off `ALLYFG_PRESENT_APPID` (nonzero
decimal identifier) and the existing stage-1 ordinary live-base call
site, without requiring the snapshot opt-in. It tags only the actual
selected, done, non-abandoned main-surface base commit and its exact
texture within the same FrameInfo call. Cached, overridden, paused,
fading, repeated, Steam or overlay content is excluded. On the backend
only a single direct top-level layer without backing or full composite
can carry the tag; final texture identity must match. This narrow path
may produce no diagnostics for many games with alpha/overlays.

No new feedback requests are issued. The existing feedback proxy is
remembered only after a real attach; the bounded per-plane registry
associates the token immediately before the explicit `wl_surface_commit`.
Unmapped/toplevel-reset/decor-commit paths omit tagging, and a pending
association is cleared on new Present, decor commit or early feedback.
The opt-in listener records the actual protocol clock_id; no clock or
conflicting clock IDs suppress output. Presented and discarded callbacks
take the exact proxy at most once and keep all stock behavior. Presented
logs include base AppID/window/commit, process-wide saturating serial, raw clock id,
seconds halves, nanoseconds, refresh, sequence halves and flags;
discarded logs have no invented timestamp. Sixteen entries per plane;
overflow drops diagnostic tags, not stock feedback. The serial is unique
across plane/connector recreation within the process (not across process
restarts); saturation disables new metadata. No extra GPU/model
resources, no file output or changes to scheduler, timing feedback,
acquire/release or app callbacks. Diagnostic stderr itself can add
latency, so this is not a hard-real-time feature.

**Feedback owner lifetime.** Stock listener data is `this`, not a retained
plane. A surface destroy does not destroy its feedback proxies. Every
stock feedback, including untagged ones, is now independently tracked
on the plane; normal terminal callbacks remove its ownership before the
existing callback/destroy/nudge behavior. The plane clears optional
metadata and destroys remaining feedback proxies before decor/surface
teardown. This set tracks the actual outstanding stock proxies and is
not capped at sixteen: evicting or skipping stock feedback would change
timing. It is not a bound on total stock protocol backlog. The owner set
performs dynamic allocation on the existing presentation path (including
untagged feedback). Null proxy creation and listener-registration failures
are checked; listener failure destroys the new proxy. This does not make
stock allocation pressure or the new C++ owner-set allocations
recoverable: under Gamescope's no-exceptions build allocation failure can
terminate the process. There is no claim of fail-closed OOM handling,
hard real-time or bounded stock backlog.

The pinned stock creation, presentation, connector-map erase/clear, and
default-queue dispatch are on `steamcompmgr_main` after initialization.
The input thread uses a wrapper and private event queue, not dispatch of
this feedback queue. This is a source-specific ownership fix, not a
claim that all stock connector/input/display lifetimes are safe. In
particular input's raw surface/connector pointers and process teardown
remain outside this proof. Actual nested testing must
confirm the narrow attach/commit and callback lifetime assumptions,
clock identity and behavior across configuration/focus/teardown before
using these observations to decide presentation. The host clock value
is reported raw, not assumed equal to our scheduler clock, and a host
feedback event is not a claim of physical panel presentation.

Source-only verification:

```sh
g++ -std=c++23 -fno-exceptions -Wall -Wextra -Werror \
  tools/gamescope-integration/test_present_identity.cpp -o /tmp/ally-present-identity
/tmp/ally-present-identity
# From an isolated source tree with exact stage0 + stage1 already applied:
git apply --check /path/to/ally-fg/tools/gamescope-integration/gamescope-stage2-wayland-identity.patch
# From ally-fg, with the pristine upstream source directory:
GAMESCOPE_SOURCE_DIR=/path/to/pristine-gamescope \
  python3 tools/gamescope-integration/test_stage2_source.py
```

The token-table fixture checks invalid input, exact proxy identity,
out-of-order completion, single consumption, capacity, reuse, clearing, recreated-table serial uniqueness and removal/
teardown of forty stock proxies (greater than diagnostic capacity). A
second fixture uses real libwayland client/server over an isolated local
socketpair and the generated `wp_presentation` protocol; no desktop or
physical model is used. It checks that already queued discarded and
future presented/discarded events do not invoke destroyed feedback
listeners, while the neighboring still-owned presented event does.
Example with installed Wayland client/server development packages and
wayland-protocols:

```sh
proto=$(pkg-config --variable=pkgdatadir wayland-protocols)/stable/presentation-time/presentation-time.xml
t=$(mktemp -d)
wayland-scanner client-header "$proto" "$t/presentation-time-client.h"
wayland-scanner server-header "$proto" "$t/presentation-time-server.h"
wayland-scanner private-code "$proto" "$t/presentation-time.c"
cc $(pkg-config --cflags wayland-client) -c "$t/presentation-time.c" -o "$t/presentation-time.o"
g++ -std=c++23 -Wall -Wextra -Werror -I "$t" \
  $(pkg-config --cflags wayland-client wayland-server) \
  tools/gamescope-integration/test_wayland_feedback_destroy.cpp \
  "$t/presentation-time.o" $(pkg-config --libs wayland-client wayland-server) \
  -o "$t/test-wayland-feedback"
timeout 5 "$t/test-wayland-feedback"
```

The Linux source-test CI installs the official Wayland development and
protocol packages on the disposable hosted runner, reports their versions
and exact XML hash, generates the client/server bindings from that XML,
and runs both the standalone identity and real socketpair fixtures.
This is not a nested compositor run or the pinned Arch compositor build.

The source-test job at that revision also passed on
[run 53195258232](https://github.com/KrzysMak1/ally-fg/actions/runs/53195258232),
14 Python and six C++ fixtures, including real Wayland socketpair.
The Stage 2 source fixture applies its three patches to pristine pinned inputs,
checks the embedded header byte-for-byte, and compiles the exact added
paint scope (including the next stock branch) using strict GCC
`-Wmisleading-indentation -Werror`; it checks opt-out/opt-in/repeated
behavior with mocks. It is not a complete compositor translation unit.
The full backend translation unit is qualified separately by the full
Stage 0–2 compile, not by the fixture. The real nested runtime remains
unqualified.
