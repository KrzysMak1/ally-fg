"""Bounded Linux DualPyr 2X diagnostic. No model fallback."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess as sp
import sys
import time

TOOLS = Path(__file__).resolve().parents[1]
MODULES = ("vs_main", "ps_downscale", "ps_dualpyr_4tap")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_shaders(directory):
    report = json.loads((directory / "manifest.json").read_text())
    if (report["target"] != "vulkan1.1" or
            report["source_sha256"] != digest(TOOLS.parent / "src/shaders_dualpyr.hlsl")):
        raise ValueError("shader manifest target or source mismatch")
    for name in MODULES:
        module = directory / (name + ".spv")
        if not module.is_file() or not 20 <= module.stat().st_size <= 16 << 20:
            raise ValueError(f"invalid shader size: {name}")
        if report["modules"][name]["sha256"] != digest(module):
            raise ValueError(f"shader digest mismatch: {name}")


def gate(command, key, timeout):
    result = sp.run(command, stdin=sp.DEVNULL, stdout=sp.PIPE, timeout=timeout)
    report = json.loads(result.stdout)
    if result.returncode or report.get(key) is not True:
        details = report.get("missing_evidence") or report.get("errors")
        raise RuntimeError(f"{key} failed: {details or 'admission refused'}")


def pipeline(source, controller, receiver, timeout=360):
    children = {}

    def spawn(name, command, stdin, stdout):
        child = sp.Popen(command, stdin=stdin, stdout=stdout, start_new_session=True)
        children[name] = child
        return child

    complete = False
    deadline = time.monotonic() + timeout
    try:
        producer = spawn("source", source, sp.DEVNULL, sp.PIPE)
        with producer.stdout:
            native = spawn("controller", controller, producer.stdout,
                           sp.PIPE if receiver else None)
        # The receiver has a short process alarm. Start it on first output.
        pending = receiver
        while True:
            statuses = {name: p.poll() for name, p in children.items()}
            for name, code in statuses.items():
                if code:
                    raise RuntimeError(f"{name} exited {code}")
            if not pending and None not in statuses.values():
                complete = True
                return
            if time.monotonic() >= deadline:
                raise TimeoutError("pipeline deadline")
            if pending:
                if select.select([native.stdout], [], [], 0.02)[0]:
                    with native.stdout:
                        spawn("receiver", receiver, native.stdout, sp.DEVNULL)
                    pending = None
            else:
                time.sleep(0.02)
    finally:
        for p in children.values():
            if p.stdout:
                p.stdout.close()
        # The controller's group also contains its worker.
        for sig in (() if complete else (signal.SIGTERM, signal.SIGKILL)):
            for p in children.values():
                try:
                    os.killpg(p.pid, sig)
                except ProcessLookupError:
                    pass
            for p in children.values():
                try:
                    p.wait(timeout=1)
                except sp.TimeoutExpired:
                    pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--python", required=True, type=Path, help="trusted AMD Python")
    parser.add_argument("--models", required=True, type=Path)
    parser.add_argument("--shaders", required=True, type=Path)
    parser.add_argument("--run-trusted-linux-contexts", required=True, action="store_true")
    parser.add_argument("--trust-shaders", required=True, action="store_true")
    parser.add_argument("--count", type=int, default=3)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--portal", action="store_true", help="share one monitor, metadata only")
    mode.add_argument("--window", action="store_true", help="fixture only, AF02 receiver")
    a = parser.parse_args(argv)
    if not 1 <= a.count <= 120:
        parser.error("count must be 1..120")
    for path in (a.python, a.models, a.shaders):
        if not path.is_absolute():
            parser.error("use absolute trusted paths")
    npu = TOOLS / "npu-preflight"
    prefix = [a.python, "-B"]
    models = ["--models", a.models]
    gate(prefix + [npu / "preflight.py", *models], "accessible_by_mode_and_acl", 60)
    validate_shaders(a.shaders)
    binary = TOOLS / "dualpyr-native-pipeline/target/release/ally-dualpyr-native-pipeline"
    receiver = [TOOLS / "linux-present/.build/receive", "--window", str(a.count)] if a.window else None
    worker = npu / "dualpyr_worker.py"
    if not worker.is_file() or not a.models.is_dir():
        raise ValueError("missing worker or model directory")
    for program in [binary] + ([receiver[0]] if receiver else []):
        if not program.is_file() or not os.access(program, os.X_OK):
            raise ValueError(f"build required: {program}")
    gate(prefix + [npu / "validate_provider.py", *models, "--init-trusted-linux-sessions"],
         "sessions_admitted", 180)
    count = ["--count", str(a.count)]
    source = [sys.executable, "-B", TOOLS / "linux-capture/frame_stream.py",
              "portal" if a.portal else "fixture", *count]
    if a.portal:
        source.extend(["--seconds", "30"])
    controller = [binary, *count, "--python", a.python, "--worker", worker, *models,
                  "--shaders", a.shaders, "--run-trusted-linux-contexts", "--trust-shaders"]
    if receiver:
        controller.append("--output-af02")
    pipeline(source, controller, receiver)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, sp.TimeoutExpired) as error:
        sys.exit(f"launcher: {error}")
