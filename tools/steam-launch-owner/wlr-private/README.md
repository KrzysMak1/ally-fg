# Private Xwayland argument preparation — HOLD

This is an inactive Linux prerequisite. No production launcher, executable
Xwayland branch, or title authorization is provided. No build script applies it.

Gamescope 7b1e43e0d713808195b561b1544a9c37ad6ad2a0 pins
[wlroots d783533489e1f75d6886c2ab5c5960090ef268f8](https://github.com/swaywm/wlroots/blob/d783533489e1f75d6886c2ab5c5960090ef268f8/xwayland/server.c).
The fixture checks the three Git blob IDs in the
[pinned audit](../XWAYLAND-PRIVATE-INGRESS-HOLD.md). The patch wraps only
xwayland/server.c. With ALLY_WLR_PRIVATE_PLAN_ONLY defined, the entire
stock translation unit is excluded, including global listener creation,
lazy restart, environment override, execvp and display unlink. This mode
intentionally lacks the stock wlroots server symbols and cannot replace
a live Gamescope build. Without that macro the stock implementation remains.
Never fall back to stock when private preparation fails.

The [Arch Xwayland manual](https://man.archlinux.org/man/Xwayland.1.en)
reviewed for xorg-xwayland 26.1.0-1 documents -listenfd and -wm.
The [Xserver manual](https://man.archlinux.org/man/Xserver.1.en)
documents -auth, -displayfd and -nolisten. These are interface references.
No exact installed CachyOS executable, patches, startup, or reload behavior
have been qualified. The fixed absolute argv[0] is a proposal only.

## Scope and lifetime

A trusted, serialized, same-process owner supplies a fresh private_input
with spent=false and quarantined=false, its PID, reserved display number, original stat identities
and seven distinct CLOEXEC borrows. The listener must match the
[existing lease](../PRIVATE-X11-LISTENER.md) including held directory and
socket node, exact procfd-bound pathname, mode and nonblocking stream
listener state. The other roles are an explicit read-only sealed anonymous
authorization file, two connected UNIX streams with both local and peer addresses exactly unnamed for Wayland and WM,
and the write end of the notification pipe. The owner must establish true
socket-to-node provenance and channel pairing before borrowing. Metadata
alone cannot prove this. Do not reconstruct identities from untrusted FDs.

The plan owns only CLOEXEC duplicates. Immediately after each duplication it rechecks the actual held socket/file identity and CLOEXEC; listeners must also retain O_NONBLOCK. Its argv/envp point into the plan.
Exactly one -listenfd and one -auth procfd path are proposed. No ambient
environment, cookie or -core option is copied. The authority check compares
the header of one local hostname/display MIT record with a 16-byte tail.
The fixture uses an anonymous sparse zero placeholder. Neither framing
nor seals prove valid, unique authorization. No live credentials are needed.
Destroy the plan once through its sole pointer before releasing borrows.
An unexpected changed CLOEXEC flag or listener blocking flag is not restored; close only a still-identical duplicate and report failure. On identity mismatch or close failure quarantine the lease. Failed preparation after spending the input sets quarantined=true if cleanup is uncertain. Any spent input is terminal regardless, and the original owner must not treat a failed plan as permission to launch. Never retry a
failed close, reuse a consumed input, pass the plan to a child or unlink
a pathname here. No protection against hostile same-UID races is claimed.

## Source test

From the fork root, set WLR_SOURCE_DIR to an unmodified pinned checkout.
The test patches a temporary copy, verifies the entire macro-OFF stock
source is byte-identical to the pinned original, compiles the alternate
unit with C11 and -Werror and loads only its neutral fixture. No Wayland
SDK or server is needed. The ordinary Linux `steam-qam` CI job fetches
only the three pinned public Git blobs and requires every test to pass
without skips. This does not execute or qualify Xwayland.

Actual hosted Linux `steam-qam` at ally-fg
`2242ecf148f0aef7ed8873b5380da6e3c8b29857` passed all **11/11** strict
private-plan tests without skips in [run 53220969923/job 164811264779](https://github.com/KrzysMak1/ally-fg/actions/runs/53220969923/job/164811264779).
The pinned source fixture verified all three blobs and macro-OFF original
source equivalence, and the runner exercised the real pathname listener
and named Wayland channel rejection alongside the neutral duplicate,
retirement and authority-shape cases. This is source/neutral fixture
qualification, not execution of an Xserver, a valid authorization cookie,
actual Xwayland client/session, private ingress authority or runtime
activation; those remain HOLD.

```sh
export WLR_SOURCE_DIR=/absolute/path/to/pinned-wlroots
test "$(git -C "$WLR_SOURCE_DIR" rev-parse HEAD)" = d783533489e1f75d6886c2ab5c5960090ef268f8
git -C "$WLR_SOURCE_DIR" apply --check "$PWD/tools/steam-launch-owner/wlr-private/wlroots-private-plan.patch"
ALLYFG_REQUIRE_PATHNAME_TESTS=1 python3 -B tools/steam-launch-owner/wlr-private/test_plan.py -v
```

On restricted hosts only, omit the flag to allow an explicit EPERM skip.
The isolated argument test first requires rejection of an unnamed pair by
the public constructor, then calls the internal formatter directly.
It does not qualify the pathname listener. Neutral regressions inject an
unexpected fresh duplicate inode, changed CLOEXEC and changed shared
listener blocking state, and a named local endpoint paired with an actual
unnamed peer. They check rejection/cleanup without real Xwayland. The
real listener and named local endpoint negative test require a normal
non-root Linux runner allowing AF_UNIX bind and listen.

## Before any future activation

Keep HOLD until the strict test passes and a separate reviewed owner can
pin the executable and verify the actual Xserver's no-extra-listeners
behavior, no global locks, procfd reopening, authorization denial on
missing/invalid/changed credentials and reset, no host-based exception,
and matching isolated client transport for XWM and the game. Ordinary
DISPLAY cannot address title-x11.sock. Require explicit child-only FD
allowlisting, no inherited environment fallback, authenticated readiness,
direct child/descendant supervision, revocation and complete retirement
before cleanup. A future implementation must use a separate private entry
point. This patch deliberately has no runtime activation switch.
