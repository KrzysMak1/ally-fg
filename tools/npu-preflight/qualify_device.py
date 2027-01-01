"""Trusted Linux DualPyr qualification. See QUALIFY.md for evidence limits."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import sys
import tempfile
import time

import preflight

SPEC = importlib.util.spec_from_file_location(
    "xdna_evidence", Path(__file__).resolve().parents[1] / "xdna-hardware-evidence/evidence.py")
evidence = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evidence)
TIMEOUT = 180
LOG_LIMIT = 1024 * 1024


def provider_summary(log):
    # Only recognize the AMD Linux quicktest stat.cpp format. Counts cannot
    # bind individual compiler messages to models or prove hardware placement.
    lines = [line.split(b"stat.cpp]", 1)[1].strip()
             for line in log.splitlines() if b"stat.cpp]" in line]
    if any(re.search(rb"\b(?:VITIS_EP_CPU|CPU|GPU)\s+[1-9]\d*\b", line)
           for line in log.splitlines()):
        return "mixed"
    rows = [line for line in lines if line]
    pattern = (rb"\[Vitis AI EP\] No\. of Operators\s*:", rb"NPU\s+[1-9]\d*",
               rb"VITIS_EP_CPU\s+0", rb"\[Vitis AI EP\] No\. of Subgraphs\s*:",
               rb"NPU\s+([1-9]\d*)", rb"Actually running on NPU\s+([1-9]\d*)")
    if len(rows) != 18:
        return "unavailable"
    for i in range(0, 18, 6):
        matches = [re.fullmatch(p, row) for p, row in zip(pattern, rows[i:i+6])]
        if not all(matches):
            return "unavailable"
        if matches[-2][1] != matches[-1][1]:
            return "mixed"
    return "three_zero_cpu_summaries_unbound"


def select_device(requested):
    devices = [d["pci"] for d in preflight.devices(Path("/"))
               if d["amdxdna_bound"] and "rw" in d["nodes"].values()]
    if len(devices) != 1 or requested not in (None, devices[0]):
        raise ValueError("require one unambiguous accessible XDNA device")
    return devices[0]


def check_sessions(pipeline):
    import validate_provider as v
    if set(pipeline._sessions) != set(v.ABI):
        raise ValueError("session set")
    for session in pipeline._sessions.values():
        groups = list(session.get_provider_graph_assignment_info())
        if (not v.valid_registration(session) or not groups
                or session.get_session_options().get_session_config_entry(v.STRICT) != "1"
                or any(g.ep_name != v.EP or not g.get_nodes() for g in groups)):
            raise ValueError("assignment")


def measure(pipeline, bdf, abi, tool, repeats, result):
    import numpy as np
    frame = np.zeros((256, 384, 4), np.uint8)
    frame[:, 32:96, :3] = 128
    pid = os.getpid()

    def push(i):
        status, pair, out = pipeline.push(0, i, np.roll(frame, 4 * i, axis=1))
        if not i:
            if (status, pair) != ("primed", None) or out is not None:
                raise ValueError("priming")
        elif (status != "ready" or pair != (i - 1, i)
              or not isinstance(out, np.ndarray) or out.shape != (3, 128, 192, 4)
              or out.dtype != np.dtype("<f2") or not out.flags.c_contiguous
              or not np.isfinite(out).all()):
            raise ValueError("pipeline result")

    def sample():
        snap = evidence.collect(bdf, pid, abi, tool)
        _, _, rows = evidence.verify_snapshot(snap)
        if (snap["origin"] != "local_xrt_snapshot" or snap["process"]["pid"] != pid
                or snap["device"]["bdf"] != bdf or len(rows) > 64
                or any(r["command_submissions"] != r["command_completions"]
                       for r in rows.values())):
            raise ValueError("invalid or busy sample")
        return snap

    result["stage"] = "warmup"
    check_sessions(pipeline)
    push(0)
    push(1)
    result["stage"] = "baseline"
    before = sample()
    result["stage"] = "pipeline"
    start = time.monotonic_ns()
    for i in range(2, repeats + 2):
        push(i)
    end = time.monotonic_ns()
    result["stage"] = "final_snapshot"
    after = sample()
    check_sessions(pipeline)
    result["stage"] = "comparison"
    compared = evidence.compare(before, after, start, end)
    deltas = compared["context_deltas"]
    if (compared["status"] != "correlated_counter_activity"
            or any(d["completed"] == 0 for d in deltas)):
        raise ValueError("incomplete correlation")
    result.update(stage="complete", bdf=bdf, measured_pairs=repeats,
                  workload_start_monotonic_ns=start, workload_end_monotonic_ns=end,
                  context_deltas=deltas, counter_errors=0, device_correlation=True,
                  strict_ort_assignment=True)


def qualify(args):
    result = dict(stage="device", device_correlation=False)
    try:
        bdf = select_device(args.bdf)
        result["stage"] = "xrt"
        tool = shutil.which("xrt-smi")
        if not tool:
            raise ValueError("missing xrt-smi")
        help_text = evidence.examine_help(tool)
        flags = {"format": "--format", "json": "--json"}
        options = [k for k, flag in flags.items()
                   if re.search(r"(?<![\w-])" + flag + r"(?![\w-])", help_text)]
        abi = args.abi or next(iter(options), None)
        if abi not in options:
            raise ValueError("unsupported XRT selector")
        result.update(stage="admission", abi=abi)
        from dualpyr_pipeline import Pipeline
        pipeline = Pipeline(args.models, trust_linux_contexts=args.run_trusted_linux_contexts)
        measure(pipeline, bdf, abi, tool, args.repeats, result)
    except (Exception, SystemExit) as exc:
        result["error_type"] = type(exc).__name__
    return result


def supervise(args, directory):
    # Fork before importing NumPy/ORT. Keep the measured PID constant and
    # isolate native diagnostics from the public JSON. No model data in argv.
    r, w = os.pipe()
    log_r, log_w = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            os.setsid()
            os.close(r)
            os.close(log_r)
            os.dup2(log_w, 1)
            os.dup2(log_w, 2)
            os.close(log_w)
            tempfile.tempdir = directory
            os.environ["TMPDIR"] = directory
            payload = json.dumps(qualify(args)).encode()
            if os.write(w, payload) == len(payload):
                os._exit(0)
        finally:
            os._exit(1)
    os.close(w)
    os.close(log_w)
    data, log = bytearray(), bytearray()
    deadline = time.monotonic() + TIMEOUT
    reaped = False
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(r, selectors.EVENT_READ, data)
            sel.register(log_r, selectors.EVENT_READ, log)
            while sel.get_map():
                events = sel.select(max(0, deadline - time.monotonic()))
                if not events or time.monotonic() >= deadline:
                    raise TimeoutError()
                for key, _ in events:
                    chunk = os.read(key.fd, 16384)
                    if not chunk:
                        sel.unregister(key.fd)
                    key.data.extend(chunk)
                    if len(log) > LOG_LIMIT or len(data) > 16384:
                        raise ValueError("diagnostic limit")
        while time.monotonic() < deadline:
            child, status = os.waitpid(pid, os.WNOHANG)
            if child:
                reaped = True
                if status:
                    raise RuntimeError("child failure")
                return json.loads(data), provider_summary(bytes(log))
            time.sleep(.01)
        raise TimeoutError()
    finally:
        os.close(r)
        os.close(log_r)
        if not reaped:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--run-trusted-linux-contexts", action="store_true", required=True)
    parser.add_argument("--bdf")
    parser.add_argument("--abi", choices=["format", "json"])
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 20:
        parser.error("expected 1 to 20 pairs")
    try:
        with tempfile.TemporaryDirectory(prefix="ally-qualify-") as directory:
            result, summary = supervise(args, directory)
    except Exception as exc:
        result = dict(stage="supervisor", device_correlation=False, error_type=type(exc).__name__)
        summary = "unavailable"
    hold = result["device_correlation"] and summary != "mixed"
    result.update(decision="HOLD" if hold else "REJECT", provider_internal=summary,
                  hardware_attestation=False, npu_only_verified=False)
    print(json.dumps(result, indent=2))
    return 2 if hold else 1


if __name__ == "__main__":
    sys.exit(main())
