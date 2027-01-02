# Owned source pair into native diagnostic transport — inactive

The existing physical private native stream owns both native and supervisor
children, validates the pinned SDK/model, fresh all-NPU compiler report and
per-run profile, RA01 receipt plus SA01 identity, and same-session counter
bracket. Its `_production_streaming_hold()` remains fail-closed. No new
production launch, compositor API or renderer field output is added.

An internal `_Client._exchange_owned(root,pair,current)` accepts an immutable
`_OwnedPair` from a future trusted synchronous GPU/control owner: exact existing
PairKey (generation/pair/frame IDs, native extent and monotonic PTS/deadline),
nonzero source revocation and four owned bytes regions (native BGRA A/B,
normalized LE FP32 RGB NCHW 384x256 A/B), with independently retained expected
SHA256s. The adapter verifies exact fixed lengths/geometry, all four digests,
finite normalized FP32, and original A-to-deadline <=250ms. It never silently
creates a new deadline. `current(pair)` is a trusted bounded reject-only
callback on the exact immutable object, not an authority mint: it is rechecked
before validation/send, throughout bounded duplex/poll/receipt/status, after
independent profile/compiler validation and before returning. It must not
reenter or perform external effects. Full native bytes stay locally owned;
only existing SC01 reduced data goes on the native wire. Metadata-only receipt
and source hashes are returned, never field bytes. No extra inference or CPU/GPU
model fallback. The fixed-reference synthetic comparison cannot mix with this
adapter. On error/stale it cancels/closes private endpoints, drops any newly
recorded result metadata, and the existing exact outer owner must retire both
process groups. This cannot be treated as a successful session.

Digests do not prove that native/reduced pixels are related or truly from a
selected GPU capture, nor establish title or pre-handoff authority. The actual
physical diagnostic launcher remains fixed-synthetic and does not instantiate
this adapter. A trusted source/lease/reservation owner, same-session actual
SDK/compiler/profile/counter evidence and physical timing/precision remain
required. Rust Stage10/12 still uses the neutral-only fixed expected report;
no production FFI bridge is enabled. No field publication before real
qualification/ownership and presentation proof. Neutral real seven-pipe tests
exercise exact source bytes, receipt metadata, malformed digests and FP32,
and stale cutoff during actual private exchange with endpoint cancellation.
The neutral supervisor alone preloads NumPy before any timed pair; no model is
executed in tests. No physical device or GPU capture is run here.
