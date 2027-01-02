# Explicit disposable Xwayland refusal-only provider qualification — HOLD

This fixture is separate from the successful stock `headless_runtime.py`
qualification. It requires the separately built exact pinned Xwayland 26.1.0
with the explicit observation-only source profile and the exact fixed startup
flag. It does not install a server, use an existing display, run a game or
permit client admission. A neutral source/run result is not production proof.

The normal-user parent starts only private headless pixman Weston in a fresh
0700 runtime directory, creates one nonblocking 0600 pathname X11 listener,
and snapshots the independent listener and control socket inode/device.
The parent builds the exact 64-byte sealed AXB1 record and supplies only five
explicit FD roles to a direct child Python exec trampoline. The trampoline
rejects unexpected inherited FDs/environment, maps them to 200–204 (metadata,
listener, control sender, synthetic read-only auth, readiness writer), checks
no other descriptors remain besides stdio, then execs the exact trusted
Xwayland executable with the source profile's fixed argv. There is no fork
between the retained direct child and server exec, no DISPLAY or host auth.
The parent independently retains PID/start/pidfd and checks the actual `/proc`
executable and exact display receipt/readiness/listener inventory. No child
stderr, private pathname, cookie or raw Setup response is printed.

A separate neutral Python client is a direct child of the same parent. The
parent registers the exact retained client pidfd using the existing ALS1
socketpair seam, enabling only a neutral candidate (AppID 42 is fixture-only,
not Steam). Its private client-control packet provides the exact 48-byte
synthetic *correct* cookie Setup request. The actual unmodified
`ObservationReceiver` requires the retained server's live pidfd/birth, exact
kernel credentials, AXO1 sequence 1 and one received duplicate, and
corroborates the original live direct-child parent chain at depth zero. No
source/current-holder/exclusive-title flag may be true. The receiver closes
its duplicate; only then does the test client require EOF or connection reset
without any Setup response byte, and exact zero exit. This is observed
transport refusal by the always-refuse hook, not a positive auth decision or
proof of real game identity. No ACK is sent on the observation channel.

The exact listener inventory is rechecked, no second observation is accepted,
and the parent closes its receiver channel to retire any retained queue
rights. Group cleanup uses the existing exclusive direct child/pidfd owner;
only owned temporary directory/artifacts are removed. A missing observation,
wrong credentials/lineage, unexpected Setup response, child exit, timeout,
extra listener or malformed startup is HOLD/nonzero. This is deliberately
not a real title-transport admission path or NPU test.

Neutral tests (no pathname listener, compositor or real Xserver):

```sh
python3 -B -m unittest discover -s tools/steam-launch-owner/xserver-private -p test_provider_runtime.py -v
```

Three tests verify exact actual sealed AXB1 bytes, the fixed direct exec ABI
with a neutral compiled C child (including unexpected inherited FD refusal),
and actual retained direct-child ALS1 registration/cleanup. They do not prove
the pinned Xserver's callback or private pathname runtime. A separate hosted
qualification command requires an actual separately built/pinned observation
binary and disposable account/container:

```sh
python3 -B tools/steam-launch-owner/xserver-private/provider_runtime.py \
  --disposable-hosted-only --xwayland /trusted/build/hw/xwayland/Xwayland \
  --weston /usr/bin/weston
```

Run the stock qualification separately against its own unmodified build.
The optional provider build must never replace it. Actual hosted provider
qualification has not yet been observed by this fixture's local review.
