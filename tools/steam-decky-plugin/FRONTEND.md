# Ally-FG Quick Access panel (Decky source candidate)

This frontend defines a real Decky plugin `content` panel rather than a
custom Gamescope overlay or a separate desktop app. In compatible Steam
Gaming Mode / Big Picture with Decky Loader, open the right-hand Quick
Access Menu, select the Decky plug tab, then **Ally-FG**. It is intentionally
not installed here, not a patch to stock Valve UI, and does not add a
new stock Steam Performance tab. Actual CachyOS/Steam/Decky UI rendering
and session integration are still to be verified on the user's target.

## Official interfaces and platform boundary

* [SteamDeckHomebrew official plugin template at b75c4e9](https://github.com/SteamDeckHomebrew/decky-plugin-template/tree/b75c4e98065dd05e8edf29b38c5b8766bdf1687d)
  uses `definePlugin`, a React `content` view, `@decky/api.callable`
  local Python RPCs, `PanelSection` and `PanelSectionRow`, `@decky/rollup`
  build and `plugin.json` API version 1. This panel uses this public
  Decky developer API, not private loader internals or remote debugging.
* [Decky UI source at 2e6689e, SteamUIStore](https://github.com/SteamDeckHomebrew/decky-frontend-lib/blob/2e6689eb6696f44aca31995263c25209e30e2e85/src/globals/stores/steamuistore/index.ts)
  declares `MainRunningAppID`, `MainRunningApp`, `RunningApps` and
  `IsAnyAppRunning`. Its [global types](https://github.com/SteamDeckHomebrew/decky-frontend-lib/blob/2e6689eb6696f44aca31995263c25209e30e2e85/src/globals/index.ts)
  expose `window.SteamUIStore`; [SteamAppOverview / EAppType](https://github.com/SteamDeckHomebrew/decky-frontend-lib/blob/2e6689eb6696f44aca31995263c25209e30e2e85/src/globals/steam-client/App.ts)
  documents numeric AppID, display name, exact `Game` app type 1.
  The [ToggleField](https://github.com/SteamDeckHomebrew/decky-frontend-lib/blob/2e6689eb6696f44aca31995263c25209e30e2e85/src/components/ToggleField.ts)
  and [DropdownItem](https://github.com/SteamDeckHomebrew/decky-frontend-lib/blob/2e6689eb6696f44aca31995263c25209e30e2e85/src/components/Dropdown.tsx)
  are native-style Steam UI components. `Router` is the same SteamUIStore
  wrapper in current official source, not a separate reliable running game
  source; this panel intentionally does not fall back to it, a current
  library route, window title, PID guess or first running app.
* [CachyOS Handheld Edition](https://wiki.cachyos.org/installation/installation_handheld/)
  documents SteamOS-like Gaming Mode switching on handheld devices including
  ROG Ally; [CachyOS gaming guide](https://wiki.cachyos.org/configuration/gaming/)
  documents the Gamescope session. This is the intended environment, not
  evidence that Decky or this plugin is preinstalled/officially supported.
  [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) targets
  Steam Deck primarily; Steam client internal UI and Decky compatibility
  can change. If absent or incompatible, no panel access or activation is
  implied. No attempt is made to modify/install the host in this source.

## Per-game preference, not process authority

The panel reads the exact current Steam **main running game** only when all
supported getters agree: `IsAnyAppRunning()` true, valid unsigned nonzero
numeric `MainRunningAppID`, matching `MainRunningApp.appid`, exact game
app type and unique matching entry in `RunningApps`. It rechecks the ID
at the end. Any unavailable/ambiguous/transitional context fails closed;
no non-Steam shortcut, tool or hand-entered AppID is authorized. The master
preference remains a global kill switch (not global desktop/game capture).
The per-game toggle and model selection are disabled without exact game
context. Model selection RIFE / DualPyr and multiplier 2× are configuration
policy only. Nothing here changes Windows behavior or runs a model.

The Steam UI AppID is just a settings key. Actual backend capture must be
bound independently to the trusted Gamescope selected launched game
AppID/window/surface/epoch and valid launch/revocation identity, mandatory
real XDNA NPU proof, verified pipeline and current state. The UI cannot
launch/attach to a PID, claim ownership of a selected source or authorize
capture by presenting an AppID. Master and per-game preferences are
necessary but not sufficient. There is no FFI, external web request,
command execution, persistent process injection or display/session change
from the frontend itself.

## Local Decky RPC contract (inactive v1)

All requests go through official `callable` to the companion non-root
Decky `main.py` settings backend, not a public HTTP server. The agreed RPCs
are `get_status(settings_appid|null)`, `set_game(appid, enabled, 2, model)`
and `set_master(enabled, expected_appid|null)`. Each returns the same
status object:

```
{
  settings_appid: number | null, active_appid: null,
  master_enabled: boolean, app_enabled: boolean,
  multiplier: 2, model: 'rife' | 'dualpyr',
  npu_status: 'unverified' | 'unavailable',
  runtime_status: 'disabled' | 'hold',
  reason: 'no_selected_game' | 'disabled_by_master' |
          'disabled_for_game' | 'backend_not_verified'
}
```

The companion backend persists **preferences only**; not connected to a
verified runtime. This version refuses any response claiming a verified
NPU, active AppID, `ready` or `active`, unexpected profile/multiplier,
incorrect AppID or inconsistent state/reason. The panel separately labels
saved preferences and `FG: HOLD — inactive` / disabled. Requests are
serialized, the Steam context is checked before/after each RPC, and a
late result after AppID change/unmount is discarded. No optimistic
config/activation state. On backend failure controls disable and status
is explicitly not verified. The poll runs only while the panel component
is mounted, and stops on unmount. If no exact Steam context, the master
preference may still be changed but game-specific controls cannot change
an unverified target. A future real runtime status is a new, independently
reviewed protocol revision; this panel never synthesizes it.

## Neutral build and verification

Use Node and pnpm 9 (official template uses pnpm 9; this repository pins
9.15.9) in an isolated checkout. The lockfile uses pinned official Decky
API/UI/Rollup dependencies. Nothing here installs Decky or the plugin on
a real system. `plugin.json` intentionally contains no root or debug flag.

```
cd tools/steam-decky-plugin
corepack pnpm@9.15.9 install --frozen-lockfile --ignore-scripts
corepack pnpm@9.15.9 typecheck
corepack pnpm@9.15.9 test
corepack pnpm@9.15.9 build
corepack pnpm@9.15.9 test:startup
```

Neutral tests check exact Steam context, stale/malformed responses,
unsupported model/multiplier, no selected game, configured-but-HOLD and
rejection of false active/hardware status. Build generates `dist/index.js`
for the actual Decky loader plugin; generated outputs/dependencies are
not tracked. The explicit `test:startup` smoke reads the actual trusted
Rollup output in a neutral Node VM (mock Decky API2 and API1 connection,
Steam context, React hooks/JSX and UI globals; no real client or network).
It checks default export/startup, registration of exactly three RPCs,
read-only mount and default disabled state, exact per-game preference
writes and stale game-change refusal, missing loader/false-active
response, historical owner report expiry and late unmount reply cleanup.
The VM is a controlled fixture, not a security sandbox or real React/Decky
compatibility proof. This test must run after build; it never loads
untrusted artifacts or touches the installed Steam UI.
The backend and frontend are reviewed together before local
installation/use. No actual Steam client, physical device, NPU inference
or generated frame is tested by this build.


Optional owner diagnostics are parsed independently of preferences, with
bounded age, review phases and explicit false hardware/generated-present/
active flags. Malformed or stale reports are hidden; the view labels them
as historical and not verified current launch, and counts RPC latency
against expiry. Model preference labels distinguish portable RIFE from
original DualPyr with no qualified Linux model.
