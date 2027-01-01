"""One hardware smoke test in the AMD environment. Never retry inference."""
import argparse
import json
from pathlib import Path

import numpy as np
import onnxruntime as ort

EP = "VitisAIExecutionProvider"


def check_profile(events):
    providers = []
    for event in events:
        if event.get("cat") != "Node":
            continue
        args = event.get("args", {})
        if "provider" in args and args["provider"] != EP:
            raise RuntimeError(f"Unexpected node assignment: {args['provider']}")
        if event["name"].endswith("_kernel_time"):
            providers.append(args.get("provider"))
    if not providers or set(providers) != {EP}:
        raise RuntimeError(f"Missing or mixed execution evidence: {set(providers)}")
    return len(providers)


def create_session(model):
    if EP not in ort.get_available_providers():
        raise SystemExit("VitisAI unavailable. Refusing inference.")
    options = ort.SessionOptions()
    options.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
    options.enable_profiling = True
    session = ort.InferenceSession(model, options, providers=[EP],
                                   enable_fallback=False, read_config_from_model=False)
    session.disable_fallback()
    registered = session.get_providers()
    if registered not in ([EP], [EP, "CPUExecutionProvider"]):
        raise RuntimeError(registered)
    return session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    args = parser.parse_args()
    session = create_session(args.model)
    for values, expected in [(session.get_inputs(), [("a", 3), ("b", 3)]),
                             (session.get_outputs(), [("flow", 4), ("mask", 1)])]:
        if [(v.name, v.type, v.shape) for v in values] != [
                (name, "tensor(float)", [1, channels, 256, 384]) for name, channels in expected]:
            raise RuntimeError("Unexpected RIFE ABI")
    a = np.random.default_rng(422).random((1, 3, 256, 384), dtype=np.float32)
    flow, mask = session.run(None, {"a": a, "b": np.roll(a, 6, axis=3)})
    profile = Path(session.end_profiling())
    count = check_profile(json.loads(profile.read_text()))
    if not np.isfinite(flow).all() or not (0 <= mask.min() <= mask.max() <= 1):
        raise RuntimeError("Invalid output")
    print(f"{count} VitisAI kernel events in {profile}. Verify physical NPU activity separately.")


if __name__ == "__main__":
    main()
