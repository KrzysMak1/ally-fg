#!/usr/bin/env python3
"""Attributable XDNA context counter snapshots; not NPU-only attestation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import stat
import subprocess
import sys
import tempfile
import time

BDF_RE = r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]"
UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
SCHEMAS = {"JSON", "JSON-2020.2", "default", "2020.2"}
FIELDS = ("command_submissions", "command_completions", "errors")
SCHEMA = "ally-fg-xdna-context-snapshot-v1"
MAX_JSON_BYTES = 8 * 1024 * 1024
MAX_HELP_BYTES = 1024 * 1024


def integer(value, name):
    if type(value) is int and value >= 0:
        n = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        n = int(value)
    else:
        raise ValueError(f"{name}: nonnegative integer required")
    if n >= 2**64:
        raise ValueError(f"{name}: counter out of range")
    return n


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def read_json_bytes(path):
    # One descriptor: fstat the exact opened object. O_NONBLOCK prevents
    # waiting for a writer if the supplied path resolves to a FIFO.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("JSON input must be a regular file")
        raw = bytearray()
        while len(raw) <= MAX_JSON_BYTES:
            chunk = os.read(fd, min(65536, MAX_JSON_BYTES + 1 - len(raw)))
            if not chunk:
                return bytes(raw)
            raw.extend(chunk)
        raise ValueError("JSON report exceeds size limit")
    finally:
        os.close(fd)


def decode(raw):
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError("JSON report exceeds size limit")
    return json.loads(raw, object_pairs_hook=unique_object)


def contexts(report, bdf, pid):
    """Parse only the official XRT report ABI; refuse missing or unknown shapes."""
    if not re.fullmatch(BDF_RE, bdf):
        raise ValueError("invalid PCI BDF")
    if report["schema_version"]["schema"] not in SCHEMAS:
        raise ValueError("unsupported XRT JSON schema")
    devices = report["devices"]
    if not isinstance(devices, list) or len(devices) != 1:
        raise ValueError("expected exactly one selected PCI device")
    device = devices[0]
    if device["interface_type"] != "pcie" or device["device_id"].lower() != bdf:
        raise ValueError("XRT report PCI device mismatch")
    partitions = device["aie_partitions"]["partitions"]
    if not isinstance(partitions, list) or not partitions:
        raise ValueError("no queryable XDNA partitions")
    rows = {}
    for partition in partitions:
        start = integer(partition["start_col"], "start_col")
        count = integer(partition["num_cols"], "num_cols")
        if not count:
            raise ValueError("partition column count is zero")
        entries = partition["hw_contexts"]
        if not isinstance(entries, list) or not entries:
            raise ValueError("unknown or empty hardware-context list")
        for entry in entries:
            owner = integer(entry["pid"], "pid")
            if owner != pid:
                # The driver reports all contexts; do not retain other PIDs/names.
                continue
            context = integer(entry["context_id"], "context_id")
            if context in rows:
                raise ValueError("ambiguous duplicate context ID for target PID")
            if entry["status"] not in ("Active", "Idle"):
                raise ValueError("unknown hardware context status")
            row = {field: integer(entry[field], field) for field in FIELDS}
            if row["command_completions"] > row["command_submissions"]:
                raise ValueError("completion count exceeds submission count")
            row.update(context_id=context, partition_start=start, partition_columns=count)
            rows[context] = row
    if not rows:
        raise ValueError("target PID has no queryable hardware context; keep its session alive")
    return [rows[k] for k in sorted(rows)]


def proc_identity(pid, root=Path("/proc")):
    if type(pid) is not int or pid <= 0:
        raise ValueError("positive process ID required")
    process = root / str(pid)
    # Own processes only. Refuse monitoring unrelated users.
    if process.stat().st_uid != os.getuid():
        raise ValueError("target process does not belong to this user")
    # /proc/PID/stat field 2 (comm) can contain spaces and parentheses.
    stat = (process / "stat").read_text()
    start = integer(stat[stat.rindex(")") + 2:].split()[19], "process start ticks")
    boot_id = (root / "sys/kernel/random/boot_id").read_text().strip()
    if not re.fullmatch(UUID_RE, boot_id):
        raise ValueError("invalid boot identity")
    return {"pid": pid, "start_ticks": start, "boot_id": boot_id}


def device_identity(bdf, sysfs=Path("/sys/bus/pci/devices")):
    path = sysfs / bdf
    vendor = (path / "vendor").read_text().strip()
    device = (path / "device").read_text().strip()
    driver = (path / "driver").resolve(strict=True).name
    if vendor != "0x1022" or driver != "amdxdna":
        raise ValueError("BDF is not driver-bound AMD XDNA")
    return {"bdf": bdf, "vendor": vendor, "device": device, "driver": driver}


def examine_help(tool):
    """Bound combined help stdout/stderr without accumulating unbounded output."""
    deadline = time.monotonic() + 10
    data = bytearray()
    args = [tool, "examine", "--help"]
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise subprocess.TimeoutExpired(args, 10)
                    chunk = os.read(proc.stdout.fileno(), min(65536, MAX_HELP_BYTES + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > MAX_HELP_BYTES:
                        raise ValueError("xrt-smi help exceeds size limit")
            remaining = max(0, deadline - time.monotonic())
            code = proc.wait(timeout=remaining)
            if code:
                raise subprocess.CalledProcessError(code, args)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    return data.decode("utf-8", errors="replace")


def collect(bdf, pid, abi, tool=None):
    if not re.fullmatch(BDF_RE, bdf):
        raise ValueError("invalid PCI BDF")
    process = proc_identity(pid)
    device = device_identity(bdf)
    tool = tool or shutil.which("xrt-smi")
    if not tool:
        raise ValueError("xrt-smi unavailable")
    # Both options exist in documented source families; select the one that
    # the installed version actually advertises rather than guessing.
    help_text = examine_help(tool)
    flag = "--format" if abi == "format" else "--json"
    value = "JSON" if abi == "format" else "default"
    if not re.search(r"(?<![\w-])" + flag + r"(?![\w-])", help_text):
        raise ValueError(f"xrt-smi examine --help does not advertise {flag}")
    with tempfile.TemporaryDirectory(prefix="ally-xdna-") as directory:
        raw_path = Path(directory) / "report.json"
        args = [tool, "examine", "--device", bdf, "--report", "aie-partitions",
                flag, value, "--output", str(raw_path)]
        begin = time.monotonic_ns()
        subprocess.run(args, check=True, timeout=30, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        end = time.monotonic_ns()
        raw = read_json_bytes(raw_path)
        rows = contexts(decode(raw), bdf, pid)
        # Raw XRT may report other users' process names. Save only target
        # context counters plus hash of ephemeral full report; no upload.
        if proc_identity(pid) != process or device_identity(bdf) != device:
            raise ValueError("process/device identity changed during capture")
    return dict(schema=SCHEMA, origin="local_xrt_snapshot", process=process, device=device,
                sample_begin_monotonic_ns=begin, sample_end_monotonic_ns=end,
                report_sha256=hashlib.sha256(raw).hexdigest(),
                xrt_selector=[flag, value], contexts=rows)


def verify_snapshot(snap):
    if snap["schema"] != SCHEMA or snap["origin"] not in ("local_xrt_snapshot", "synthetic_fixture"):
        raise ValueError("unknown snapshot format or origin")
    process = snap["process"]
    if not isinstance(process, dict) or set(process) != {"pid", "start_ticks", "boot_id"}:
        raise ValueError("unexpected process identity fields")
    pid = integer(process["pid"], "pid")
    if not pid or not re.fullmatch(UUID_RE, process["boot_id"]):
        raise ValueError("invalid process identity")
    integer(process["start_ticks"], "start_ticks")
    device = snap["device"]
    if not isinstance(device, dict) or set(device) != {"bdf", "vendor", "device", "driver"}:
        raise ValueError("unexpected device identity fields")
    if not re.fullmatch(BDF_RE, device["bdf"]) or device["vendor"] != "0x1022" or device["driver"] != "amdxdna":
        raise ValueError("invalid XDNA device identity")
    if not re.fullmatch(r"0x[0-9a-f]{4}", device["device"]):
        raise ValueError("invalid PCI device ID")
    if not re.fullmatch(r"[0-9a-f]{64}", snap["report_sha256"]):
        raise ValueError("invalid report hash")
    if snap["xrt_selector"] not in (["--format", "JSON"], ["--json", "default"]):
        raise ValueError("unknown XRT output selector")
    begin = integer(snap["sample_begin_monotonic_ns"], "sample begin")
    end = integer(snap["sample_end_monotonic_ns"], "sample end")
    if end <= begin:
        raise ValueError("invalid sample interval")
    rows = {}
    for row in snap["contexts"]:
        key = integer(row["context_id"], "context_id")
        if key in rows:
            raise ValueError("duplicate context")
        checked = {field: integer(row[field], field) for field in FIELDS}
        checked.update(partition_start=integer(row["partition_start"], "partition_start"),
                       partition_columns=integer(row["partition_columns"], "partition_columns"))
        if not checked["partition_columns"] or checked["command_completions"] > checked["command_submissions"]:
            raise ValueError("invalid context counters or partition")
        if checked["errors"]:
            raise ValueError("context reports errors")
        rows[key] = checked
    if not rows:
        raise ValueError("empty context evidence")
    return begin, end, rows


def compare(before, after, workload_start, workload_end):
    b0, b1, base = verify_snapshot(before)
    a0, a1, final = verify_snapshot(after)
    if any(before[k] != after[k] for k in ("origin", "process", "device", "xrt_selector")):
        raise ValueError("snapshot process, device or provenance mismatch")
    start = integer(workload_start, "workload start")
    end = integer(workload_end, "workload end")
    if not b1 <= start < end <= a0:
        raise ValueError("workload not bracketed by both samples")
    if base.keys() != final.keys():
        raise ValueError("context set changed; capture baseline after warmup and keep session alive")
    deltas = []
    for key, old in base.items():
        new = final[key]
        if (old["partition_start"], old["partition_columns"]) != (new["partition_start"], new["partition_columns"]):
            raise ValueError("context partition changed")
        if old["command_submissions"] != old["command_completions"]:
            raise ValueError("baseline has in-flight commands")
        submitted = new["command_submissions"] - old["command_submissions"]
        completed = new["command_completions"] - old["command_completions"]
        if submitted < 0 or completed < 0 or submitted != completed:
            raise ValueError("counter reset or unbalanced commands")
        deltas.append({"context_id": key, "submitted": submitted, "completed": completed})
    if not any(row["completed"] > 0 for row in deltas):
        raise ValueError("no completed XDNA commands during bracket")
    return dict(status="fixture_consistent" if before["origin"] == "synthetic_fixture" else "correlated_counter_activity",
                process=before["process"], device=before["device"], context_deltas=deltas,
                workload_start_monotonic_ns=start, workload_end_monotonic_ns=end,
                npu_only_verified=False, hardware_attestation=False,
                note="Counter correlation only; cannot authenticate supplied snapshots or prove all model operators ran on NPU.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("capture", help="explicit local xrt-smi read-only snapshot")
    capture.add_argument("--bdf", required=True)
    capture.add_argument("--pid", type=int, required=True)
    capture.add_argument("--abi", choices=("format", "json"), required=True)
    capture.add_argument("--output", type=Path, required=True)
    check = commands.add_parser("compare", help="check a bracketed pair without claiming NPU attestation")
    check.add_argument("before", type=Path)
    check.add_argument("after", type=Path)
    check.add_argument("--workload-start-ns", type=int, required=True)
    check.add_argument("--workload-end-ns", type=int, required=True)
    args = parser.parse_args()
    try:
        if args.command == "capture":
            if args.output.exists() or args.output.is_symlink():
                raise ValueError("new output path required")
            snapshot = collect(args.bdf, args.pid, args.abi)
            # O_EXCL and restrictive permissions; do not overwrite existing data.
            fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as file:
                json.dump(snapshot, file, indent=2)
                file.write("\n")
            print("Saved target-only context counters; no hardware attestation.")
        else:
            report = compare(decode(read_json_bytes(args.before)), decode(read_json_bytes(args.after)),
                             args.workload_start_ns, args.workload_end_ns)
            print(json.dumps(report, indent=2))
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, subprocess.SubprocessError) as error:
        print("Evidence unavailable:", error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
