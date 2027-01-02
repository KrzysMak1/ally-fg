# AXO1 received accepted-client observations — inactive / HOLD-only

`accepted_observation.py` is the standalone local control receiver for the
neutral C AXO1 observation sender. Nothing in this repository instantiates
it for an actual game or Xserver. It cannot admit an X client, determine
which process currently holds the stream, authenticate exclusive title
ownership, create a source lease, run a model or authorize presentation.
There is no response or positive acknowledgement on the observation channel.

## Trusted explicit owner setup

The caller must independently retain the exact normal-user sender process
birth `(PID,start_ticks)` and actual live pidfd from its own trusted process
lifetime. No numeric PID fallback or executable/path inference is used.
Instantiate `ObservationReceiver` only on the exact original `LaunchOwner`
thread, with its exact current `Candidate`, a caller-owned connected private
AF_UNIX SOCK_SEQPACKET socketpair endpoint and retained sender pidfd/birth.
The candidate and sender are fixed for the receiver lifetime: a new launch,
revision or sender requires a new separately authorized receiver/session.

Before the sender can write a packet, the caller must enable `SO_PASSCRED`
on the receiver endpoint and keep `SO_PASSPIDFD=0`. Both local/peer addresses
must remain exactly unnamed, the receiver endpoint connected with CLOEXEC,
and its socket inode and connection-time peer credentials unchanged. An
unavailable PASSPIDFD option is a HOLD, not a bypass. The receiver neither
repairs nor sets socket options or file flags, and `recvmsg` is per-call
nonblocking. The C sender's endpoint setup, including its nonblocking and
CLOEXEC requirements, is the separate trusted caller's responsibility.

The socketpair creator's `SO_PEERCRED` does **not** identify the process
sending the observation after inheritance. The receiver instead checks the
kernel `SCM_CREDENTIALS` on **every** accepted message against the exact
retained trusted sender PID and normal same-account UID/GID. Sender pidfd
liveness, birth, stat PPid, UID/GID (all four), PID/user namespace and task
stat observations are rechecked before and after the operation. Distinct
simultaneously retained live task PIDs with ambiguous dev/ino observations
are rejected; same-task aliases do not prove unique FD/open-file-description
identity. The independently retained registration child/peer and exact
candidate stay current. Wrong-owner calls cannot consume data or change
receiver/owner state. The trust boundary is the serialized local owner and
trusted sender, not authentication against hostile same-UID/privileged code
or arbitrary FD-table changes. This receiver by itself does not prove that
the sender is an actual correctly configured Xserver or that the stream
was accepted on any exact private listener.

## Exact AXO1 diagnostic protocol

One connected SOCK_SEQPACKET message consists of exactly 16 bytes:

| Offset | Value |
|---|---|
| 0..3 | ASCII `AXO1` |
| 4..5 | little-endian uint16 version 1 |
| 6..7 | little-endian uint16 reserved 0 |
| 8..15 | little-endian uint64 nonzero sequence |

Sequence begins at 1, increments by exactly one, never wraps or replays.
The kernel-delivered ancillary set must contain one SCM_CREDENTIALS and
one SCM_RIGHTS with exactly one FD; sender does not construct credential
ancillary. Any malformed/unknown/extra/truncated visible ancillary record,
wrong credential, sequence gap or replay, unknown/stale sender, wrong
candidate, channel or protocol failure is sticky terminal HOLD. Incoming
FDs are acquired with `MSG_CMSG_CLOEXEC`; the receiver does not repair FD
flags. The bounded ancillary buffer accounts for Linux's maximum 253 rights
plus credential and unexpected SCM_PIDFD. All complete kernel-delivered
FD numbers from rights (including an unexpected SCM_PIDFD) are collected
before validation and closed once, even on duplicate/invalid/truncated
metadata; undelivered rights truncated by the kernel are kernel-closed.
Unexpected SCM_PIDFD is never valid. As always this does not protect
against arbitrary hostile descriptor substitution or process failure/OOM.

The exact received duplicate must be a connected AF_UNIX SOCK_STREAM.
It is wrapped temporarily without duplicating again; no client bytes are
read/written and no socket options are changed. Only then is the existing
read-only [original-client lineage diagnostic](ORIGINAL-CLIENT-LINEAGE.md)
called with the exact still-current candidate. The temporary duplicate and
all returned descriptors are closed before a metadata-only result is
returned. A valid observation with negative lineage consumes its sequence
but can keep the receiver live; it does not grant anything. A positive
lineage observation is merely corroboration of the original connection-time
peer's live parent chain. It is not proof of the current socket holder,
original creation ancestry, listener provenance, source ownership or
exclusive game isolation. The receiver accepts no output that carries any
such authority. All result source/current-holder/exclusive-title flags
stay false. `no_observation` means a nonblocking would-block, not a reply.
The checked 250ms monotonic budget is fail-closed, not a hard syscall bound.

The channel and independently retained sender pidfd remain **caller-owned**.
The receiver never closes them or mutates `LaunchOwner` even on failure.
On terminal HOLD the exact caller must stop the receiver and close/retire
its own channel to discard any queued kernel rights that were never received
by this helper. The receiver closes every descriptor that it acquired via
`recvmsg`, not unreceived kernel queue entries or caller FDs. Future owner
integration must implement this retirement and bind the actual accepted
listener and compositor source independently; no production wiring exists.

## Neutral tests

```sh
python3 -B -m unittest discover -s tools/steam-launch-owner -p test_accepted_observation.py -v
```

Tests use actual local kernel socketpairs, sender/launch subprocesses and
pidfds, original client streams and SCM_RIGHTS. They check exact sequential
observations, no source authority or payload consumption, sender fork with
inherited endpoint and mismatched message credentials, sender exit, stale
candidate, wrong owner, missing/extra up to 253 rights and actual ancillary
truncation, unexpected kernel SCM_PIDFD cleanup, wire version/reserved and
sequence failures, unrelated original peer HOLD and later valid observation,
unchanged caller state/FDs and the explicit strict channel setup. No game,
Xserver, runtime activation, GPU, NPU or physical device is involved.
