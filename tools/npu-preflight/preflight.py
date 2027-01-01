"""Read-only Linux inventory for the AllyFG v4 ORT path. Python 3.9+.

Exit 0 means the requested inventory is present, 1 means evidence is missing.
No device opens, session creation, provider loading or CPU fallback.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import sys

# Linux drivers/accel/amdxdna/amdxdna_pci_drv.c. IDs alone don't qualify revisions.
IDS = {"0x1502", "0x17f0", "0x17f1", "0x17f2", "0x17f3"}
CONTEXTS = ("v4_enc_ctx.onnx", "v4_coarse_ctx.onnx", "v4_ref4_ctx.onnx")
LIBS = {
    "xrt": ("libxrt_coreutil",),
    "xdna_shim": ("libxrt_driver_xdna", "libxrt_driver_amdxdna"),
    "ort": ("libonnxruntime",),
    "vitisai": ("libonnxruntime_providers_vitisai", "libonnxruntime_vitisai_ep"),
}


def read(path):
    try:
        return path.read_text().strip().lower()
    except OSError:
        return None


def access(node, expected):
    try:
        info = node.stat()
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "stat_failed"
    if not stat.S_ISCHR(info.st_mode):
        return "not_character_device"
    if expected != f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}":
        return "device_number_unverified"
    return "rw" if os.access(node, os.R_OK | os.W_OK) else "permission_denied"


def devices(root):
    pci = root / "sys/bus/pci/devices"
    entries = sorted((root / "sys/class/accel").glob("accel[0-9]*"))
    for path in sorted(pci.glob("*")):
        device = read(path / "device")
        bound = (path / "driver").resolve().name == "amdxdna"
        if not bound and (read(path / "vendor") != "0x1022" or device not in IDS):
            continue
        nodes = {}
        for entry in entries:
            if (entry / "device").resolve() == path.resolve():
                node = root / "dev/accel" / entry.name
                nodes[str(node)] = access(node, read(entry / "dev"))
        yield dict(pci=path.name, device=device, revision=read(path / "revision"),
                   amdxdna_bound=bound, nodes=nodes)


def libraries(dirs):
    # Filename evidence only. Do not execute code from the search path.
    for key, names in LIBS.items():
        matches = []
        for directory in dirs:
            for name in names:
                for path in sorted(directory.glob(name + ".so*")):
                    suffix = path.name[len(name + ".so"):]
                    if suffix and not suffix.startswith("."):
                        continue
                    if path.is_file() and os.access(path, os.R_OK):
                        matches.append(str(path))
        yield key, matches


def fingerprint(path):
    try:
        if not path.is_file():
            return {"status": "missing_or_inaccessible"}
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
            size = stream.tell()
        return dict(status="present" if size else "empty", bytes=size,
                    sha256=digest.hexdigest())
    except OSError as exc:
        return {"status": "read_error", "error": str(exc)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, help="inventory local v4 contexts")
    parser.add_argument("--lib-dir", type=Path, action="append", default=[],
                        help="additional library directory (repeatable)")
    parser.add_argument("--root", type=Path, default=Path("/"),
                        help="synthetic sys/dev fixture root, ignore host library paths")
    args = parser.parse_args()
    fixture = args.root != Path("/")
    dirs = list(args.lib_dir)
    if not fixture:
        dirs.extend(Path(p) for p in os.getenv("LD_LIBRARY_PATH", "").split(":") if p)
        dirs.extend(map(Path, ["/opt/xilinx/xrt/lib", "/usr/lib/x86_64-linux-gnu",
                               "/usr/lib64", "/usr/lib", "/usr/local/lib"]))
    hardware = list(devices(args.root))
    module = (args.root / "sys/module/amdxdna").is_dir()
    bound = any(d["amdxdna_bound"] for d in hardware)
    accessible = any(d["amdxdna_bound"] and "rw" in d["nodes"].values()
                     for d in hardware)
    libs = dict(libraries(dirs))
    models = None
    missing = [key for key, paths in libs.items() if not paths]
    if not accessible:
        missing.append("rw_bound_amdxdna_device")
    if args.models:
        models = {name: fingerprint(args.models / name) for name in CONTEXTS}
        missing.extend(k for k, v in models.items() if v["status"] != "present")
    print(json.dumps(dict(
        fixture=fixture, kernel=None if fixture else platform.release(),
        pci_candidates=hardware, driver_observed=module or bound,
        accessible_by_mode_and_acl=accessible, library_candidates=libs,
        search_dirs=list(map(str, dirs)),
        xrt_smi=None if fixture else shutil.which("xrt-smi"),
        context_directory=str(args.models) if args.models else None,
        contexts=models, provenance="unverified", context_compatibility="untested",
        provider_load="untested", inference="untested", missing_evidence=missing,
    ), indent=2))
    return int(bool(missing))


if __name__ == "__main__":
    sys.exit(main())
