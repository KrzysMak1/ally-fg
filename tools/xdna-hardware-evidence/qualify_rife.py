#!/usr/bin/env python3
"""Explicit RIFE midpoint NPU qualification on a real, local AMD XDNA host."""
import argparse
from contextlib import suppress
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import sys
import tempfile
import time

import evidence

PINNED_MODEL = "dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24"
MAX_PAIRS = 32
REPORT_NAME = "vitisai_ep_report.json"


class Blocked(RuntimeError):
    """Fixed stage-level failure without raw vendor errors or private data."""


def host_check(bdf):
    if os.geteuid() == 0 or os.getuid() != os.geteuid():
        raise Blocked("HOLD: run as the normal device user, not root")
    if not re.fullmatch(evidence.BDF_RE, bdf):
        raise Blocked("HOLD: invalid XDNA PCI BDF")
    try:
        device = evidence.device_identity(bdf)
    except (OSError, ValueError):
        raise Blocked("HOLD: driver-bound AMD XDNA device unavailable") from None
    if not shutil.which("xrt-smi"):
        raise Blocked("HOLD: matching xrt-smi unavailable")
    return device


def load_midpoint():
    # Environment only for this process. Do not silently override an
    # alternate report destination supplied by the caller.
    if os.environ.setdefault("XLNX_ONNX_EP_REPORT_FILE", REPORT_NAME) != REPORT_NAME:
        raise Blocked("HOLD: unexpected AMD compiler report filename")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "npu-model-port"))
    import midpoint
    if midpoint.MODEL != PINNED_MODEL or midpoint.REPORT != REPORT_NAME:
        raise Blocked("HOLD: midpoint admission code/model identity changed")
    return midpoint


def compiler_evidence(midpoint, root):
    reports = list(root.rglob(REPORT_NAME))
    if len(reports) != 1 or reports[0].is_symlink():
        raise ValueError("one fresh AMD compiler report required")
    data = midpoint.bounded_read(reports[0], 16 << 20)
    report = json.loads(data, object_pairs_hook=evidence.unique_object)
    midpoint.check_report(report)
    counts = {row["name"]: row["nodeNum"] for row in report["deviceStat"]}
    return dict(sha256=hashlib.sha256(data).hexdigest(),
                all=counts["all"], npu=counts["NPU"], cpu=counts.get("CPU", 0),
                vitis_ep_cpu=counts.get("VITIS_EP_CPU", 0))


def profile_evidence(midpoint, root, profile, count):
    if profile.parent != root or profile.is_symlink():
        raise ValueError("unexpected ORT profile path")
    data = midpoint.bounded_read(profile, 16 << 20)
    events = json.loads(data, object_pairs_hook=evidence.unique_object)
    midpoint.verify_runs(events, count)
    return dict(sha256=hashlib.sha256(data).hexdigest(),
                verified_runs=count)


def pairs(midpoint, count):
    # Fixed local synthetic inputs, no desktop/game capture, no weights on CPU.
    np = midpoint.np
    a = np.random.default_rng(422).random((1, 3, midpoint.H, midpoint.W), dtype=np.float32)
    b = np.roll(a, 6, axis=3)
    c = np.roll(a, -4, axis=2)
    frames = (a, b, c)
    return [dict(a=frames[i % 3], b=frames[(i + 1) % 3]) for i in range(count + 1)]


def qualify(midpoint, model, root, bdf, abi, count, *, vaiml_level=None,
            reference_path=None, reference_sha256=None):
    """Retain one session between both physical counter snapshots."""
    if type(count) is not int or not 1 <= count <= MAX_PAIRS:
        raise Blocked("HOLD: pair count outside 1..32")
    phase = "model preparation"
    session = None
    profile_ended = False
    try:
        reference = None
        if reference_path is not None or reference_sha256 is not None:
            phase = "offline reference identity"
            if vaiml_level is None or reference_path is None or reference_sha256 is None:
                raise ValueError("paired reference options require explicit VAIML level")
            import reference_evidence as ref
            # Only actual admitted synthetic input digests are accepted. For
            # count=1 construct the third fixed reference pair but do not Run it.
            feeds = pairs(midpoint, max(count,2))
            reference = ref.load(reference_path,reference_sha256,PINNED_MODEL,feeds[:3])
            feeds = feeds[:count+1]
            input_keys = [ref.input_key(feed) for feed in feeds]
            captured = []
        else:
            feeds = pairs(midpoint, count)
        phase = "pinned model and exclusive VitisAI compiler admission"
        if vaiml_level is None:
            session = midpoint.admit(model, root)
            requested = {}
            def verify_config(): return None
        else:
            from native_rife_admit import vaiml_bytes, profile_result
            vaiml_bytes(vaiml_level)
            session = midpoint.admit(model, root, vaiml_level=vaiml_level)
            requested = profile_result(root,vaiml_level)
            def verify_config():
                if profile_result(root,vaiml_level) != requested:
                    raise ValueError("VAIML config changed")
        admission = compiler_evidence(midpoint, root)
        verify_config()
        # Admission validates the pinned graph, signed local provenance is
        # not inferred, checks deviceStat all=NPU, and disables CPU fallback.
        phase = "warmup"
        if reference is not None and ref.input_key(feeds[0]) != input_keys[0]:
            raise ValueError("warmup input changed")
        flow, mask = session.run(["flow", "mask"], feeds[0])
        midpoint.validate(flow, mask)
        if reference is not None and ref.input_key(feeds[0]) != input_keys[0]:
            raise ValueError("warmup input changed")
        verify_config()
        phase = "baseline XDNA context snapshot"
        before = evidence.collect(bdf, os.getpid(), abi)
        if before["origin"] != "local_xrt_snapshot":
            raise ValueError("non-local evidence")
        _, _, baseline_rows = evidence.verify_snapshot(before)
        if any(row["command_submissions"] != row["command_completions"] for row in baseline_rows.values()):
            raise ValueError("baseline still has in-flight commands")
        phase = "measured NPU midpoint workload"
        timings = []
        start = time.monotonic_ns()
        for index,feed in enumerate(feeds[1:],1):
            verify_config()
            if reference is not None and ref.input_key(feed) != input_keys[index]:
                raise ValueError("measured input changed")
            run_start = time.monotonic_ns()
            flow, mask = session.run(["flow", "mask"], feed)
            run_end = time.monotonic_ns()
            midpoint.validate(flow, mask)
            verify_config()
            if reference is not None:
                snapshot = ref.capture(feed,flow,mask)
                if snapshot.key != input_keys[index]:
                    raise ValueError("measured input changed")
                captured.append(snapshot)
            if run_end <= run_start:
                raise ValueError("invalid inference duration")
            timings.append(run_end - run_start)
        end = time.monotonic_ns()
        phase = "after-workload XDNA context snapshot"
        after = evidence.collect(bdf, os.getpid(), abi)
        if after["origin"] != "local_xrt_snapshot":
            raise ValueError("non-local evidence")
        correlation = evidence.compare(before, after, start, end)
        if correlation["status"] != "correlated_counter_activity" or correlation["process"]["pid"] != os.getpid():
            raise ValueError("no attributable current-process XDNA activity")
        # No model teardown or extra session before snapshots. Stop the
        # profiler only after obtaining the after-workload snapshot.
        phase = "strict per-run ORT profiling"
        profile_ended = True
        profile = Path(session.end_profiling())
        profiling = profile_evidence(midpoint, root, profile, count + 1)
        phase = "unchanged compiler assignment report"
        if compiler_evidence(midpoint, root) != admission:
            raise ValueError("compiler evidence changed during workload")
        verify_config()
        if reference is not None:
            # Only after all measured XDNA counter, compiler and per-run
            # provider gates. CPU arithmetic on immutable fields, no model.
            phase = "offline reference numerical comparison"
            requested["offline_reference"] = ref.compare(reference,captured)
        return dict(status="correlated_rife_xdna_activity", model_sha256=PINNED_MODEL, **requested,
                    input_kind="deterministic_synthetic_rgb", warmup_runs=1,
                    measured_runs=count, compiler=admission, profile=profiling,
                    before_report_sha256=before["report_sha256"],
                    after_report_sha256=after["report_sha256"],
                    context_evidence=correlation,
                    inference_latency_ns=dict(min=min(timings), median=int(statistics.median(timings)),
                                              max=max(timings), samples=count),
                    npu_only_verified=False, hardware_attestation=False,
                    bf16_reference_compared=False, live_pipeline_verified=False,
                    note="Compiler assignment, exclusive ORT events and XDNA command deltas correlate "
                         "with this model run. They are not independent attestation of every internal "
                         "provider operator, output quality, or live frame generation.")
    except Exception as error:
        # Never echo vendor exception contents, paths, raw compiler logs,
        # provider names from untrusted data, or model tensors.
        raise Blocked(f"HOLD: {phase} failed ({type(error).__name__})") from None
    finally:
        if session is not None:
            if not profile_ended:
                with suppress(Exception):
                    session.end_profiling()
            del session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True,
                        help="trusted local pinned Practical-RIFE 4.22 lite ONNX")
    parser.add_argument("--bdf", required=True, help="host XDNA PCI device")
    parser.add_argument("--abi", choices=("format", "json"), required=True,
                        help="selector advertised by installed xrt-smi examine --help")
    parser.add_argument("--pairs", type=int, default=16)
    parser.add_argument("--vaiml-level", type=int, choices=(1,2,3))
    parser.add_argument("--fp32-reference", type=Path, help="trusted local RIFREF01 numeric reference")
    parser.add_argument("--fp32-reference-sha256", help="independently obtained exact reference SHA256")
    parser.add_argument("--output", type=Path, required=True, help="new local summary file")
    args = parser.parse_args()
    try:
        if not 1 <= args.pairs <= MAX_PAIRS:
            raise Blocked("HOLD: pair count outside 1..32")
        if (args.fp32_reference is not None or args.fp32_reference_sha256 is not None) and (
                args.vaiml_level is None or args.fp32_reference is None or
                not re.fullmatch(r"[0-9a-f]{64}",args.fp32_reference_sha256 or "")):
            raise Blocked("HOLD: paired reference options and explicit VAIML level required")
        if args.output.exists() or args.output.is_symlink():
            raise Blocked("HOLD: new output path required")
        # No vendor import or model read in the absence of the real device.
        device = host_check(args.bdf)
        if args.vaiml_level is not None and device.get("device") != "0x17f0":
            raise Blocked("HOLD: explicit VAIML comparison requires selected 1022:17f0 XDNA family")
        midpoint = load_midpoint()
        with tempfile.TemporaryDirectory(prefix="ally-rife-xdna-") as work:
            result = qualify(midpoint, args.model, Path(work).resolve(),
                             args.bdf, args.abi, args.pairs, vaiml_level=args.vaiml_level,
                             reference_path=args.fp32_reference, reference_sha256=args.fp32_reference_sha256)
            if args.vaiml_level is not None:
                from native_rife_admit import profile_result
                if any(result.get(k)!=v for k,v in profile_result(Path(work),args.vaiml_level).items()):
                    raise Blocked("HOLD: VAIML configuration changed during teardown")
                if compiler_evidence(midpoint,Path(work))!=result["compiler"]:
                    raise Blocked("HOLD: compiler evidence changed during teardown")
        if result["context_evidence"]["device"] != device:
            raise Blocked("HOLD: selected XDNA identity changed")
        if args.fp32_reference is not None:
            # Reuse the established complete, private, no-replace publisher.
            from compare_vaiml_levels import publish
            publish(args.output,result)
        else:
            fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
            with os.fdopen(fd, "w") as out:
                json.dump(result, out, indent=2)
                out.write("\n")
        print("Saved RIFE XDNA correlation summary. Not hardware attestation or live qualification.")
    except Blocked as error:
        print(error, file=sys.stderr)
        return 1
    except Exception as error:
        print(f"HOLD: qualification setup/output failed ({type(error).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
