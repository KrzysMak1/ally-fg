# Fixed neutral child descriptor lifecycle — no Xwayland execution

The [private plan](README.md) is preparation only and has no process/child
ownership token. This separate **test executable** drives the exact patched
wlroots formatter and plan identities without changing the prior plan, its
API, stock source, or any Gamescope/Steam runtime option. It is not a
generic launcher and must not be used with a real server or user FDs.

The fixture creates disposable anonymous socketpairs, notification pipe,
exact sealed anonymous framing with sparse zero placeholder (not real
authorization), owner-held directory/node, and an unrelated inheritable
sentinel FD. The strict mode creates its own private 0700 pathname
listener directory with one 0600 node; it calls the actual public plan
constructor. The separate formatter-only mode first requires rejection
of its unnamed socketpair by that public constructor, then uses the
existing internal neutral formatter. It is **not** pathname or server
qualification. Neither mode creates global/abstract listeners or accesses
any existing socket/credential. The formatter's fixed display/argv/envp
strings are checked without logging their contents.

A local, same-process one-shot flag is spent before checking the exact
held and original seven descriptor identities and flags, all prepared
argument/environment fields, the actual notification pipe read identity,
and a fixed executable FD. A stale/recycled duplicate, changed argv/env
or replay is refused before fork. The only possible successful exec is
the fixture's own current ELF opened through /proc/self/exe, held by FD
and executed with execveat(AT_EMPTY_PATH). The fixed plan argv including
its original argv[0] is retained to test formatting, but **no Xwayland
binary is opened or executed**. The deliberate exec-failure case uses
the non-executable /dev/null FD, not a configurable executable.

The directly forked test child alone redirects stdio to /dev/null,
uses Linux close_range(CLOSE_RANGE_CLOEXEC) then clears CLOEXEC for exactly
LISTEN, AUTH, WAYLAND, WM and NOTIFY. DIRECTORY/NODE, original borrows,
self-executable FD, ambient sentinel and every other descriptor remain
close-on-exec. There is no environment merge, shell or fallback. The
fixed neutral exec checks the entire argv and only WAYLAND_SOCKET env,
enumerates its actual nonstdio FDs and rejects unexpected/missing ones,
checks channel/framing shape without reading authorization payload, and
returns fixed-size device/inode receipts on its neutral WM socket plus
the exact 42 newline notification. The parent compares all five identities
and checks its own original/duplicate OFD and CLOEXEC flags unchanged.
No user pixel or credential content is printed.

Before any fork the standalone single-thread parent explicitly sets
SIGCHLD to SIG_DFL without SA_NOCLDWAIT and verifies that disposition.
This prevents inherited SIG_IGN from auto-reaping an exited child. A
regression actually execs the fixture with SIGCHLD ignored, then requires
normal timeout kill/reap. The sole direct-child reaper opens a pidfd
before any reap, multiplexes
that pidfd with nonblocking readiness/receipt reads under an original
absolute monotonic deadline, and accepts only exact receipt, exact display,
successful child exit and completion strictly before deadline. Timeout
kills the actual held child through pidfd and requires bounded direct
reap. If pidfd acquisition or signalling fails, the only numeric kill
recovery first verifies waitpid(owned_child,WNOHANG)==0 under that exclusive
non-auto-reaping parent. Reaped/ECHILD states never permit a numeric signal.
This is terminal refusal regardless of recovery, no arbitrary PID lookup
or fallback success.
The child never forks or transfers descriptors. The neutral host destroys
the plan and closes original writers only after actual child retirement;
then both receipt streams must reach EOF without extra bytes. The
fixture's own private path is removed only after this cleanup. No
production process group/descendant, real authorization, actual Xlib
transport, server readiness, game ownership, NPU or presentation authority
is established.

## Run

From this fixture directory, with WLR_SOURCE_DIR the exact pristine
wlroots pin (the existing plan test verifies all three source blob IDs):

```sh
WLR_SOURCE_DIR=/path/to/pinned-wlroots \
  python3 -B -m unittest -v test_neutral_spawn test_plan
```

The test compiles the alternate translation unit and fixed test binary
with strict C11 and executes only the neutral child. On a normal
unrestricted non-root Linux runner require the separate actual pathname
constructor/child case, rather than a skip:

```sh
ALLYFG_REQUIRE_PATHNAME_TESTS=1 WLR_SOURCE_DIR=/path/to/pinned-wlroots \
  python3 -B -m unittest -v test_neutral_spawn test_plan
```

Actual hosted Linux `steam-qam` at ally-fg
`425d2fc94f561d3fdd55306afb5c2cc05705452a` passed all **19/19** strict
fixtures (plan 11/11, neutral child 8/8, zero skips) in
[run 53221784703/job 164813922766](https://github.com/KrzysMak1/ally-fg/actions/runs/53221784703/job/164813922766).
The runner exercised the actual private pathname plan and fixed neutral
self-exec child, exact descriptor/receipt checks, failed-exec refusal,
ignored-SIGCHLD timeout retirement and ordinary pidfd timeout/reap. This
is neutral child lifecycle evidence only; no Xwayland executable was
run, no real authorization or private game/client session was verified,
and production remains HOLD.

The restricted development cloud denies fresh pathname AF_UNIX creation
with EPERM; the pathname case explicitly skips there, while actual
formatter-only neutral exec, stale descriptor/argv/env refusal, failed
exec and pidfd timeout/retirement are real tests. A skip is not actual
pathname or real Xwayland qualification. Keep production HOLD until the
prior document's exclusive listener/auth/child/restart/transport
requirements are separately implemented and verified on exact target
hardware/software.
