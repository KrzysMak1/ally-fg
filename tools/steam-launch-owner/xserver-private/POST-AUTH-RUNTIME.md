# Explicit isolated AXP1 post-stock-auth runtime probe — HOLD

This distinct hosted-only fixture expects a separately built, exact pinned
Xwayland 26.1.0 [AXB2 post-auth diagnostic](POST-AUTH-STARTUP.md). Do not
substitute stock or the separate always-refuse AXB1/AXO1 binary. No existing
user display, game, compositor, system change or production activation.

A normal-user single-thread parent starts headless pixman Weston with its
own fresh private 0700 runtime directory. It verifies private Wayland socket
readiness, creates its own 0600 nonblocking pathname X11 listener and exact
listener/control stamps, and constructs the separately sealed fixed 64-byte
AXB2 record. It passes only five FD roles to the direct-child exec trampoline:
200 metadata, 201 listener, 202 control sender, 203 synthetic sealed read-only
auth, 204 readiness writer. The exact environment and descriptor inventory
are checked before exec with the dedicated `-ally-post-auth-observation-only`
flag. No ambient DISPLAY, XAUTHORITY or WAYLAND_SOCKET. The parent checks
retained server PID, birth, pidfd, actual executable pathname, display42
receipt and private listener inventory. The executable itself must come from
the separate trusted source-pinned diagnostic build; path/mode checks are not
an independent executable publisher signature.

Each of four separate retained synthetic direct children receives only its
one private control channel and a fixed synthetic Setup request. The order
is correct, wrong, missing, correct cookie. The client must read an actual
complete stock X11 Setup response with the existing bounded response parser
and kernel sender credentials. A success creates one mapped root child
resource and performs own-resource XRes PID/base query, retaining the
connection and process until the parent has verified the observation. Wrong
and missing cookie must return actual stock Setup FAILED, not timeout, EOF
or a diagnostic denial. No user cookie/path is read and no credential or raw
X11 response is logged.

The parent receives exactly two AXP1 records, sequences 1 and 2, listener
epoch 1 and accept serials 1 and 4. Every record is the exact fixed 88-byte
little-endian format with zero reserved fields, kernel SCM_CREDENTIALS from
the actual retained server (same PID/birth/executable and current channel
stamp), and no received FDs. Unexpected/malformed ancillary is terminal;
all installed SCM_RIGHTS or SCM_PIDFD descriptors are closed once, including
on truncated/malformed records. It compares original peer PID/UID/GID and
pidfs task inode/device to the independently retained live synthetic child
pidfd, verifies client index against its actual Setup base/mask and its XRes
base/PID, and checks the accepted socket inode/device exists once in the
owned live server's descriptor table. This is a point-in-time descriptor
observation, not a proof of all open-file-description holders. Neither
numeric XRes PID, inode identity nor this historical AXP1 record grants
current-holder, exclusive-title, source or capture authority.

The receiver checks bounded absence of a second packet both while each
child is live and after its explicit release/zero exit. The two failed
stock cookie cases must emit no AXP1 record; the final correct client must
still succeed and emit sequence 2 / serial 4, preventing a dead receiver or
stopped observation endpoint from masking the absence tests. Success children
destroy their actual window and perform a roundtrip before exit. Parent
rechecks listener, compositor/server liveness, received descriptor ownership
and bounded child cleanup. No ACK on the metadata channel or intercepted
application socket data; only explicit synthetic control messages.

## Neutral tests and explicit hosted invocation

```sh
python3 -B -m unittest discover -s tools/steam-launch-owner/xserver-private \
  -p test_post_auth_runtime.py -v
python3 -B tools/steam-launch-owner/xserver-private/post_auth_runtime.py \
  --disposable-hosted-only \
  --xwayland /trusted/post-auth-build/hw/xwayland/Xwayland \
  --weston /usr/bin/weston
```

Five neutral tests use explicit anonymous socketpairs, synthetic fixed
metadata, actual direct-child sender credentials/birth/pidfd and socket
identity, and a tiny neutral C exec target. Wrong/extra FD/environment,
malformed/incorrect sender or unwanted rights and resource/peer mismatch
refuse. No actual display, Xserver, game or NPU is executed by neutral tests.
Actual hosted distinct-binary auth/observation qualification remains HOLD
until that separate workflow runs successfully. Stock and refusal-only
qualification remain independent. No Xserver source or auth changes here.
