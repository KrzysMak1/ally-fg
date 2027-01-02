# Distinct opt-in actual Xwayland AXB1/AXO1 refusal-only startup

The exact official Xwayland 26.1.0 release archive SHA256
`3ae08c201dd7fcdb6bb4f34a9dda502431b3b4159fa5f7ddc5dd78af43445850`
can be prepared in a fresh disposable source tree with:

```sh
python3 -B tools/steam-launch-owner/xserver-private/prepare_observation_source.py --source /absolute/fresh/xwayland-26.1.0
```

Preparation verifies six exact stock source preimage SHA256s, applies
the earlier exact guarded accept refusal and the separate startup patch,
checks complete macro-OFF C source equality for all three modified C
translation units, copies the existing AXB1/provider sources into os/,
and builds an exact extracted strict C11 raw/parsed argument-guard
fixture. The Meson option `-Dally_private_observation=true` is separate
and defaults false. The ordinary stock qualification must continue to
use the unmodified stock release tree/binary; this diagnostic profile
is never a replacement Xwayland for a title or a user system.

The fixed diagnostic binary admits solely the explicit rootful argv
(in order; except the stock early `-version` exit):

```
:42 -listenfd 201 -displayfd 204 -auth /proc/self/fd/203 -nolisten tcp -noreset -shm -geometry 640x480 -ally-private-observation-only
```

Before stock ProcessCommandLine/OsInit/CreateWellKnownSockets, the
guard rejects every different argument vector. After parsing, it
requires explicit option, NoListenAll, exactly one fixed inherited
listener and no WM/initfd; subsequent server generations reject before
ResetWellKnownSockets. Thus no fallback to global listeners or WM
client bypass is introduced. The exact caller-supplied private
pathname socket remains open in slot 201. DISPLAY must be absent
(the verified stock short textual Xtrans port route). After successful
stock Xtrans reopen and before actual listener SetNotifyFd, AXB1
child bootstrap must accept exact sealed metadata/control/listener
roles 200/201/202. Failure terminates this diagnostic binary; no
positive source or client authorization is granted. The original
stock guarded accepted-client hook is refusal-only and always closes
the original accepted transport (or retains ambiguous ownership in
quarantine); it never reaches stock authentication or allocation.

The parent needs a separately reviewed explicit fixed-role exec
handoff, retaining child PID/birth/pidfd and exact private listener,
sealed synthetic auth slot203, display readiness writer slot204,
and the actual AXO1 receiver. The source preparation and guard
fixture are not an execution of Xwayland. Runtime qualification of
the separately built diagnostic binary must observe an actual
accepted neutral connection, deliver its AXO1 duplicate with kernel
sender credentials, then refuse the stock original; no payload,
actual game, source lease, model, frame generation or presentation.
The independent stock qualification of correct/wrong/missing cookie
behavior remains separate; refusal-only diagnostic cannot prove
auth acceptance. No production startup or installation is added.
