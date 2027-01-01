"""Explicit neutral benchmark interpreter wrapper; never a production launcher."""
import functools
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time

# Invoked by generated absolute trusted local wrapper, never via stock path.
repo, output, mode, old_script, *args = sys.argv[1:]
if mode not in ("cold", "warm"):
    raise SystemExit("invalid neutral benchmark mode")
script = Path(old_script)
if script.name not in ("neutral_native.py", "neutral_supervisor.py") or script.parent.name != "tests":
    raise SystemExit("not a neutral fixture")
target = Path(repo) / "tools/rs01-controller/tests" / script.name
if script.name == "neutral_native.py":
    os.execv(sys.executable, [sys.executable, str(target), *args])
if len(args) != 3 or args[1] != "--dual-owner" or args[0] != "normal":
    raise SystemExit("not normal neutral fixture")
for path in args[2].split(os.pathsep):
    if path:
        sys.path.insert(0, path)
sys.path.insert(0, str(Path(repo) / "tools/npu-model-port"))
import supervisor_control as sc
import native_rife_stream as native
import rife_verified_stream as result

metrics = {}
def instrument(obj, name, label):
    original = getattr(obj, name)
    @functools.wraps(original)
    def measured(*a, **kw):
        start = time.monotonic_ns()
        try:
            return original(*a, **kw)
        finally:
            metrics.setdefault(label, []).append(time.monotonic_ns() - start)
    setattr(obj, name, measured)

instrument(sc, "_arrays", "input_arrays")
instrument(native, "run_pair_until", "native_roundtrip_total")
instrument(native, "input_bytes", "input_validation_copy")
instrument(native, "read_until", "native_read")
instrument(native, "write_until", "native_write")
instrument(native, "validate_candidate", "candidate_validation")
instrument(result, "_encode", "encode")
instrument(result.PrivateResultStream, "_write", "result_write")
instrument(result.PrivateResultStream, "_commit_receipt", "receipt_commit")
original_status = sc._status
def status(fd, header, *a, **kw):
    if int.from_bytes(header[6:8], "little") == sc.ADMITTED and mode == "warm":
        # Real report_summary imports midpoint (NumPy + Python ORT) after
        # native attachment, before ADMITTED. Neutral mock deliberately
        # bypasses report parsing, leaving imports on first pair otherwise.
        start = time.monotonic_ns()
        import midpoint  # noqa: F401; import only, no model/session
        metrics["admission_import"] = [time.monotonic_ns() - start]
    return original_status(fd, header, *a, **kw)
sc._status = status
sys.argv = [str(target), *args]
try:
    runpy.run_path(str(target), run_name="__main__")
finally:
    # Metadata only, after fixture closes the private protocol. Exclusive
    # per-child file in caller-created private benchmark output directory.
    # PID alone is not unique across PID namespaces or later runs.
    # Exclusive random suffix keeps reused output roots from falsely
    # changing the fixture's terminal result due to a log-name collision.
    fd, _ = tempfile.mkstemp(prefix=f"{mode}-{os.getpid()}-", suffix=".json", dir=output)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        json.dump(metrics, file, sort_keys=True)
