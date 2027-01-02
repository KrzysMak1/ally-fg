# Private synchronous reduced-only diagnostic adapter

The exact GPU-pair lease already owns two full native GPU textures locally
and separately copies two immutable 1,179,648-byte reduced FP32 banks.
This standalone C++ typed adapter uses only the reduced callback spans and
the exact detached local lease token; it is not a new Gamescope overlay,
C ABI, Rust FFI, process launch, model, renderer or public API. The existing
full-native RIFE interfaces remain unchanged and cannot accept a texture-only
pair as equivalent.

Coordinated reduced-only diagnostic contract:

* Independent trusted local diagnostic session generation and expiry.
  PairKey generation is that session generation (not the lease generation),
  pair is the lease serial, first/second are exact A/B commit IDs, dimensions
  are the exact retained common extent, a/b_pts are acquired-ready
  CLOCK_MONOTONIC stamps (diagnostic only, not display PTS), deadline is the
  original exact oldest A +250ms diagnostic deadline. It may not be rewritten
  or exceed session expiry.
* Full local lease identity remains alongside the PairKey: generation/serial/
  deadline, both exact slot indices, ticket/stock sequence and selected
  app/window/commit/ready/focus/connector/extent/refresh stamps. All are
  value-only; the producer does not invent a native hash or give native
  textures to the sink.
* Independent OpenSSL EVP SHA256 of each exact immutable reduced bank.
  The future Rust diagnostic controller must copy and independently rehash
  its owned reduced arrays, with no native BGRA bytes or fake native hashes.
  No model/report/field digest or verified receipt may be minted here.
* Synchronous sink returns an exact identity/hash echo and confirms only
  that reduced diagnostic consumption/discard is completed. This is not an
  asynchronous NPU-job admission or actual inference proof. The adapter
  requires a separate trusted exact current callback and monotonic clock,
  checks them before claim/hash/sink/after, rejects late/replayed/
  reentrant/concurrent work and cancellation. The lease's exact packed
  serial CAS and final owner current/deadline recheck remain mandatory.
  The external owner must explicitly revoke the actual lease on fault or
  closure, stop work and join every caller before deleting the owner.
  No callback may retain spans beyond return.

**Do not attach an asynchronous inference or renderer to this adapter.**
The existing synchronous lease retires A once the callback accepts and the
owner confirms current; later interpolation would then be missing a retained
native texture. A future separate GPU-backed asynchronous lease must keep
both native textures until exact result receipt and actual renderer GPU
retirement/cancellation, including explicit worker terminal acknowledgment.
The actual trusted source/renderer contract and NPU gates remain HOLD.

Strict neutral standalone test, no Rust runtime dependency or stock device:

```sh
g++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic \
    -pthread tools/rife-ffi/control/test_composite_reduced_handoff.cpp -lcrypto -o /tmp/reduced-handoff
timeout 15 /tmp/reduced-handoff
```

Actual neutral result PASS with OpenSSL 3.5.10: exact independently known
SHA256 of all-zero and all-1.0 FP32 banks, exact independent-session/key/
lease mapping, stale replay, altered hash and session echo, false discard,
current mutation, expiry before/after, reentrant refusal and concurrent
revocation during callback (actual lease remains borrowed until callback
returns; tentative success refused). No actual NPU/model/Steam/GPU output or
cross-language transport has been run or authorized.
