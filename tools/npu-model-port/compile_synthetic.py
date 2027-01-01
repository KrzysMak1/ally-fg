"""Explicit local AMD compiler-only probe of a generated neutral ONNX case.

No inference, no trained model, no hardware attestation.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile


def compile_case(model, midpoint, root):
    """Compile one synthetic case in a fresh cache, checking report only."""
    ort = midpoint.ort
    if midpoint.EP not in ort.get_available_providers():
        raise RuntimeError("VitisAI unavailable")
    if os.getenv("XLNX_ONNX_EP_REPORT_FILE") != midpoint.REPORT:
        raise RuntimeError("Set expected compiler report filename before startup")
    if any(root.iterdir()):
        raise RuntimeError("Fresh cache required")
    options = ort.SessionOptions()
    options.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
    options.add_session_config_entry("session.record_ep_graph_assignment_info", "1")
    config = dict(cache_dir=str(root), cache_key="synthetic_operator",
                  enable_cache_file_io_in_mem="0")
    session = ort.InferenceSession(model, options, providers=[midpoint.EP],
                                   provider_options=[config], enable_fallback=False,
                                   read_config_from_model=False)
    try:
        session.disable_fallback()
        if session.get_providers() not in ([midpoint.EP], [midpoint.EP, "CPUExecutionProvider"]):
            raise RuntimeError("Unexpected providers")
        if hasattr(session, "get_provider_graph_assignment_info"):
            groups = session.get_provider_graph_assignment_info()
            if not groups or any(g.ep_name != midpoint.EP or not g.get_nodes() for g in groups):
                raise RuntimeError("Invalid ORT assignment")
        reports = list(root.rglob(midpoint.REPORT))
        if len(reports) != 1 or reports[0].is_symlink():
            raise RuntimeError("Fresh AMD compiler report required")
        data = midpoint.bounded_read(reports[0], 16 << 20)
        def unique(entries):
            obj = dict(entries)
            if len(obj) != len(entries):
                raise ValueError("Ambiguous JSON evidence")
            return obj
        report = json.loads(data, object_pairs_hook=unique)
        midpoint.check_report(report)
        if midpoint.bounded_read(reports[0], 16 << 20) != data:
            raise RuntimeError("Compiler report changed")
        return dict(status="synthetic_all_npu_compiler_assignment",
                    synthetic_model_sha256=hashlib.sha256(model).hexdigest(),
                    report_sha256=hashlib.sha256(data).hexdigest(),
                    counts={item["name"]: item["nodeNum"] for item in report["deviceStat"]},
                    model_inference_run=False, hardware_verified=False,
                    original_graph_qualified=False)
    finally:
        del session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, help="exact case name from manifest")
    parser.add_argument("--compile-trusted-sdk", action="store_true",
                        help="explicitly invoke the trusted local AMD compiler")
    args = parser.parse_args()
    if not args.compile_trusted_sdk:
        parser.error("explicit --compile-trusted-sdk required")
    # Imports and compiler invocation occur only after explicit opt-in.
    from synthetic_operators import fixtures
    import midpoint
    if midpoint.EP not in midpoint.ort.get_available_providers():
        raise SystemExit("HOLD: VitisAI unavailable")
    try:
        model = next(m for name, _, m in fixtures() if name == args.case)
    except StopIteration:
        raise SystemExit("HOLD: unknown synthetic case")
    try:
        with tempfile.TemporaryDirectory(prefix="ally-rife-op-") as tmp:
            result = compile_case(model.SerializeToString(deterministic=True), midpoint, Path(tmp).resolve())
        print(json.dumps(dict(case=args.case, **result)))
    except Exception as error:
        # Keep vendor diagnostic exceptions in local logs; do not emit paths.
        raise SystemExit(f"HOLD: compiler-only diagnostic failed ({type(error).__name__})") from None


if __name__ == "__main__":
    main()
