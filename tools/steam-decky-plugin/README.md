# Ally-FG Steam Quick Access preferences (development)

This scope is intended for the right-side Quick Access Menu in Steam Gaming
Mode on CachyOS. It does **not** make Linux frame generation ready or install
Decky, Steam or Gamescope. The plugin frontend uses the official
[Decky plugin template](https://github.com/SteamDeckHomebrew/decky-plugin-template)
API and Decky's local backend RPC, not an unauthenticated network service.

## Backend settings contract

`main.py` is an unprivileged Decky Python backend. It uses only the
loader-provided user-owned settings directory, a dedicated mode-0700
subdirectory, mode-0600 settings and lock files, a bounded strict JSON
schema, nonblocking exclusive lock and atomic, fsynced replacement.
There is no shell, subprocess, network or live capture invocation.

- `get_status(appid|null)` reads preferences for one exact numeric Steam AppID.
- `set_game(appid, enabled, multiplier=2, model="rife")` edits one game's
  saved request. `dualpyr` is a distinct alternative preference; neither model
  is qualified on physical XDNA yet. Only the implemented 2× candidate is
  configurable now; other rates are not fabricated.
- `set_master(enabled, expected_appid|null)` saves the master preference
  and returns the status for the supplied UI context; it does not approve any
  active game, and never enables whole-screen capture.

Status distinguishes `settings_appid` from `active_appid`. The latter remains
null until a separate live owner supplies verified selected source identity;
NPU is always `unverified`; a requested game is `hold`, not running. Wrong
AppID, no selected game, or disabled preferences do not authorize a frame.
`OwnerIntentGate` is a future serialized owner-only exact AppID/window/
generation/revocation seam, not a Decky RPC or readiness grant. Every live
source, hardware and presentation gate remains independently mandatory.

This does not install a Decky plugin. Frontend source is in `src/`, but
actual UI execution and live compositor integration remain separate work. Desktop Big Picture/Decky compatibility and real Gaming
Mode on the target handheld still require verification.

## Neutral tests

```sh
cd tools/steam-decky-plugin
python3 -B -m unittest -v test_main
```

Temporary files and a mocked Decky module only; no Steam session, model,
physical device or compositor capture is accessed.

Changing a preference, including disabling and re-enabling master, does not
create a new trusted launch or authorize a retained frame. The separate [Steam game selection policy](../gamescope-integration/STEAM-GAME-SELECTION.md)
describes the required owner-bound source checks. The actual live
selector must independently revoke epochs on every setting/launch/focus change
and bind window, surface, geometry and display identity before any capture.

## Quick Access frontend

The Decky QAM panel, pinned build instructions, supported Steam context
checks, explicit no-active-runtime state and neutral frontend fixtures are
in [FRONTEND.md](FRONTEND.md). It uses the above three RPC methods directly
and never holds capture authority. A real user-side install or Steam
session is not part of this source qualification.

## Owner-only preference revision and wake hint (inactive)

Every successful settings mutation now increments a persisted uint64 revision,
including identical values and disable→enable before the next observation.
Version-one preferences remain readable and migrate on the next successful
write; revision zero is not an owner snapshot. The RPC schema is unchanged.

`OwnerPreferenceReader` is for the independently verified serialized launch
owner, not Decky RPC. It takes an exact `CurrentLaunch`, reads protected files
under the same shared nonblocking lock, detects changed identity, rollback or
same-revision replacement, and returns a bounded immutable snapshot valid only
inside its lease. The owner must acquire/recheck the lease at each admission,
result and submission boundary and revoke/cancel on changed revision or failed
read before work. Hold the shared lock through the boundary: the writer's
exclusive lock means a successfully acknowledged disable cannot be overtaken by
an old allowed boundary. The owner must never block the render thread on a
settings lock; busy/failed reads fail closed and the UI can retry failed writes.

`PreferenceWatch` exposes a Linux inotify descriptor on the already-existing
private directory so a future owner event loop can wake and revoke on settings
or lock identity changes, including watch loss. Ordinary UI read polling does
not count as a mutation. It is not a running daemon; delivery is asynchronous,
so the boundary lease remains mandatory. This does not claim an instantaneous
physical NPU/display kill or trusted launch/capture authority.


## Read-only owner diagnostic feed (inactive)

The optional `owner_diagnostic` RPC field is a bounded **recent reported
review phase**, not current launch, model, frame generation or presentation
authority. Existing `active_appid: null`, unverified NPU and disabled/HOLD
are unchanged. Missing, stale, malformed, wrong-AppID/revision, disabled
or wrong-model reports yield null; preference editing remains independent.

The [owner publisher](../steam-launch-owner/SELECTION-BOUNDARY.md#optional-hold-only-status-publication)
requires the exact issued selection boundary, current launch/source
rechecks and held preference lock. It writes one versioned private
snapshot atomically including exact session, launch epoch, AppID,
preference revision, RIFE 2× enabled preference, boot identity, exact Linux time-namespace NSFS device/inode and monotonic
sample time. Physical NPU, generated-present and runtime-active flags
are always false. No daemon or real owner connection is added.

The Decky reader only reads that file under its settings lock, checking
owner/mode/identity, strict schema v2, same boot and exact time namespace, less than five seconds old
and exact saved preference. It cannot independently know the current
launch epoch, so reports are explicitly historical and unverified current
launch. A file cannot mint authority. RIFE is a portable candidate;
original DualPyr has no qualified Linux model. No CPU/GPU model fallback.

Diagnostic freshness requires the actual `/proc/self/ns/time` descriptor (`NS_GET_NSTYPE` must be `CLONE_NEWTIME`), sampled unchanged around `CLOCK_MONOTONIC`, plus exact monotonic seconds/nanoseconds offset to distinguish recycled namespace identities. Linux exposes the child namespace's offsets in `/proc/self/timens_offsets`; `/proc/self/ns/time_for_children` must match the current namespace before and after the offset read (see [upstream kernel implementation](https://kernel.googlesource.com/pub/scm/linux/kernel/git/liveupdate/linux/+/refs/heads/kexec-next/kernel/time/namespace.c)). Missing or changed namespace or legacy diagnostic schema v1 suppresses the diagnostic; no same-boot-only fallback. Namespace identity is never exposed in the RPC projection. This is a local clock-domain check, not source or hardware attestation.
