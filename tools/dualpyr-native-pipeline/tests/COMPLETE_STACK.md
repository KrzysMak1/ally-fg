# Test-only complete AF02 / Wayland stack

Build the real `tools/linux-present/.build/receive` with its documented
Wayland development tools, and generate the validated original SPIR-V via
`tools/vulkan-shaders/compile_shaders.py`. Supply both explicit paths:

```sh
ALLY_SPV_DIR=/trusted/validated-spv \
ALLY_RECEIVE_BIN="$(pwd)/tools/linux-present/.build/receive" \
cargo test --locked --release \
  --manifest-path tools/dualpyr-native-pipeline/Cargo.toml \
  --test complete_stack -- --ignored --test-threads=1 --nocapture
```

These tests do not use the production worker command. The only model
responses are from the existing explicit test-only AFGP mock. The actual
native Vulkan downscale and midpoint compositor, Rust controller AF02
serializer, FIFO and C Wayland receiver are exercised. The private Python
peer sets an inherited socket pair as the receiver's Wayland connection;
it never connects to a real desktop.

- Known asymmetric colors: three real AF01 frames, two generated
  midpoints. Verify analytic colors (real exact, generated within one
  byte), every typed wire header, exact PTS, generation and pair IDs.
- Real Python AF01 fixture: three real and two generated records; verify
  the original fixture pixels independently and all emitted XRGB
  buffer CRCs against actual SHM received by the private peer.
- Failure: a malformed worker response ends the producer after one real
  frame, worker is reaped, actual FIFO closes, receiver rejects the
  partial record batch and exits nonzero. No completion summary.
- Direct smoke: the producer and receiver run concurrently; allow late
  receiver drops and require each submitted SHM CRC to be an ordered
  subset of actual produced records, including the final real frame.
  Require actual EOF, producer success and all submitted callbacks and
  mock presentation feedback.

The deterministic pixel/protocol cases place a strictly bounded in-memory
barrier (maximum 5 × (64 + 9216) = 46,400 bytes) between software rendering
and paced reception, then transmit the exact unmodified bytes over the
receiver's actual FIFO. No raw image files are created. The direct cases
do not have this barrier. The private peer checks configure/ack, alternation
of two SHM buffers, immutability until release, frame callbacks, mock
presentation feedback and receiver exit status; it returns only CRCs and
status metadata. These CRCs are diagnostic integrity checks, not security
hashes.

During cloud verification initial direct software-rendered attempts
observed only 3 of 5 known-color and 2 of 5 fixture commits before
receiver teardown, consistent with its late-drop policy during software
shader startup. The later direct smoke explicitly accounted for all five
produced records: 4 submitted and 1 reported late. Those observations motivated the separate buffered
parity test and are **not** FPS, NPU-inference, physical presentation,
VRR, latency or hardware performance results. Actual XDNA execution and
the real Ally session still require authorized device validation.
