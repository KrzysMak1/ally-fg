"""Pack external, already computed NPU RIFE tensors for Vulkan upload (no inference)."""
from array import array
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile

MODEL_WIDTH, MODEL_HEIGHT = 384, 256
PIXELS = MODEL_WIDTH * MODEL_HEIGHT
FLOW_BYTES, MASK_BYTES = PIXELS * 16, PIXELS * 4
# Far beyond the model grid; reject corrupt extreme values instead of risking
# nonfinite arithmetic when offsets are converted to native pixel coordinates.
FLOW_LIMIT = 1_000_000.0


def floats_le(blob):
    values = array("f")
    if values.itemsize != 4:
        raise ValueError("Host float32 array support required")
    values.frombytes(blob)
    if sys.byteorder != "little":
        values.byteswap()
    return values


def pack_fields(flow_nchw: bytes, mask_nchw: bytes) -> tuple[bytes, bytes]:
    """[1,4,256,384] + [1,1,256,384] LE float32 -> RGBA32F + R32F.

    The caller must enforce genuine model/NPU provenance and correct tensor
    dtype/shape before converting to raw bytes; length checks alone cannot do so.
    """
    if len(flow_nchw) != FLOW_BYTES or len(mask_nchw) != MASK_BYTES:
        raise ValueError(f"Expected {FLOW_BYTES} flow and {MASK_BYTES} mask bytes")
    flow = floats_le(flow_nchw)
    mask = floats_le(mask_nchw)
    if any(not math.isfinite(x) or abs(x) > FLOW_LIMIT for x in flow):
        raise ValueError("Flow contains a nonfinite or implausibly large offset")
    if any(not math.isfinite(x) or not 0.0 <= x <= 1.0 for x in mask):
        raise ValueError("Mask must contain finite sigmoid weights in [0,1]")
    packed = array("f", [0.0]) * (PIXELS * 4)
    for lane in range(4):
        packed[lane::4] = flow[lane*PIXELS:(lane+1)*PIXELS]
    if sys.byteorder != "little":
        packed.byteswap()
    return packed.tobytes(), mask_nchw


def read_exact(path, size):
    with path.open("rb") as f:
        blob = f.read(size + 1)
    if len(blob) != size:
        raise ValueError(f"Expected precisely {size} bytes in {path}")
    return blob


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flow", type=Path, required=True, help="raw LE float32 NCHW [1,4,256,384]")
    parser.add_argument("--mask", type=Path, required=True, help="raw LE float32 NCHW [1,1,256,384]")
    parser.add_argument("--output", type=Path, required=True, help="new directory for packed fields")
    args = parser.parse_args()
    output = args.output.absolute()
    try:
        if output.exists() or output.is_symlink():
            raise ValueError(f"Output directory already exists: {output}")
        flow = read_exact(args.flow, FLOW_BYTES)
        mask = read_exact(args.mask, MASK_BYTES)
        packed_flow, packed_mask = pack_fields(flow, mask)
        manifest = {
            "width": MODEL_WIDTH, "height": MODEL_HEIGHT,
            "flow_format": "R32G32B32A32_SFLOAT", "mask_format": "R32_SFLOAT",
            "flow_lanes": ["Ax", "Ay", "Bx", "By"], "mask": "A_weight",
            "source_flow_sha256": hashlib.sha256(flow).hexdigest(),
            "flow_sha256": hashlib.sha256(packed_flow).hexdigest(),
            "mask_sha256": hashlib.sha256(packed_mask).hexdigest(),
            "npu_provenance_verified": False,
        }
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".rife-fields-", dir=output.parent) as temp:
            staging = Path(temp)/"packed"
            staging.mkdir()
            (staging/"flow.rgba32f").write_bytes(packed_flow)
            (staging/"mask.r32f").write_bytes(packed_mask)
            (staging/"manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
            if output.exists() or output.is_symlink():
                raise ValueError(f"Output directory already exists: {output}")
            staging.rename(output)
    except (OSError, ValueError) as error:
        print(f"RIFE packing failed: {error}", file=sys.stderr)
        return 1
    print(f"Packed validated external fields in {output} (no inference or provenance claim)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
