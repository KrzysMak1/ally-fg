# Rootless Xwayland window↔Wayland association prerequisite — HOLD

The successful stock headless Xwayland 26.1.0 fixture is **rootful**.
Its actual private synthetic-auth transport is useful, but it does not
prove one distinct compositor surface per X11 window. No existing game,
desktop, Wayland server or user X11 session is used here.

## Exact source route and why stock Weston is not the external host

Reviewed official Weston 16.0.93 source archive:
https://gitlab.freedesktop.org/wayland/weston/-/archive/16.0.93/weston-16.0.93.tar.gz
SHA256 `38a5307390d4981064da2f865e886f177739df079fd2cb068f8a12fc36407e66`.
The actual previous hosted package was weston16.0.93-1.

- `xwayland/launcher.c` SHA256
  `4257bd7669ed28c6a341f0fac7e1c51db260860d37a179fa3a65d1d6cdda39a3`:
  stock module creates its own canonical pathname and abstract listeners
  and chooses a display; no external private listener-only owner.
- `frontend/xwayland.c` SHA256
  `93efde92e0d57aca5e3d23472d950b5c26f9dbe6b2c5be03933853340d53a50f`:
  creates separate Wayland and WM socketpairs, child display pipe, passes
  both listener FDs, inherits ambient environment, spawns own Xwayland
  with rootless/WM roles, makes the exact own wl_client. No explicit
  synthetic auth in that stock launch argv. This is not a suitable
  launcher for the isolated private listener/auth contract.
- `xwayland/window-manager.c` SHA256
  `a322c0aa076751a01234083a1aebbeff06935b007639d022ff7fd67d38e62dd2`:
  weston_wm_create uses own WM socket, selects SubstructureRedirect,
  manually redirects subwindows, creates xwayland_shell_v1 global and
  only then claims WM_S0. bind_xwayland_shell rejects any wl_client
  other than the exact own Xwayland server. The independently started
  stock Weston used by rootful fixture does not establish this relationship
  for our external Xwayland. Do not start the stock global launcher as a
  workaround.

Pinned Xwayland release (same exact official archive SHA as stock test):
`hw/xwayland/xwayland.c` SHA256
`39957b7d09ac850c80c42d14f38cba983bb9b7c1ab9e876d6f5bfaa22d0099d5`,
`hw/xwayland/xwayland-screen.c` SHA256
`4e8992ebf25ecd4b151162aa7fdc9fdefef9bf0d548580fad0c3a762a0596685`,
`hw/xwayland/xwayland-window.c` SHA256
`e797790036ecc0bf5eb1d67545a3de68d8e8dbf790cfc103d7eefb8c358ed9be`,
`os/connection.c` SHA256
`5672fabc575a9c5091cd0fb34bf45848a3059499d326194adc257ff871ea358f`.

Actual rootless `-wm FD` invokes AddClientOnOpenFD for that exact
trusted private WM connection, which intentionally sets TRANS_NOXAUTH.
That role must never be exposed to an application client or substituted
for ordinary listener authentication. With wm_fd specified, ordinary
listen_on_fds is deferred until the WM_S0 selection owner event; the
owner must establish manual CompositeRedirectSubwindows and root
SubstructureRedirect, and process MapRequest for each synthetic client.
Do not pass -initfd, which is a separate startup route. The normal
one-private-listener short display fallback and explicit synthetic
auth stay as in the passing stock fixture. Rootless ensure_surface_for_window
requires RedirectDrawManual; rootful only associates the root. Xwayland
binds xwayland_shell_v1 only in rootless mode. It increments the per-server
association serial, sends WL_SURFACE_SERIAL X11 ClientMessage and sets
the same full 64-bit serial on the Wayland role and commits the surface.
Without this shell, it sends recyclable numeric WL_SURFACE_ID instead.
The role/tag/surface association is broken on retirement.

A future **real synthetic rootless** test needs a dedicated minimal
reviewed compositor or explicit custom libweston/wlroots owner with
exact private Wayland socketpair (WAYLAND_SOCKET fixed child role only),
a real wl_compositor/wl_shm and required output/buffer lifecycle,
the private shell global below, an independent trusted WM socketpair,
one private pathname listener, synthetic auth and readiness pipe, all
inherited through exact direct child ownership. The owner must service
Wayland roundtrips concurrently with XWM setup, then claim WM_S0 last,
verify listener registration and ordinary auth, and independently map
two actual synthetic X11 resource windows through XWM requests. Verify
the two actual server-origin full serial messages and two committed
Wayland surface associations, lifetimes/revocation on unmap/destroy;
not merely two mock serials. Neither Weston stock launch nor our
neutral wire fixture below implements this entire compositor yet.

## Pinned Gamescope gap

Gamescope `7b1e43e0d713808195b561b1544a9c37ad6ad2a0`
`src/steamcompmgr.cpp` SHA256
`932b0d2250f84c06940ac6c795fab4b270a6de421cababa0d4d7a38a7a865e03`
and `src/wlserver.cpp` SHA256
`490115da94abab8aa7c1cf6849e1a8b60bd86db90d7f8dc15857eab49aacd944`:
stock WM already manually redirects subwindows, selects root events
and queries XRes PID, but handle_client_message accepts only legacy
WL_SURFACE_ID, then set_wl_id resolves a numeric object on the stock
Xwayland wl_client and queues pending associations. No full serial
shell path, no proof of original server-generated X11 message, no
title authority. Official xwayland-shell-v1 explicitly addresses the
legacy recycled-object-ID race. A future alternative source seam should
expose the global only to the independently retained exact Xwayland
wl_client/launch epoch, associate full committed serials with actual
live X window resources and exact compositor surface lifetime/epoch,
require server-origin events (reject synthetic SendEvent flag), not
accept arbitrary ClientMessage/metadata, and invalidate on source,
focus, holder, epoch or resource retirement. The serial is not a
secret/authenticator, and XRes original PID is not a current-holder or
exclusive-title assertion. Weston reference WM's pairing path is useful
mechanics, not a title grant. Stock selection/rendering remains untouched.
Do not advertise the serial global without handling the matching X11
path: Xwayland stops using the legacy WL_SURFACE_ID when this global
is bound.

## Actual neutral Wayland wire prerequisite

The exact official Wayland protocols 1.38 xwayland-shell-v1 XML is:
https://gitlab.freedesktop.org/wayland/wayland-protocols/-/raw/1.38/staging/xwayland-shell/xwayland-shell-v1.xml
SHA256 `a6589c3205d1f424cbd2708c1507daf143db2d355dcd931f6f79986c0dc205b6`.

With that exact local XML file and trusted libwayland development tools:

```sh
bash tools/steam-launch-owner/xserver-private/test-xwayland-shell-wire.sh /absolute/path/xwayland-shell-v1.xml
```

Actual private libwayland C11 fixture uses unnamed socketpairs only,
explicit retained trusted wl_client and a different foreign client.
It exercises two distinct real wl_surface roles, full 64-bit monotonic
serials pending until their separate commits (including reverse commit
order), survival of committed association after role object destroy,
retirement on surface destroy, stale serial rejection, zero serial,
duplicate serial, duplicate role and foreign hidden-global guessed-bind
rejection with actual protocol error codes. Five isolated scenarios
passed locally against the installed libwayland runtime/generated exact
protocol. It is an intentionally minimal neutral wire server with no
X11/WM, no buffer rendering/presentation, no current-holder/title
authority, no actual Xwayland rootless runtime. No user system or
stock code changes.
