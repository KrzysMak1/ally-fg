# Explicit per-game launch candidate (inactive)

QAM selects saved preferences, not a game process or a compositor source.
This standalone control-owner prototype supplies a more concrete **launch
candidate**. It is not wired into Steam, Gamescope, the Decky frontend,
Stage10, any real model, or renderer. It neither claims physical NPU
qualification nor enables frame generation. No game is launched by tests.

## Optional future setup (not installed)

An owner-controlled compositor process would host `LaunchOwner` on a
private pathname Unix socket. The dedicated parent directory must already
exist, be owned by the account, and have exact permissions 0700. The socket
must be newly bound, owned and 0600; no stale socket is automatically
removed. Example of a **future per-game opt-in** Steam launch-options value
with that exact game's numeric AppID, after the owner integration exists:

```text
/usr/bin/python3 /absolute/trusted/ally-fg/tools/steam-launch-owner/launch_owner.py --socket /run/user/1000/allyfg-private-v1/lease.sock --appid 123456 -- %command%
```

Substitute your actual private runtime path (including UID), actual trusted
script path, and the particular game's AppID. Do not put this in global
Steam options, use a UI-selected ID, insert `$SteamAppId`, or infer an ID
from a window, environment, process name, or current focus. The example is
not a working production integration; the current branch has no compositor
endpoint installer. The wrapper starts only the exact command argv after
`--` with no shell, records the actual direct child (not its executable or
command-line contents), and waits for the child's exit. If the private
endpoint is unavailable, the ordinary command continues and the candidate
is unavailable. There is no process-group or game-stop interception;
Steam/Proton descendant ownership and stop signal behavior need explicit
future integration. A wrapper whose direct command exits or is reparented
cannot supply an enduring game lease even if descendants keep running.

## Control owner contract

`LaunchOwner` is single-owner control-thread state, **not render-thread**
code. It is bound to the exact original process and thread lifetime:
PID, Python and native thread IDs, retained Thread object and a private
thread-local token must all still match before reading/mutating the lease,
accepting a socket, changing master or closing/unlinking the endpoint.
Numeric identifier reuse, a replacement Python thread or inherited
fork child does not inherit authority. A wrong-owner registration does
not consume its caller's socket. The original owner must revoke/close
before leaving its thread; abandonment is HOLD, not permission for a
new thread to reclaim resources or an existing endpoint. This is a
trusted local serialization guard, not authentication of arbitrary Python
code. It binds a pathname SOCK_SEQPACKET endpoint in a held directory FD;
no network access, no abstract/global endpoint. The wire is one 16-byte
little-endian `ALS1`, version 1, exact configured AppID and direct child PID
with exactly one SCM_RIGHTS pidfd. The wrapper opens the pidfd for its own
unreaped child; the receiver obtains kernel SO_PEERCRED and SO_PEERPIDFD
for the connection, requires same UID and visible PID namespace, verifies
both pidfds' kernel fdinfo Pid, checks actual `/proc/<child>/status` PID,
PPid and all four UIDs, reads the kernel start-time field from the direct
child stat record, and checks both pidfds remain live across those lookups.
Malformed/truncated messages, extra FDs, ordinary FD, stale/reused numeric
PID, non-child, previously registered PID/start-time identity (including
previously superseded launches), and wrong AppID format are refused.
SO_PEERPIDFD is required (Linux 6.5+ UAPI on target x86-64); no numeric
fallback is used. A pending socket is bounded to one message and at most
two seconds on the control owner; one current lease plus a single candidate
connection are retained, and listener backlog is bounded. An existing lease
is not revoked by an invalid candidate. A valid new registration closes the
old one immediately, including a same-AppID new direct child.

The owner assigns its own random nonzero process-session identifier and
monotonically increasing registration epoch, with a bounded 4096-entry birth-identity replay set;
exhaustion requires a new owner session after revoking the old one. It never trusts an epoch from
the launcher. `current_launch()` checks the direct child and peer pidfds
and the exact connected socket (EOF, unexpected packet or hangup revoke).
`set_master(False)` clears candidate permission independently of UI context;
`set_master(True)` requires fresh explicit owner action, and a changed
revision means previously issued `Candidate` cannot become current again.
The live launch identity remains observable while master is disabled so a
fresh same-game preference snapshot can be used after re-enable. Closing
owner drops the lease and removes only its owned exact socket inode. Any
failure/exhaustion is HOLD; no guessed app or desktop-wide fallback.

This is a trusted **same-account** interface, not authentication against
malicious software already running as that account. The launcher path,
ancestors, explicit AppID configuration, owner and proc visibility are
trusted. A user process can misconfigure an AppID or run an unrelated
child; a pidfd establishes process lifetime, not Steam app identity or
ownership of any client surface. An inherited socket holder cannot extend
the candidate past the original peer pidfd lifetime. No arbitrary proc
scan or executable/environment inspection is performed. No proof of a
full descendant tree or physical compositor is claimed. A separate inactive
[original client lineage diagnostic](ORIGINAL-CLIENT-LINEAGE.md) can
corroborate a socket-specific original peer's bounded live `/proc` parent
chain; it supplies no current-holder, exclusive-title or source authority.

## Integration still required

The actual compositor control owner must combine the live registration
with an independently verified launched-title/source lease and exact
focused/main live stock and commit AppIDs, window/surface/geometry/display
epochs, SDR/base-layer restrictions in `steam_game_selection.hpp`.
`Launch{steam_session,launch_epoch,app_id}` alone is only one proposed input;
**never** set `launch_ownership_verified` or mint `source_lease` from this
socket/PID/AppID alone. Steam UI `active_appid` remains null until proof.
Read the actual per-AppID preference snapshot from the independent backend
for this current launch, not from UI-selected context. Propagate each
launch switch/exit, preference revision, master revoke and source loss to
`clear_launch`/`disable_master`/`invalidate`, revoke prior capture stamps
and cancel Stage10 before any next use. Poll exact current launch and
preference at every admission/submission/result boundary, including after
any asynchronous work; do not cache a candidate as proof. Cross-process
master change requires actual control notification and serialized boundary
checks, not a promise of instantaneous cancellation. The current seam is
not a production source-ownership or model/display authority.

## Neutral tests

```sh
python3 -B -m unittest discover -s tools/steam-launch-owner -v
```

Actual private Unix seqpacket socketpairs exercise the same accepted-socket
handler, SCM_RIGHTS, peer and child pidfds, exact child parent validation,
same-app relaunch, switch, exit, EOF, master revoke/re-enable, malformed
packet/FD, duplicate and superseded launch replay, and ordinary wrapper argv/exit when
endpoint is unavailable. Two additional tests use real private pathname
listener and wrapper protocol, including pre-existing socket/directory
refusal. Those pathname tests explicitly skip only when the environment
prohibits creation with EPERM (the cloud runner currently does); real
pathname acceptance remains untested there. On a target or unrestricted
neutral CI these must pass, not skip. No Steam account, game, model or
physical NPU is used.
