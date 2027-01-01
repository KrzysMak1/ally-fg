"""Opt-in independent DualPyr v4 synthetic inference. No frame generation.

Only use trusted, self-contained contexts cleared for this Linux device.
Native provider code runs and may write caches. Hardware execution requires
separate confirmation even when all ORT calls pass.
"""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns, time_ns

import preflight
import validate_provider as v


def check_context(blob):
    from inspect_context import context, onnx
    model = onnx.ModelProto.FromString(blob)
    nodes = [context(n) for n in model.graph.node if n.op_type == "EPContext"]
    if (len(nodes) != 1 or nodes[0]["domain"] != "com.microsoft"
            or nodes[0]["source"] != v.EP or nodes[0]["storage"] != "embedded"):
        raise ValueError("expected one embedded VitisAI EPContext")


def measure(session, name, repeats):
    import numpy as np
    inputs, outputs = v.ABI[name]
    rng = np.random.default_rng(42)
    feeds = {key: rng.random(shape, dtype=np.float32) for key, shape in inputs}
    keys = [key for key, _ in outputs]
    samples = []
    for _ in range(repeats + 1):
        if not v.valid_registration(session):
            raise ValueError("session provider changed")
        start = perf_counter_ns()
        values = session.run(keys, feeds)
        elapsed = perf_counter_ns() - start
        if not v.valid_registration(session) or len(values) != len(outputs):
            raise ValueError("unexpected provider or output count")
        for (key, shape), value in zip(outputs, values):
            if (not isinstance(value, np.ndarray) or value.dtype != np.float32
                    or list(value.shape) != shape or not np.isfinite(value).all()):
                raise ValueError(f"invalid output: {key}")
        samples.append(elapsed)
        del value, values
    return dict(warmup_ns=samples[0], samples_ns=samples[1:],
                median_ns=median(samples[1:]))


def smoke(ort, directory, repeats, report):
    info = v.inventory(ort)
    report.update(info)
    candidates = list(preflight.devices(Path("/")))
    report["accessible_pci"] = [d["pci"] for d in candidates
                                if d["amdxdna_bound"] and "rw" in d["nodes"].values()]
    v.require_provider(info)
    if not report["accessible_pci"]:
        raise ValueError("no accessible amdxdna device")
    blobs = v.read_models(directory)
    for name in v.ABI:
        report["stage"] = name
        check_context(blobs[name])
    # Admit every graph before submitting the first synthetic input.
    sessions = {}
    for name in v.ABI:
        report["stage"] = name
        sessions[name] = v.admitted_session(ort, name, blobs[name])
    for name, (session, count) in sessions.items():
        report["stage"] = name
        start = time_ns()
        result = measure(session, name, repeats)
        result.update(assigned_nodes=count, start_unix_ns=start, end_unix_ns=time_ns())
        report["results"][name] = result
    report["stage"] = "complete"


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--models", required=True, type=Path)
    parser.add_argument("--run-trusted-linux-contexts", required=True, action="store_true")
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 50:
        parser.error("--repeats must be between 1 and 50")
    report = dict(pid=os.getpid(), stage="preflight", results={},
                  hardware_execution="unverified", scope="independent synthetic inputs")
    try:
        if sys.platform != "linux":
            raise ValueError("Linux required")
        import onnxruntime as ort
        smoke(ort, args.models, args.repeats, report)
    except (Exception, SystemExit) as exc:
        report["error"] = str(exc)
    print(json.dumps(report, indent=2))
    return int("error" in report)


if __name__ == "__main__":
    sys.exit(main())
