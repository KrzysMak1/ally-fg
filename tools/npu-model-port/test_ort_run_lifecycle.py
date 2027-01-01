"""Test-only ORT native per-run profiling lifecycle, no trained model."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import stat
import subprocess
import tempfile
import time
import unittest
import copy

MAX_PROFILE = 8 << 20
TIMEOUT = 15


def read_trace(path):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_PROFILE:
            raise ValueError("Invalid trace file")
        data = stream.read(info.st_size+1)
        if len(data) != info.st_size:
            raise ValueError("Trace size changed")
    def unique(items):
        obj = dict(items)
        if len(obj) != len(items):
            raise ValueError("Duplicate trace key")
        return obj
    return data, json.loads(data, object_pairs_hook=unique)


def validate_fixture_profile(events):
    # This CPU-only reference validator is exclusively for the embedded Add
    # fixture. Do not use it to admit VitisAI or any production model.
    def interval(event):
        ts, dur = event.get("ts"), event.get("dur")
        if (event.get("ph") != "X" or type(ts) is not int or ts < 0
                or type(dur) is not int or dur <= 0):
            raise ValueError("Invalid trace interval")
        return ts, ts+dur
    if not isinstance(events, list) or not all(isinstance(e, dict) for e in events):
        raise ValueError("Invalid trace events")
    runs, kernels = [], []
    for event in events:
        if event.get("cat") == "Session" and event.get("name") == "model_run":
            runs.append(interval(event))
        elif event.get("cat") == "Node":
            args = event.get("args", {})
            if not isinstance(args, dict):
                raise ValueError("Invalid node evidence")
            if "provider" in args and args["provider"] != "CPUExecutionProvider":
                raise ValueError("Unexpected fixture provider")
            if str(event.get("name","")).endswith("_kernel_time"):
                if (event["name"] != "SyntheticAdd_kernel_time"
                        or args.get("provider") != "CPUExecutionProvider"
                        or args.get("op_name") != "Add"):
                    raise ValueError("Unexpected fixture kernel")
                kernels.append(interval(event))
    if len(runs) != 1 or len(kernels) != 1:
        raise ValueError("Expected exactly one completed fixture run and kernel")
    left, right = runs[0]
    start, end = kernels[0]
    if not left <= start < end <= right:
        raise ValueError("Fixture kernel outside model_run")


def read_line(pipe):
    deadline = time.monotonic()+TIMEOUT
    data = bytearray()
    while len(data) < 64:
        remaining = deadline-time.monotonic()
        if remaining <= 0 or not select.select([pipe], [], [], remaining)[0]:
            raise TimeoutError("Fixture worker timeout")
        chunk = os.read(pipe.fileno(),1)
        if not chunk:
            raise ValueError("Unexpected worker EOF")
        data += chunk
        if chunk == b"\n":
            return bytes(data)
    raise ValueError("Oversized worker message")


def verify_files(root, count, previous):
    paths = sorted(root.iterdir())
    if len(paths) != count:
        raise ValueError("Unexpected trace count")
    result = []
    for i in range(1,count+1):
        matches = [p for p in paths if p.name.startswith(f"run{i}_") and p.suffix==".json"]
        if len(matches) != 1:
            raise ValueError("Missing or duplicate run prefix")
        data, events = read_trace(matches[0])
        validate_fixture_profile(events)
        record = (matches[0].name, hashlib.sha256(data).hexdigest())
        if i <= len(previous) and record != previous[i-1]:
            raise ValueError("Completed trace changed across later runs")
        result.append(record)
    return result


def run_lifecycle(binary, library):
    if not binary.is_absolute() or not library.is_absolute():
        raise ValueError("Trusted absolute binary/library paths required")
    with tempfile.TemporaryDirectory(prefix="allyfg-test-run-profile-") as tmp:
        root = Path(tmp).resolve()
        child = subprocess.Popen([str(binary),"--test-trusted-generic-cpu-reference",str(library),str(root)],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            records=[]
            for i in (1,2):
                if read_line(child.stdout) != f"RUN {i}\n".encode():
                    raise ValueError("Unexpected run marker")
                # Validate each complete file before acknowledging, while the
                # same native session AND corresponding run options are alive.
                records=verify_files(root,i,records)
                child.stdin.write(b"ok\n")
                child.stdin.flush()
            if read_line(child.stdout) != b"DONE\n":
                raise ValueError("Missing completion")
            child.stdin.close()
            if child.wait(timeout=TIMEOUT) != 0:
                raise RuntimeError("Fixture worker failed")
            if child.stdout.read(1):
                raise ValueError("Unexpected worker output")
            records=verify_files(root,2,records)
            print(json.dumps(dict(status="neutral_cpu_reference_per_run_lifecycle",
                                  traces=len(records), profile_sha256=[r[1] for r in records],
                                  same_session=True, verified_before_next_run=True,
                                  hardware_verified=False, streaming_qualified=False)))
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            child.stdin.close()
            child.stdout.close()


class TestNeutralProfileParser(unittest.TestCase):
    def test_completed_single_run(self):
        events = [
            {"cat":"Session","name":"model_run","ph":"X","ts":10,"dur":20},
            {"cat":"Node","name":"SyntheticAdd_kernel_time","ph":"X","ts":12,"dur":6,
             "args":{"provider":"CPUExecutionProvider","op_name":"Add"}},
        ]
        validate_fixture_profile(events)
        broken = [[], events+events, events[:1], events[1:]]
        for field, value in (("ts",100),("dur",0)):
            case = copy.deepcopy(events)
            case[1][field] = value
            broken.append(case)
        case = copy.deepcopy(events)
        case[1]["args"]["provider"] = "VitisAIExecutionProvider"
        broken.append(case)
        for i, rejected in enumerate(broken):
            with self.subTest(case=i), self.assertRaises(ValueError):
                validate_fixture_profile(rejected)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary",required=True,type=Path)
    parser.add_argument("--trusted-generic-cpu-library",required=True,type=Path)
    args=parser.parse_args()
    try:
        run_lifecycle(args.binary,args.trusted_generic_cpu_library)
    except (OSError,ValueError,RuntimeError,TimeoutError,KeyError,TypeError) as error:
        raise SystemExit(f"HOLD: neutral lifecycle fixture ({type(error).__name__})") from None


if __name__=="__main__":
    main()
