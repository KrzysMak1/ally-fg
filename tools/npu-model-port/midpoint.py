"""Single-pair Linux qualification adapter. No playback or fallback."""
import argparse
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

import numpy as np
import onnxruntime as ort

from probe import EP, check_profile

H, W = 256, 384
HEADER = struct.Struct("<8sIIIIQ")
MODEL = "dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24"
REPORT = "vitisai_ep_report.json"


@dataclass(frozen=True)
class MotionV1:
    version = "allyfg.rife422.midpoint.v1"
    width: int
    height: int
    a_ns: int
    b_ns: int
    flow: np.ndarray = field(repr=False)
    mask: np.ndarray = field(repr=False)

    @property
    def pts_ns(self):
        return (self.a_ns + self.b_ns) // 2


def exact(stream, count):
    data = stream.read(count)
    if len(data) != count:
        raise ValueError("Truncated AF01")
    return data


def prepare(stream):
    inputs = {}
    for key in ("a", "b"):
        magic, w, h, stride, size, pts = HEADER.unpack(exact(stream, HEADER.size))
        if (magic != b"AF01RGBA" or not 2 <= w <= 4096 or not 2 <= h <= 4096
                or stride != w * 4 or size != h * stride or size > 32 << 20 or pts == 2**64-1):
            raise ValueError("Invalid AF01 header")
        if key == "a":
            width, height, start = w, h, pts
        elif (width, height) != (w, h) or not 2 <= pts-start <= 250_000_000:
            raise ValueError("Incompatible AF01 pair")
        rgba = np.frombuffer(exact(stream, size), np.uint8).reshape(h, w, 4)
        # Aligned corners match the compositor's displacement scaling.
        x = np.linspace(0, w-1, W, dtype=np.float32)[None, :, None]
        y = np.linspace(0, h-1, H, dtype=np.float32)[:, None, None]
        i, j = x.astype(np.int32), y.astype(np.int32)
        dx, dy = x-i.astype(np.float32), y-j.astype(np.float32)

        def row(r):
            left = rgba[r[..., 0], i[..., 0], :3]
            right = rgba[r[..., 0], np.minimum(i[..., 0]+1, w-1), :3]
            return left*(1-dx) + right*dx

        rgb = row(j)*(1-dy) + row(np.minimum(j+1, h-1))*dy
        inputs[key] = np.ascontiguousarray(rgb.transpose(2, 0, 1)[None] / 255).clip(0, 1)
        del rgba
    if stream.read(1):
        raise ValueError("Expected exactly two AF01 records")
    return inputs, (w, h, start, pts)


def check_report(report):
    counts = {}
    for device in report["deviceStat"]:
        name, count = device["name"], device["nodeNum"]
        if (name not in ("all", "NPU", "CPU", "VITIS_EP_CPU") or name in counts
                or type(count) is not int or count < 0):
            raise RuntimeError("Unknown compiler assignment")
        counts[name] = count
    if (counts.get("all", 0) <= 0 or counts.get("NPU") != counts["all"]
            or counts.get("CPU") or counts.get("VITIS_EP_CPU")):
        raise RuntimeError("Incomplete NPU placement")


def admit(model, root):
    if EP not in ort.get_available_providers():
        raise RuntimeError("VitisAI unavailable. Refusing inference.")
    if os.getenv("XLNX_ONNX_EP_REPORT_FILE") != REPORT:
        raise RuntimeError("Set XLNX_ONNX_EP_REPORT_FILE=vitisai_ep_report.json before startup")
    with Path(model).open("rb") as f:
        data = f.read(64 << 20)
    if hashlib.sha256(data).hexdigest() != MODEL:
        raise ValueError("Unreviewed RIFE graph")
    options = ort.SessionOptions()
    options.enable_profiling = True
    options.profile_file_prefix = str(root / "profile")
    options.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
    options.add_session_config_entry("session.record_ep_graph_assignment_info", "1")
    config = {"cache_dir": str(root), "cache_key": "rife422",
              "enable_cache_file_io_in_mem": "0"}
    session = ort.InferenceSession(data, options, providers=[EP], provider_options=[config],
                                   enable_fallback=False, read_config_from_model=False)
    session.disable_fallback()
    if session.get_providers() not in ([EP], [EP, "CPUExecutionProvider"]):
        raise RuntimeError("Unexpected providers")
    if hasattr(session, "get_provider_graph_assignment_info"):
        groups = session.get_provider_graph_assignment_info()
        if not groups or any(g.ep_name != EP or not g.get_nodes() for g in groups):
            raise RuntimeError("Invalid ORT assignment")
    reports = list(root.rglob(REPORT))
    if len(reports) != 1 or reports[0].is_symlink():
        raise RuntimeError("Expected one fresh AMD compiler report")
    check_report(json.loads(reports[0].read_bytes()))
    for values, names in [(session.get_inputs(), [("a", 3), ("b", 3)]),
                          (session.get_outputs(), [("flow", 4), ("mask", 1)])]:
        if [(v.name, v.type, v.shape) for v in values] != [
                (name, "tensor(float)", [1, c, H, W]) for name, c in names]:
            raise RuntimeError("Unexpected model ABI")
    return session


def validate(flow, mask):
    for value, channels in ((flow, 4), (mask, 1)):
        if (value.shape != (1, channels, H, W) or value.dtype != np.float32
                or not value.flags.c_contiguous or not np.isfinite(value).all()):
            raise RuntimeError("Invalid field tensor")
    if (np.abs(flow[:, ::2]).max() > W-1 or np.abs(flow[:, 1::2]).max() > H-1
            or mask.min() < 0 or mask.max() > 1):
        raise RuntimeError("Out-of-range motion or mask")
    flow.flags.writeable = mask.flags.writeable = False


def midpoint(model, stream):
    with TemporaryDirectory(prefix="rife422-") as tmp:
        root = Path(tmp).resolve()
        session = admit(model, root)
        inputs, meta = prepare(stream)
        flow, mask = session.run(["flow", "mask"], inputs)
        profile = Path(session.end_profiling()).resolve()
        if profile.parent != root:
            raise RuntimeError("Unexpected profile path")
        check_profile(json.loads(profile.read_bytes()))
        validate(flow, mask)
        del session
        return MotionV1(*meta, flow, mask)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    try:
        result = midpoint(parser.parse_args().model, sys.stdin.buffer)
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        raise SystemExit(str(error))
    print(json.dumps(dict(version=result.version, pts_ns=result.pts_ns, hardware_verified=False)))
