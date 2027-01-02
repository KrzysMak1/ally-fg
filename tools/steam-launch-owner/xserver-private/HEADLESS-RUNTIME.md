# Explicit hosted stock Xwayland runtime qualification — unverified

The independent manual or exact runtime-path main-push workflow
`.github/workflows/xwayland-headless-qualification.yml` builds exactly the
official Xwayland 26.1.0 release archive (SHA256
`3ae08c201dd7fcdb6bb4f34a9dda502431b3b4159fa5f7ddc5dd78af43445850`).
It validates the bounded archive structure and does not permit Meson
dependency downloads. The disposable Arch container supplies current
distribution build prerequisites (not a pinned entire distribution image).
The release source is pinned; dependencies and Weston are version-reported
rather than reproducibly pinned. Software build, no glamor/DRI3/GLX,
no installation on a user system. Exact upstream requirements are Wayland
>=1.26.0, wayland-protocols >=1.38 and xproto >=7.0.31. If package availability,
source compilation or headless backend selection fails, the workflow fails
rather than substitutes a different Xwayland or renderer.

A fixed separate normal-user account runs the freshly built executable
(no stock server patch), a private Weston headless pixman compositor with
kiosk shell, and a fresh 0700 runtime directory. The environment is built
from scratch. Only a fixed private pathname X11 listener (0600), one
synthetic sealed/read-only auth memfd and a readiness pipe are inherited
into Xwayland. Rootful mode uses `-shm -geometry 640x480` and avoids the WM
connection; `-listenfd` sets upstream `NoListenAll`, preventing the stock
global listener creation and display lock, and `ListenOnOpenFD(..., FALSE)`
does not set Xtrans NOXAUTH. DISPLAY remains absent; the upstream Xtrans reopen path uses the
short logical display port, not a global listener. No user's DISPLAY, WAYLAND_DISPLAY,
XAUTHORITY, game, input device or physical GPU is accessed.

Requires exact `42\n` readiness with pipe EOF, live child pidfd and group,
then actual correct/wrong/missing-cookie X11 Setup exchanges with complete
bounded protocol framing and per-message kernel response credentials from
the retained Xwayland child. Connection-time SO_PEERCRED would name the
listener creator and is not substituted. No cookie contents or reply bytes
are printed. Wrong or missing cookie success is recorded as SUCCESS and
fails this qualification; transport errors are HOLD, not proof of denial.
The pinned upstream `ClientAuthorized` retains its InvalidHost fallback,
so the negative tests are empirical requirements, not assumptions. A correct
cookie does not exclude other same-cookie clients or prove title authority.

Four process-local FD/socket table snapshots (readiness and after each
exchange) require exactly the one private pathname listening socket inode,
no abstract/extra Unix listening socket, no TCP listening socket among those
Xwayland FDs, and live retained server/compositor. Snapshot evidence does
not prove absence of transient or delegated listeners between samples.
Cleanup signals both directly retained, separately owned process groups
before leader reap, bounded waits, then removes only the owned temporary
directory. It closes the exact owned pidfd even if direct-child ownership
is lost, without numeric signaling after ECHILD. Partial auth/pipe setup is
scoped for cleanup even when later allocation fails. Fixed readiness stages
and numeric exit/wait status are reported, never process stderr, auth bytes,
private pathnames or payloads. No claim is made about escaped descendants; the hosted job's
disposable container supplies further containment.

The workflow is manually dispatchable and automatically runs only for exact
workflow/runtime/bootstrap/Setup-code paths on main. It may yield HOLD/failure if the actual
headless stack is unsupported or stock auth fallback accepts an invalid
credential. No production Xserver observation provider, Gamescope, Steam,
actual game/source authority, NPU or frame-generation activation is involved.

Local command for **neutral bootstrap only**:
```sh
python3 -B -m unittest discover -s tools/steam-launch-owner/xserver-private -p test_headless_runtime.py -v
```
Seven tests check exact private listener table acceptance/rejection, IPv4/IPv6
table semantics, real neutral direct-child/pidfd lifecycle and readiness pipe
framing, executable metadata refusal, ECHILD no-signal pidfd cleanup, partial and complete
FD allocation failure cleanup, and fixed numeric child exit diagnostics. This is not a real Xwayland run:
the current cloud has no installed Xwayland/Weston/Xvfb and private pathname
socket bind was denied. Real hosted compilation and authentication outcomes
remain HOLD until the manual workflow actually runs.

## Hosted dispatch diagnosis after Setup HOLD

The first actual stock build/run that reached readiness successfully
reported CORRECT, WRONG and NONE as HOLD. An exact displayfd receipt
alone is insufficient: pinned `dix/main.c` sends NotifyParentProcess
immediately before InputThreadInit and Dispatch, and `ListenOnOpenFD`
may return early if the Xtrans reopen fails. Pinned rootful InitOutput
calls listen_on_fds without a WM/initfd; successful ListenOnOpenFD calls
SetNotifyFd for the accepted transport. The stock Linux ospoll backend
uses epoll. A read-only diagnostic now reports the bounded Setup phase
(header/body read deadline, EOF, credential/ancillary rejection, framing,
or complete) without response bytes or cookie data. For HOLD, while the
test connection is still open, it also samples whether the retained
server's listener FD is registered for epoll-read (exact current numeric
FD plus the kernel fdinfo row's inode and superblock device, not numeric slot
alone), whether the caller's
borrowed listening socket is readable (possible backlog), and count of
the server-owned connected AF_UNIX stream FDs whose kernel pathname
matches this exact private listener. These are point-in-time diagnostics,
not proof of a particular accepted socket, auth rejection, or event-loop
liveness. A missing epoll entry points toward the Xtrans reopen/registration
gate; readable backlog without a server-side connection points toward
accept/dispatch; a server-side connection but no header points toward
client dispatch/Setup processing. No observation changes the required
SUCCESS/FAILED/FAILED outcome, and no HOLD is reclassified as FAILED.
Four added neutral tests check real SCM_CREDENTIALS and header timeout,
actual neutral child epoll fdinfo/backlog-readable sampling, strict complete
identity parsing and the real stale-slot regression (epoll retains A while
its numeric FD is reused for B). No pathname listener is opened.

### Exact stock Xtrans reopen correction

Hosted run 53229840131 confirmed baseline epoll-read=no and all three
Setup attempts header-read-deadline, backlog-readable=yes and no connected
private server socket. The official Xtrans 1.6.0 release archive at
https://xorg.freedesktop.org/archive/individual/lib/xtrans-1.6.0.tar.xz
has SHA256 `faafea166bf2451a173d9d593352940ec6404145c5d1da5c213423ce4d359e92`;
its `Xtranssock.c` SHA256 is
`bc444f17ac712460c2bdabaae1aab4b5ee48ac5e2d29b72716af7e4d76b9fa6a`.
The actual hosted Arch package was xtrans 1.6.0-1. On Linux without
SOCK_MAXADDRLEN, exact SocketReopen rejects a port string exceeding 14
bytes including NUL. The previous long private absolute DISPLAY value
therefore caused stock Xwayland ListenOnOpenFD to select an unusable
port and return before SetNotifyFd. Removing DISPLAY from the already
isolated environment triggers stock short textual `:42` fallback.
The exact unchanged listener FD is still inherited: SocketReopen
constructs metadata, assigns the passed FD and sets LOCAL|NOUNLINK,
not NOXAUTH. No standard/global listener is created, and no global
path is needed. The private pathname, explicit synthetic auth and
all original listener inventory / response validation remain unchanged.

The strict workflow now verifies the installed exact Xtranssock.c
digest and compiles its exact SocketReopen and is_numeric bodies under
the Linux branch in a small neutral function-only fixture: the former
long port refuses, the short port retains the original real socket
inode and descriptor flags, no NOXAUTH, no bind or display. Minimal
declarations are test-only, not a full Xtrans server. This is source
regression evidence; actual correct/wrong/missing auth outcomes are
still unknown until the new hosted run. No stock auth fallback is changed.
