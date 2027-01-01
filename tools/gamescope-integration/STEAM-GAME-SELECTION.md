# Dynamic selected Steam-game source policy (inactive)

**Source-only proposed control seam. No actual Steam control, game launch,
Quick Access integration, capture, NPU inference, compositor hook, output or
presentation activation.** The current static diagnostic selectors and their
mutual exclusion remain byte-for-byte unchanged. No global desktop capture.

## Why a SteamUI selection or Gamescope AppID is not launch authority

At exact stock Gamescope `7b1e43e0d713808195b561b1544a9c37ad6ad2a0`,
[steamcompmgr.cpp:6472–6505](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/steamcompmgr.cpp#L6472-L6505)
reads the X11 `STEAM_GAME` property and lets it be authoritative in steam
mode; outside that mode, it may use the X11 window ID instead. Initial
window state [uses GetAppIdFromPid](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/steamcompmgr.cpp#L6723-L6742),
whose [actual implementation](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Utils/Process.cpp#L782-L806)
can derive an AppID from a cgroup or the process hierarchy. A later
[property notification](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/steamcompmgr.cpp#L7912-L7930)
can change the AppID and make focus dirty. These are useful stock
observations, not authenticated proof of a launch or source ownership.
Do not treat SteamUI MainRunningAppID, process names, window properties,
process hierarchy, desktop focus or arbitrary AppID matching as that proof.

The actual Stage8/9 source additionally requires exact current connector,
focus window, clean focus serial, selected main surface, matching window
sequence and app/commit IDs, acquired/done real base commit, not Steam/UI,
overlay, external overlay, streaming, override, cached, repeat or screenshot,
raw SDR source and existing acquire/release proof. The actual Stage8 dirty
focus transition brackets stock focus serial change before allowing a new
observation. It uses a process-static `ALLYFG_RIFE_INPUT_APPID`, not a
runtime launch ticket. This patch does not change it or infer a new target.

## Proposed typed local controller boundary

`steam_game_selection.hpp` is a standalone, single serialized owner-thread
policy. It accepts explicit trusted controller events, in one strictly
increasing process-lifetime sequence. The future local adapter must establish
all these facts independently; there is no public authority mint or remote
RPC here. Stale/duplicate event serials cannot overwrite current state;
serial exhaustion fails closed.

* `set_launch(event, SteamLaunch{steam_session, launch_epoch, app_id})`:
  the trusted Steam launch owner identifies exactly the launched game with a
  nonzero session and monotonic process-lifetime epoch. AppID 0 and Steam
  shell 769 are rejected. A new launch, even another invocation of the same
  AppID, clears every prior preference/window/stamp. No launch discovery.
* `set_preference(event, exact_launch, SteamGamePreference{appid,
  master_enabled, app_enabled, multiplier, model})`: the trusted backend
  delivers a coherent **current-launch** snapshot of persisted per-game
  settings. It is not a settings store and never authorizes selecting another
  game's UI context. Other-game preferences can be saved by the separate UI
  backend without selecting that game. The existing midpoint RIFE path can
  only accept model Rife and multiplier 2; other settings remain HOLD. Every
  new preference snapshot revokes old stamps even if values repeat. The
  setting's event serial is the exact controller revision. The independent
  `disable_master(event)` kills all current selection without needing an
  AppID; observing new focus alone cannot re-enable it. A new explicitly
  enabled snapshot for the exact active launch is required.
* `observe_window(event, SteamSelectedWindow)` is called only with the
  actual stock selected current live base and independently proven launch
  binding. The opaque nonzero `source_lease` is issued by the trusted
  launch/window owner for the exact selected window and surface lifetime,
  not inferred from a client AppID. The observed stock app and commit app
  must both equal that launch. Actual `Domain` binds window sequence,
  surface/geometry/display epochs, admitted geometry 2..1920 × 2..1080,
  raw SDR flag; role predicates require exact current main focus/single
  base layer/acquire-release and exclude Steam shell, overlays, streaming,
  desktop, overrides, cached/repeated and hypothetical generated/screenshot
  paths. A different source lease or domain invalidates all pending stamps.
  Repeated exactly identical current observations do not churn selection.
* `invalidate(event)` is used immediately on owner dirty focus, source or
  device change, output remake or requalification. `clear_launch(event)`
  on launch end. Both invalidate the old stamp; restoration of the same
  surface requires a fresh observation. Replayed older launch identity
  cannot re-arm, even if its AppID matches.

`selection()` returns only an immutable `SteamSelectionStamp` containing
launch identity, domain, source lease, preference revision and revocation,
not model/hardware/streaming readiness or an output permission. The actual
owner must correlate that stamp with its Stage8/9 `RifeFullStamp` generation
and revocation, actual commit/source tokens and current outstanding pair;
`admit_real(stamp, RealCommit)` is only the exact current selected-domain
base-commit predicate, not a way to prove external source ownership.
The existing Stage10 bridge's complete PairV1/source IDs/PTS/deadline and
actual receipt checks stay independent. No worker may mutate the policy.
A future implementation must publish invalidation using the same real
owner/atomic revocation synchronization used by Stage8 and request cancellation
of any pending admission/inference/record/receipt pipeline before it can
consume or submit stale work. The exact stamp must remain current at every
boundary (including before actual submission). Merely polling UI settings
or copying this single-thread object into a worker is not that guarantee.

The existing static diagnostic modes remain separate. A real dynamic mode
will require explicit opt-in, mutually exclusive with all static selectors,
trusted actual Steam launch/window ownership provenance, owner-thread hooks,
master/per-game revision publication, and separately qualified physical NPU,
actual host/backend delivery and retirement. None is implicitly enabled by
this policy or by UI preference persistence.

## Tests

```sh
GAMESCOPE_SOURCE_DIR=/trusted/pristine/gamescope-7b1e43e0 \
ALLY_VULKAN_HEADERS=/trusted/vulkan/include \
python3 -B tools/gamescope-integration/test_steam_game_selection.py -v
```

Strict neutral C++23 test exercises explicit launch-only selection; no inferred
active game; same-AppID relaunch; wrong AppID/launch binding/current role;
master/per-app kill and unsupported settings; focus loss/recovery, window,
surface, geometry, display and source lease changes; stale events, wrong
stamps, abandoned/cross-domain real commits and event exhaustion. The exact
pinned source test applies Stage0–9 and verifies actual property/PID fallback,
real selected commit/focus gates, dirty-transition ordering and unchanged
static selector/absence of any hook for the proposed policy. No real Steam
account, game, desktop, NPU or hardware is touched.
