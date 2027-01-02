# Private direct-child PLAN_ONLY composition (inactive)
This prerequisite combines the exact alternate wlroots plan with the reviewed
private wl_client owner. It does **not** create an Xwayland, authorize a game,
advertise xwayland-shell, select WM_S0 or touch stock startup. Macro-off
wlroots and the existing plan remain byte-identical.

The separate trusted, serialized, normal-user launch owner provides the six
original role descriptors and exact expected identities, and an isolated
Wayland display with bounded nonblocking callbacks. WAYLAND must be absent
(-1 and zero identity). The adapter alone creates the private socketpair and
server wl_client, fills only that role into a copy of the input, then invokes
the pinned seven-role plan. The caller's input is not modified or owned by
the adapter. The one-shot borrowed launch view is checked against the exact
role identities, flags, private listener path, and generated argv/env and
expires on bind or revoke. C caller storage is trusted, not an adversarial
capability boundary.

After independently proving direct child exec, the launcher supplies exact
unreaped child PID/start ticks/pidfd. The adapter verifies its immutable
plan, closes only plan-owned duplicates, then binds the actual child's
inherited Wayland role with the independent private owner. The original
child-end WM and notification writer aliases must be closed by their own
owner. The borrowed notification reader must be the exact pipe identity,
nonblocking and CLOEXEC. The readiness check pumps the actual private
Wayland event loop and flushes clients, checking the same live bound child
before/after dispatch; accepts exactly 42 newline followed by EOF within one
absolute monotonic deadline (max five seconds). Extra/partial bytes, no
EOF, wrong pipe or child exit fail closed. Receipt is only display
notification, never WM_S0 proof, rootless readiness, X11 authentication,
surface association, source authority or a present permit.

Revocation is terminal and honors the reviewed private wl_client owner's
quarantine on reused server descriptor; no unsafe wl_display teardown
while quarantined. The caller owns direct child cleanup and its independent
pidfd, notification reader and other original roles. No signals or reaping
occur in this adapter. A production integration would need separate exact
WM socket ownership, WM_S0 selection + manual redirect and rootless serial
lifecycle with proven actual private Xwayland process, none implemented here.

The neutral self-exec fixture uses only its own executable and the exact
plan's fixed argv/roles (no actual Xwayland). It verifies actual surviving
FD allowlist, actual libwayland sync request before notification, direct
child pidfd and role binding, exactly split receipt+EOF, extra/short receipt,
no receipt, wrong birth and retained writer preventing EOF. It tests strict
pathname listener separately. Restricted cloud may skip that case with
exit77; formatter-only deliberately first rejects the unnamed listener
under the real strict plan, then invokes the existing neutral format
helper. This never grants a strict plan qualification. The test-only
formatter bypass is not compiled into the strict adapter.

Run with exact pinned WLR_SOURCE_DIR and pkg-config wayland-client/server:
`python3 -B -m unittest discover -s tools/steam-launch-owner/wlr-private -p test_private_direct_child_plan.py -v`.
Hosted strict use ALLYFG_REQUIRE_PATHNAME_TESTS=1 (skip must be failure).
