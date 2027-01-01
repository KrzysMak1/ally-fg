"""Linux ORT inventory and AllyFG v4 ABI checks. No inference.

--models checks three local files without giving them to ORT. Only opt in to
session initialization with trusted Linux models. It can invoke native code
and write provider caches. Never use the Windows runtime bundle for this.
"""
import argparse
import json
from pathlib import Path
import re
import sys

EP = "VitisAIExecutionProvider"
STRICT = "session.disable_cpu_ep_fallback"
RECORD = "session.record_ep_graph_assignment_info"


def tensors(names, channels, height, width):
    return [(name, [1, channels, height, width]) for name in names.split()]


ABI = {
    "v4_enc_ctx.onnx": (
        tensors("img", 3, 256, 384),
        tensors("f4", 20, 64, 96) + tensors("f8", 24, 32, 48)
        + tensors("f16", 48, 16, 24)),
    "v4_coarse_ctx.onnx": (
        tensors("f8_m1 f8_0 f8_1", 24, 32, 48) + tensors("f16_0 f16_1", 48, 16, 24)
        + tensors("alpha_8", 1, 32, 48),
        tensors("ab_8", 8, 32, 48) + tensors("c_8", 4, 32, 48)
        + tensors("ctx_8", 16, 32, 48) + tensors("ui_8", 1, 32, 48)),
    "v4_ref4_ctx.onnx": (
        tensors("f4_0 f4_1 w0a w1a w0b w1b", 20, 64, 96)
        + tensors("ab_in", 8, 64, 96) + tensors("c_in", 4, 64, 96)
        + tensors("ctx_in", 16, 64, 96) + tensors("ui_4 alpha_4", 1, 64, 96),
        tensors("ab_out", 8, 128, 192) + tensors("c_logits", 4, 128, 192)),
}


def check(name, inputs, outputs):
    for side, actual, expected in zip(("input", "output"), (inputs, outputs), ABI[name]):
        if actual != [(key, "tensor(float)", shape) for key, shape in expected]:
            raise ValueError(f"{name}: {side} name, order, type or shape mismatch")


def read_models(directory):
    from inspect_context import read_model, schema

    def interface(values):
        result = []
        for value in values:
            item = schema(value)
            if item.get("dtype") != "FLOAT":
                raise ValueError(f"{value.name}: expected FLOAT tensor")
            result.append((value.name, "tensor(float)", item["shape"]))
        return result

    blobs = {}
    for name in ABI:
        model = read_model(directory / name)
        if not model.ir_version or not model.HasField("graph"):
            raise ValueError(f"{name}: invalid model")
        check(name, interface(model.graph.input), interface(model.graph.output))
        # Never reopen a path between ABI validation and session creation.
        blobs[name] = model.SerializeToString()
    return blobs


def inventory(ort):
    return dict(version=ort.__version__, providers=list(ort.get_available_providers()))


def require_provider(info):
    if EP not in info["providers"]:
        raise ValueError(f"{EP} unavailable")
    if not re.match(r"^1\.(?:2[5-9]|[3-9][0-9])\.", info["version"]):
        raise ValueError("strict admission requires ORT 1.x >= 1.25")


def valid_registration(session):
    # ORT may register CPU automatically. Assignment is checked separately.
    return session.get_providers() in ([EP], [EP, "CPUExecutionProvider"])


def admitted_session(ort, name, blob):
    if not hasattr(ort.InferenceSession, "get_provider_graph_assignment_info"):
        raise ValueError("ORT assignment recording unavailable")
    options = ort.SessionOptions()
    for key in (STRICT, RECORD):
        options.add_session_config_entry(key, "1")
    session = ort.InferenceSession(blob, sess_options=options, providers=[EP],
                                   enable_fallback=False, read_config_from_model=False)
    session.disable_fallback()
    if not valid_registration(session):
        raise ValueError("unexpected session provider or fallback")
    for key in (STRICT, RECORD):
        if session.get_session_options().get_session_config_entry(key) != "1":
            raise ValueError(f"missing {key}")
    check(name, *[[(v.name, v.type, v.shape) for v in values]
                  for values in (session.get_inputs(), session.get_outputs())])
    groups = list(session.get_provider_graph_assignment_info())
    if not groups or any(g.ep_name != EP or not g.get_nodes() for g in groups):
        raise ValueError("missing or non-VitisAI graph assignment")
    return session, sum(len(g.get_nodes()) for g in groups)


def admit(ort, name, blob):
    return admitted_session(ort, name, blob)[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path)
    parser.add_argument("--init-trusted-linux-sessions", action="store_true")
    args = parser.parse_args()
    if args.init_trusted_linux_sessions and not args.models:
        parser.error("trusted session initialization requires --models")
    report = dict(abi="unchecked", assigned_nodes={}, inference="not run",
                  npu_execution="unverified", errors=[])
    if args.models:
        try:
            blobs = read_models(args.models)
            report["abi"] = "matched"
        except (Exception, SystemExit) as exc:
            report["errors"].append(f"ABI: {exc}")
    try:
        import onnxruntime as ort
        info = inventory(ort)
        report.update(info)
        if sys.platform != "linux":
            raise ValueError("Linux required")
        require_provider(info)
        if args.init_trusted_linux_sessions and not report["errors"]:
            for name, blob in blobs.items():
                report["assigned_nodes"][name] = admit(ort, name, blob)
    except Exception as exc:
        report["errors"].append(f"ORT: {exc}")
    report["sessions_admitted"] = len(report["assigned_nodes"]) == len(ABI)
    print(json.dumps(report, indent=2))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    sys.exit(main())
