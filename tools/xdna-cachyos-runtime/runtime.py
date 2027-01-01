#!/usr/bin/env python3
"""Read-only CachyOS XDNA preflight; optional offline, local Python 3.12 venv."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import resource
import shutil
import stat
import subprocess
import sys
import venv
import zipfile

EP = "VitisAIExecutionProvider"
RELEASE = "ryzen-ai-1.9.0"
PCI_IDS = {"0x1502", "0x17f0", "0x17f1", "0x17f2", "0x17f3",
           "0x1b0a", "0x1b0b", "0x1b0c"}


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


def version_ok(release):
    version = re.match(r"^(\d+)\.(\d+)", release)
    return bool(version and tuple(map(int, version.groups())) >= (6, 10))


def node_identity(node, sysfs_dev):
    """Match the actual character-device major/minor to its sysfs accel entry."""
    try:
        info = node.stat()
    except OSError:
        return False, None, False
    if not stat.S_ISCHR(info.st_mode):
        return False, None, False
    actual = f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}"
    valid = sysfs_dev is not None and re.fullmatch(r"[0-9]+:[0-9]+", sysfs_dev)
    if not valid:
        return True, actual, False
    major, minor = map(int, sysfs_dev.split(":"))
    return True, actual, actual == f"{major}:{minor}"


def device_info(root=Path("/"), access=os.access):
    devices = []
    for path in sorted((root / "sys/class/accel").glob("accel*")):
        if not re.fullmatch(r"accel\d+", path.name):
            continue
        dev = path / "device"
        vendor, device = read(dev / "vendor"), read(dev / "device")
        link = dev / "driver"
        driver = link.resolve().name if link.is_symlink() else None
        node = root / "dev/accel" / path.name
        sysfs_dev = read(path / "dev")
        is_char, node_dev, matched = node_identity(node, sysfs_dev)
        accessible = matched and access(node, os.R_OK | os.W_OK)
        devices.append(dict(node="/dev/accel/" + path.name, vendor=vendor, device=device,
                            revision=read(dev / "revision"), driver=driver,
                            character_device=is_char, sysfs_device=sysfs_dev, node_device=node_dev,
                            device_number_matches=matched, user_rw=accessible,
                            amdxdna=(vendor == "0x1022" and device in PCI_IDS and driver == "amdxdna")))
    return devices


def preflight(root=Path("/"), release=None, machine=None, access=os.access,
              which=shutil.which, os_name=None):
    release = platform.release() if release is None else release
    machine = platform.machine() if machine is None else machine
    os_name = platform.system() if os_name is None else os_name
    devices = device_info(root, access)
    setup = root / "opt/xilinx/xrt/setup.sh"
    smi = which("xrt-smi")
    if not smi and (root / "opt/xilinx/xrt/bin/xrt-smi").is_file():
        candidate = root / "opt/xilinx/xrt/bin/xrt-smi"
        if access(candidate, os.X_OK):
            smi = str(candidate)
    python312 = sys.version_info[:2] == (3, 12) or bool(which("python3.12"))
    memlock = resource.getrlimit(resource.RLIMIT_MEMLOCK)
    blockers = []
    if os_name != "Linux" or machine != "x86_64":
        blockers.append("AMD 1.9 Linux x86_64 runtime required")
    if not version_ok(release):
        blockers.append("kernel 6.10 or newer required")
    if not any(d["amdxdna"] and d["user_rw"] for d in devices):
        blockers.append("no user-accessible amdxdna character device")
    if not smi:
        blockers.append("xrt-smi not found")
    if not python312:
        blockers.append("Python 3.12 not detected")
    warnings = []
    if memlock != (resource.RLIM_INFINITY, resource.RLIM_INFINITY):
        warnings.append("finite memlock limit; check vendor XDNA guidance if allocation fails")
    if not setup.is_file():
        warnings.append("XRT setup.sh not at vendor default path")
    return dict(kernel=release, machine=machine, system=os_name, os_release=read(root / "etc/os-release"),
                devices=devices, xrt_smi=smi, xrt_setup_exists=setup.is_file(),
                python312_detected=python312, memlock=list(memlock), warnings=warnings,
                blockers=blockers, ready_for_vendor_validation=not blockers,
                npu_inference_verified=False)


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def wheel_info(path):
    # A wheel's tags and provider payload can be checked without importing it.
    with zipfile.ZipFile(path) as wheel:
        names = wheel.namelist()
        metadata = [n for n in names if re.fullmatch(r"[^/]+\.dist-info/METADATA", n)]
        tags = [n for n in names if re.fullmatch(r"[^/]+\.dist-info/WHEEL", n)]
        if len(metadata) != 1 or len(tags) != 1:
            raise ValueError(f"{path.name}: wheel metadata missing or ambiguous")
        for name in metadata + tags:
            if wheel.getinfo(name).file_size > 1024 * 1024:
                raise ValueError(f"{path.name}: unusually large metadata")
        text = wheel.read(metadata[0]).decode("utf-8")
        package = re.search(r"^Name:\s*(\S+)", text, re.MULTILINE)
        tag_lines = [line[5:].strip() for line in wheel.read(tags[0]).decode("utf-8").splitlines()
                     if line.startswith("Tag: ")]
        if not package or not tag_lines:
            raise ValueError(f"{path.name}: no package name or tags")
        pkg = re.sub(r"[-_.]+", "-", package.group(1).lower())
        # Do not mistake Microsoft's generic CPU ORT wheel for AMD's EP.
        # This is deliberately conservative; an alternate official layout
        # can use the AMD installer instead of weakening the gate.
        ep_marker = ("onnxruntime" in pkg and "vitisai" in pkg) or (
            "onnxruntime" in pkg and any(
                n.lower().endswith(".so") and ("vitisai" in n.lower() or "vaip" in n.lower())
                for n in names))
        return dict(package=pkg, tags=tag_lines, vitisai_payload_marker=ep_marker)


def assets(manifest):
    manifest = manifest.resolve()
    data = json.loads(manifest.read_text())
    if data.get("release") != RELEASE or not isinstance(data.get("assets"), list) or not data["assets"]:
        raise ValueError("manifest must identify Ryzen AI 1.9.0 and nonempty assets")
    base = manifest.parent
    seen = set()
    result = []
    for item in data["assets"]:
        rel = Path(item["path"])
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError("asset path must be relative to manifest directory")
        path = (base / rel).resolve()
        if not path.is_relative_to(base) or path in seen or not path.is_file():
            raise ValueError(f"missing, repeated, or external asset: {rel}")
        seen.add(path)
        expected = item["sha256"]
        if not isinstance(expected, str) or not re.fullmatch("[0-9a-f]{64}", expected):
            raise ValueError(f"{rel}: lowercase SHA-256 required")
        if sha256(path) != expected:
            raise ValueError(f"{rel}: SHA-256 mismatch")
        kind = item["kind"]
        if kind == "runtime":
            info = {}
        elif kind == "wheel":
            if path.suffix != ".whl":
                raise ValueError(f"{rel}: wheel required")
            info = wheel_info(path)
        else:
            raise ValueError(f"{rel}: unknown kind")
        result.append(dict(path=str(path), sha256=expected, kind=kind, **info))
    return result


def create_venv(path, verified):
    if sys.version_info[:2] != (3, 12):
        raise ValueError("run this command with CPython 3.12")
    wheels = [item for item in verified if item["kind"] == "wheel"]
    if not any(item["vitisai_payload_marker"] for item in wheels):
        raise ValueError("no AMD VitisAI ORT wheel payload marker; generic CPU ORT forbidden")
    if any("onnxruntime" in item["package"] and not item["vitisai_payload_marker"] for item in wheels):
        raise ValueError("unapproved generic ONNX Runtime wheel in the bundle")
    packages = [item["package"] for item in wheels]
    if len(set(packages)) != len(packages):
        raise ValueError("multiple wheels for one distribution; provide one exact version")
    path.mkdir(parents=False, exist_ok=False)
    # Copy, hash again and install only local, user-supplied verified binaries.
    incoming = path / "verified-wheels"
    incoming.mkdir()
    local = []
    for item in wheels:
        src = Path(item["path"])
        dest = incoming / src.name
        if dest.exists():
            raise ValueError("duplicate wheel filename")
        shutil.copyfile(src, dest)
        if sha256(dest) != item["sha256"]:
            raise ValueError("wheel changed while copying")
        local.append(str(dest.absolute()))
    venv.EnvBuilder(with_pip=True).create(path)
    python = str((path / "bin/python").absolute())
    env = os.environ.copy()
    for key in list(env):
        if key.startswith(("PIP_", "PYTHON")):
            del env[key]
    env["PIP_CONFIG_FILE"] = os.devnull
    subprocess.run([python, "-I", "-m", "pip", "--isolated", "install", "--no-index",
                    "--no-deps", "--no-cache-dir", "--disable-pip-version-check", *local],
                   env=env, check=True)
    subprocess.run([python, "-I", "-m", "pip", "--isolated", "check"], env=env, check=True)
    result = subprocess.run([python, "-I", "-c",
        "import json,onnxruntime as ort; print(json.dumps(ort.get_available_providers()))"],
        env=env, text=True, capture_output=True, check=True)
    providers = json.loads(result.stdout)
    if EP not in providers:
        raise ValueError("installed wheel did not expose VitisAI; no inference attempted")
    return providers


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, help="verify local official artifacts; no downloads")
    parser.add_argument("--create-venv", type=Path, help="explicitly create a new local venv (no sudo/network)")
    args = parser.parse_args()
    if args.create_venv and not args.manifest:
        parser.error("--create-venv requires --manifest")
    try:
        report = preflight()
        if args.manifest:
            report["verified_local_assets"] = assets(args.manifest)
            report["provenance_note"] = "Hashes match supplied manifest; publisher authenticity not independently verified"
        if args.create_venv:
            if report["blockers"]:
                raise ValueError("host preflight blocked: " + "; ".join(report["blockers"]))
            report["registered_providers"] = create_venv(args.create_venv, report["verified_local_assets"])
        print(json.dumps(report, indent=2))
        return 0 if not report["blockers"] else 1
    except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        print("Runtime setup blocked:", error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
