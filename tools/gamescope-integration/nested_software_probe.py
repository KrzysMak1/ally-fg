#!/usr/bin/env python3
"""Explicit trusted Lavapipe capability probe; no session/device connection."""
import argparse
import json
import os
import re
import stat
from pathlib import Path
import subprocess
import sys


def unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise ValueError(f"Duplicate ICD JSON key: {key}")
        result[key]=value
    return result


def invalid_constant(value):
    raise ValueError(f"Invalid ICD JSON constant: {value}")


def software_manifest(path):
    resolved=Path(path).resolve(strict=True)
    if ":" in str(resolved) or "\n" in str(resolved) or resolved.suffix!=".json":
        raise ValueError("Expected one absolute ICD JSON manifest, not a path list")
    # Open nonblocking before inspecting the same FD. Opening a FIFO normally
    # hangs before the child's timeout applies. O_NOFOLLOW rejects a changed
    # final symlink; this is a local trusted-path check, not a hostile FS sandbox.
    fd=os.open(resolved,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC|os.O_NOFOLLOW)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("ICD manifest must be a regular file")
        if info.st_size>65536:
            raise ValueError("ICD manifest too large")
        data=bytearray()
        while len(data)<65537:
            chunk=os.read(fd,65537-len(data))
            if not chunk:
                break
            data.extend(chunk)
        if len(data)>65536:
            raise ValueError("ICD manifest too large")
    finally:
        os.close(fd)
    try:
        config=json.loads(data,object_pairs_hook=unique_object,parse_constant=invalid_constant)
    except RecursionError as exc:
        raise ValueError("ICD JSON nesting too deep") from exc
    if (not isinstance(config,dict) or set(config)!={"file_format_version","ICD"}
            or config["file_format_version"] not in ("1.0.0","1.0.1")
            or not isinstance(config["ICD"],dict)):
        raise ValueError("Malformed ICD manifest")
    icd=config["ICD"]
    if (not set(icd)<={"library_path","api_version","library_arch","is_portability_driver"}
            or not isinstance(icd.get("api_version"),str)
            or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",icd["api_version"])
            or ("library_arch" in icd and icd["library_arch"] not in ("32","64"))
            or ("is_portability_driver" in icd and type(icd["is_portability_driver"]) is not bool)):
        raise ValueError("Malformed ICD driver fields")
    library=icd.get("library_path")
    if (not isinstance(library,str) or "\0" in library
            or Path(library).name not in ("libvulkan_lvp.so","libvulkan_lvp.so.1")):
        raise ValueError("Only a trusted installed/extracted Lavapipe ICD is accepted")
    return resolved


def probe_environment(manifest,environ=None):
    env=dict(os.environ if environ is None else environ)
    # Force exactly one driver; don't inherit implicit display or layer state.
    for key in ("VK_ICD_FILENAMES","VK_ADD_DRIVER_FILES","VK_LOADER_DRIVERS_SELECT",
                "VK_LOADER_DRIVERS_DISABLE","VK_INSTANCE_LAYERS","VK_LAYER_PATH",
                "VK_ADD_LAYER_PATH","VK_LOADER_LAYERS_ENABLE","VK_LOADER_LAYERS_ALLOW",
                "DISPLAY","WAYLAND_DISPLAY","WAYLAND_SOCKET"):
        env.pop(key,None)
    env.update(VK_DRIVER_FILES=str(manifest),VK_ICD_FILENAMES=str(manifest),
               VK_LOADER_LAYERS_DISABLE="~implicit~",
               ALLYFG_EXPLICIT_SOFTWARE_PROBE="1")
    return env


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--icd",required=True,help="trusted local Lavapipe ICD JSON")
    parser.add_argument("--probe",required=True,help="locally built nested_software_probe.c executable")
    parser.add_argument("--verify-create",action="store_true",help="also try CPU logical-device extension admission")
    args=parser.parse_args()
    try:
        if os.geteuid()==0 or os.getuid()!=os.geteuid() or os.getgid()!=os.getegid():
            raise ValueError("Run as an ordinary unprivileged user; elevated loaders may ignore driver overrides")
        manifest=software_manifest(args.icd)
        binary=Path(args.probe).resolve(strict=True)
        cmd=[str(binary)]
        if args.verify_create:
            cmd.append("--verify-create")
        result=subprocess.run(cmd,env=probe_environment(manifest),check=False,timeout=20)
        return result.returncode
    except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
        print(f"Software probe refused/failed: {exc}",file=sys.stderr)
        return 2


if __name__=="__main__":
    sys.exit(main())
