# Optional pinned Gamescope serial association — source integration HOLD

Do not expose xwayland_shell_v1 in the current stock Gamescope. There is
no independent verified private Xwayland wl_client issuer in its current
`gamescope_xwayland_server_t` construction: this is the stock wlroots
launcher. Making the global visible to that client would make Xwayland
stop sending the legacy WL_SURFACE_ID immediately; stock Gamescope
recognizes only WL_SURFACE_ID and would no longer associate the window
with its normal surface. A macro flag alone cannot establish trust.

The exact pinned stock source also has a specific legacy identity hazard:
`wlserver_new_surface` iterates the *global* pending_surfaces list and
pairs on numeric wl_id only, without originating wl_client comparison.
Immediate `set_wl_id` does resolve on the exact Xwayland wl_client,
but delayed object arrival can collide with another client's object
namespace. The setter also switches existing associations and drains
pending buffer commits; calling it from an unverified serial observer
would affect stock rendering and capture. This audit is not proof of
an exploit, and default stock behavior is untouched. No legacy association
is accepted as game/source authority.

## Exact required ownership/commit seam

Only an explicitly armed independently verified private Xwayland owner
may create its own optional shell global. Its global filter and bind
implementation both check the one retained exact wl_client, owner
generation/epoch and current owner identity; a guessed global ID from
a foreign client is refused. No stock or ambient client is an issuer.
No global is installed by this patch.

Pinned wlroots submodule d783533489e1f75d6886c2ab5c5960090ef268f8:
`include/wlr/types/wlr_compositor.h` SHA256
`02b89e40725849031cdde61186e7bd1fd81458498b26610a6d270e72813d1dbd`
and `types/wlr_compositor.c` SHA256
`5bca185e78b6ec3137f563f00bbd2238dab4fa3ea1f8f22796a374354e23d668`
separate client_commit from actually applied commit. A state may be cached
before application; a single mutable pending serial attached to a surface
would associate the wrong earlier cached commit. The correct future
adapter needs one `wlr_surface_synced` state per assigned role/surface,
initialized with explicit consuming `move_state` (not the default memcpy
which leaves the pending value intact). Store serial separately after its
specific applied commit so subsequent zero/new state does not erase the
association. Role assignment must remain one-shot for the wl_surface:
wlr_surface_set_role permits the same role after its prior object is
destroyed, whereas xwayland-shell-v1 forbids assigning its role a second
time; keep lifetime state independent of role-object presence. The protocol
says destruction of the role object does not remove an existing
association, while pinned wlroots role-resource destruction unmaps and
clears that role object. This mismatch requires explicit design of
surface-lifetime ownership (e.g. lifetime addon plus independent protocol
role object); never accidentally free the committed record or leave a
dangling role callback when that object disappears.

Source destroy path emits surface destroy then requires every listener
and synced object removed before freeing the surface. The actual owner
must disconnect one-shot role/global/client listeners and call
wlr_surface_synced_finish before this assertion boundary; retain no raw
resource beyond destruction. Cached state is not current state.
Use exact server-origin WL_SURFACE_SERIAL (full 64 bits, reject synthetic
SendEvent flag, check current actual X window resource and its epoch) and
the exact same retained wl_client's committed surface serial. Either
arrival order is allowed, but only one current pair may be joined;
duplicate/replay/conflicting or stale identity is terminal for that
diagnostic epoch. Revoke on surface/client/window/owner retirement, focus
or lease change, unknown current state. Do not feed pending or replaced
associations to stock wlserver_x11_surface_info_set_wlr or model/capture.
The X11 and Wayland event values are observations, not current holder/title
credentials or presentation permission.

## Actual source-mapped cached-state regression

```sh
python3 -B tools/steam-launch-owner/xserver-private/verify_gamescope_serial_prerequisites.py \
  --gamescope /absolute/exact/gamescope-7b1e43e0d \
  --wlroots /absolute/exact/wlroots-d783533
```

The verifier requires exact SHA256 of both Gamescope and both wlroots source
files, checks concrete delayed legacy lookup and cached-state application/
destroy ordering, and compiles the **actual extracted wlroots**
surface_synced_move_state function in a strict neutral C11 harness.
The default memcpy concretely replays a pending full64 serial into a
second cached state. A consuming custom move correctly associates only
when the particular cached state is applied, leaves earlier or later
empty commits unassociated, and keeps previously committed association
separately. This verifies the actual move helper mechanism only; there
is no real wlroots surface/global or actual Xwayland/WM in the fixture.
The independently reviewed private shell protocol wire test is separate.
Full source integration, actual source issuer, actual rootless two-window
correlation, current holder/title authority and production capture remain
HOLD. No stock Gamescope/Wayland code change or default activation.
