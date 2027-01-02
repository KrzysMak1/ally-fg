# Scoped synchronous reduced-only C++ / Rust diagnostic ABI

`rs01-controller`'s **explicit** `reduced-cabi-test` feature adds a borrowed
function-pointer ABI for the existing `CompositeReducedHandoff` adapter and
`ReducedDiagnosticController`. It has no C constructor/handle, dynamic
production library exports, executable launcher, worker creation, native
BGRA data/hash, GPU texture handle, result fields, renderer or display PTS.
The ordinary controller and all existing `ally_rife_neutral_*` API versions
remain unchanged. Default Rust build has the bridge module disabled.

The trusted Rust outer owner must already independently admit the *exact*
private reduced diagnostic controller and own its process lifetimes. It lends
a one-use context and the exact `ExchangeV1` function pointer only within
`with_reduced_bridge`. A trusted C++ call invokes it synchronously on the
same originating control thread and process. No pointer/function context
may survive that scope; no reentrancy, async job or arbitrary handle is
supported. Foreign-thread calls cannot consume the scope. Exact session
generation and expiry are supplied independently by that owner. The two
arrays are copied into Rust-owned immutable bounded storage, their SHA256
and normalized LE FP32 lanes independently checked, then the existing
controller validates current/continuity, original deadline, SC01/RS01/RA01/
SA01 and independent profile callback. The profile callback receives only
the exact owned lease, never wire-supplied report/profile hashes or paths.
An exact model/report/profile/field digest is validated internally, not
exposed as source/presentation or hardware authority.

The same-process little-endian 64-bit V1 C ABI (`composite_reduced_cabi.h`)
uses explicit uint64/uint32 fields, static size/offset/alignment assertions,
version=1, exact identity size=328, reserved zero, two exact 1,179,648-byte
arrays, ack size=336. Key timestamps are diagnostic acquired-ready times;
original deadline remains oldest A.ready+250ms and cannot exceed the trusted
session expiry. Input identity, both arrays, output ack and opaque bridge
must occupy valid disjoint memory; numerical range/size/alignment/overflow
checks cannot authenticate arbitrary memory. The opaque current context is
never dereferenced in Rust; it can contain the supplied identity (as the C++
adapter does) and its callback must not modify the declared input/output. C and Rust callers are trusted
to provide live valid pointers and stable immutable data. Current callback
must be bounded, thread-safe, reject-only (exact 1 means current), not retain
identity pointers, not reenter, not throw/unwind. It can be invoked from the
existing joined transport threads and is checked before/after copy, throughout
transport and after profile/discard. The callback's supplied context must
remain valid until exchange returns. No lock is held during callbacks.

Only exact identity echo and `consumed_and_discarded=1` are returned after
successful synchronous field discard. A failure, panic, stale token, wrong
metadata/hash/profile, malformed pointers or late deadline leaves caller
output untouched. C callbacks must not unwind. A trapped Rust panic (even
one with a panicking destructor) is terminal; its caught payload is deliberately
forgotten rather than unwound/dropped across the ABI, including nested cancel
and outer invoke panic. The outer owner still retires exact processes. The
borrowed Rust scope also requires the final C++
claim/owner acceptance; if C++ rejects even after a Rust success, the exact
controller is canceled, not reused. The outer owner still retires all its
actual children and revokes actual GPU leases on failure. `Consumed` means
only neutral diagnostic transport/field cleanup, never async job admission
or physical NPU/Steam/GPU/presentation proof.

## Explicit neutral cross-language fixture

This standalone C++ shared fixture, linked from the actual adapter, constructs
synthetic reduced-only banks and metadata (no GPU image or model). The Rust
test opens the explicitly provided regular local fixture file without following
symlinks, verifies an independently supplied exact SHA256 before loading via
its held FD and again after load, keeps that FD alive through `dlclose`, and
invokes the fixed fixture symbol. The source/build is trusted and stable; it
is not an arbitrary/untrusted plugin loader or hostile same-UID mutation proof.
The actual Rust outer test owns the existing neutral private seven pipes
and fresh synthetic report file, validates a separately pinned neutral
profile digest, and checks each scope result/cleanup. It runs 16 cases:
positive exact current/ack, tentative post-ack revocation, same-scope replay,
foreign-thread refusal followed by original owner acceptance, invalid version,
reduced SHA, session generation, length, mismatched independent profile,
current loss, overlapping input/output, misalignment, null callback,
ordinary Rust profile panic, a Rust profile panic payload with panicking Drop,
and outer Rust scope panic after exact neutral transport. No C unwind is allowed.

```sh
g++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic \
  -pthread -shared -fPIC tools/rife-ffi/control/test_composite_reduced_cabi.cpp \
  -lcrypto -o /tmp/ally-reduced-cabi-fixture.so
export ALLY_REDUCED_CABI_FIXTURE=/tmp/ally-reduced-cabi-fixture.so
export ALLY_REDUCED_CABI_SHA256=$(sha256sum "$ALLY_REDUCED_CABI_FIXTURE" | cut -d' ' -f1)
# Set ALLY_TEST_PYTHON to the trusted neutral fixture interpreter with NumPy.
cargo test --locked --release --features reduced-cabi-test \
  --manifest-path tools/rs01-controller/Cargo.toml \
  tests::actual_reduced_cabi::actual_cpp_reduced_cabi_neutral_scope -- --exact
```

**HOLD:** no real GPU texture is retained by this ABI and no fields reach
composition. A future separate asynchronous GPU owner must maintain exact
A/B native textures across worker-terminal and real renderer retirement, and
independently prove physical NPU model/device/SDK/receipt and backend timing.
Do not connect this synchronous consumed-discard acknowledgment to an async
worker-pending or stock presentation path.
