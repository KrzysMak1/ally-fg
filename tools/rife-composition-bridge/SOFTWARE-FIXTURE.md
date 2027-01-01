# Receipt-to-software-render fixture (neutral only)

This **standalone test** is deliberately separate from the discard-only
`Bridge` and does not change it, its production-inactive interfaces or any
Gamescope, Steam or presentation path. It creates a private CPU Vulkan instance,
accepts exactly one synthetic A/B pair on the Stage10 producer thread and uses
the real Rust neutral control library, Python/native neutral fixture subprocesses
and receipt validation (RS01/RA01/SA01). The model/report/profile and field hashes
are the fixture contract, not vendor evidence. No trained model, NPU inference,
actual GPU, game capture or output surface is used.

The callback checks the entire independently retained pair key and domain/
capture identity, deadline, neutral evidence, all four packed flow lanes
(1,-2,3,-4) and mask 0.25, and each original synthetic BGRA byte despite mutation
of all four producer buffers after offer. It calls the actual external Rust
recorder ABI inside the synchronous verified consume callback; no borrowed span
escapes. The exact live ticket is separately queried and correlated before use.
The command belongs exclusively to this test. Only a successful outer consume
AND independently current pair permit the single software submit; a second
consume is rejected. The target is caller-owned BGRA8 UNORM GENERAL storage
with raw transfer readback. With an independent double-precision bilinear
backward-gather oracle for the 41x23 patterned frames, all 943 pixels must have
opaque alpha and RGB byte error <=2; the oracle must differ materially from a
zero-flow blend. No pixel output is persisted.

The separate `--revoke` case invalidates current authority **inside** the real
recorder callback after an actual successful recording. Outer consume rejects,
submit count remains zero, command is reset without submission and the exact
outstanding ticket is retired. Success instead waits for its actual fence,
reads and validates the CPU target, resets the command and retires the ticket.
Both cases destroy the empty recorder and owned neutral session before the
caller destroys its Vulkan objects. Assertions are mandatory; a failed check
terminates the isolated test process rather than authorizing further work.
This synthetic one-thread decision is not an atomic presentation guarantee,
does not claim host timing, and does not add a renderer submission API to the
discard-only bridge.

## Run with already built trusted local libraries

Use two explicitly opt-in release builds: `tools/rife-ffi` with its documented
neutral-test feature, and `tools/rife-external-ffi` with `neutral-test`. Their
headers and exact source revisions must correspond to this checkout; older
artifacts with the pre-complete-PairKey ABI are not compatible. Select only a
trusted local lavapipe ICD manifest, set both driver-selection variables
consistently if the loader requires its legacy variable, and have Vulkan
validation/synchronization layers, Vulkan headers/loader, OpenSSL, Python/NumPy
and glslang/SPIRV-Tools installed. The fixture refuses any non-CPU physical
device. Do not select an arbitrary untrusted shared library or ICD.

From repository root, with `NEUTRAL_LIBRARY` an absolute path and
`EXTERNAL_LIB_DIR` its separately trusted renderer ABI library directory:

```sh
export VK_DRIVER_FILES=/trusted/local/lvp_icd.json
export VK_ICD_FILENAMES="$VK_DRIVER_FILES"
export VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation
export VK_LAYER_ENABLES=VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT
work=$(mktemp -d)
glslangValidator -V --target-env vulkan1.3 tools/rife-renderer/rife_compose.comp -o "$work/rife.spv"
spirv-val --target-env vulkan1.3 "$work/rife.spv"
g++ -std=c++23 -fno-exceptions -ffast-math -Wall -Wextra -Werror -pedantic \
    tools/rife-composition-bridge/test_software.cpp \
    -L "$EXTERNAL_LIB_DIR" -Wl,-rpath,"$EXTERNAL_LIB_DIR" \
    -lally_rife_external_ffi -lvulkan -ldl -lcrypto -pthread -o "$work/fixture"
timeout 20 "$work/fixture" "$NEUTRAL_LIBRARY" "$work/rife.spv" --success
timeout 20 "$work/fixture" "$NEUTRAL_LIBRARY" "$work/rife.spv" --revoke
```

Actual software success prints one submit, 943 checked pixels and
`hardware_verified=false`; revocation prints zero submits and zero checked
pixels. Any nonzero exit, assertion or validation error is a test failure.
Physical NPU, production game ownership and presentation remain HOLD.
