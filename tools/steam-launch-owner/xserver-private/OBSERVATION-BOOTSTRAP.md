# Explicit AXB1 private observation bootstrap — source-only HOLD

This standalone helper and **neutral self-exec fixture** bind the existing
optional AXO1 provider to an explicit child initialization. No Xwayland
binary is linked or run. The trusted parent supplies the listener stamp
from an independently verified private lease, not an arbitrary discovered
FD or path. It creates a new unnamed nonblocking CLOEXEC channel itself,
sets PASSCRED/clears PASSPIDFD on the receiver, and creates a 64-byte sealed
anonymous memfd with exact 0600 mode. The returned three FDs belong to that
caller; listener ownership is unchanged. The parent must independently
retain the actual child pidfd/birth and initialize the AXO1 receiver.

Fixed inherited bootstrap subset: FD 200 metadata, 201 listener, 202 sender.
No environment or arbitrary FD discovery. Canonical little-endian AXB1
record: magic/version/reserved (0..7), UID/GID/creator PID/reserved (8..23),
listener epoch (24..31), listener dev/ino (32..47), sender dev/ino (48..63).
The child requires exact extent, owner/mode, anonymous regular file and all
four seals, normal same account, direct original creator parent, exact
socket stamps and kernel creator credentials. It accepts only an explicit
reopened listener equal to slot 201. Only child-local descriptor CLOEXEC
flags are restored, no shared OFD status flags changed. Calls are one-shot;
failed/partial init requires child retirement, not retry. The actual provider
then independently validates listener shape, creator pidfd and control flags.
Seals bind bytes, not authentication: trusted independent parent ownership,
child executable and uninterrupted FD handoff are necessary assumptions.

The fixture alone forks and self-execs its test binary with empty environment,
`close_range(...CLOEXEC)` and three fixed dup3 slots, checks the exact inherited
FD set including a sentinel, validates metadata and invokes the actual
provider. It revokes without accepting any client. Restricted cloud mode
simulates only listener pathname/listening shape; all other kernel FD/seal,
creator credentials, pidfd and real self-exec operations are actual. Strict
mode requires a real pathname listener; rc77 indicates unavailable environment.

```sh
cc -std=c11 -Wall -Wextra -Werror -pedantic test_observation_bootstrap.c -o /tmp/axb-test
for f in ok unsealed badsealed wrongfd reopen; do /tmp/axb-test neutral "$f"; done
/tmp/axb-test strict ok
```

This is NOT the complete Xwayland role allowlist or executable startup. Actual
child must separately preserve/pin auth, Wayland/WM, notification and other
reviewed roles, with no extras; parent needs real listener lease and child
supervision, exact Xtrans reopen and config validation **before** SetNotifyFd,
resolve WM/initfd/auth/reset bypasses, and prove current title/holder/source.
No actual source hook invokes this helper. The neutral fixture checks the
reopen FD argument only, not real Xtrans. No title/current-holder/FG authority.
