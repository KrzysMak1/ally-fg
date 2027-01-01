#!/usr/bin/env python3
"""Read-only GNU version-name availability check for explicit local candidates."""
import argparse
import json
from pathlib import Path
import sys
from elf_audit import inspect, VERSION_NAME, MAX_NEEDED


def canonical(path):
    path = Path(path)
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("explicit canonical absolute ELF paths required")
    return path


def audit_versions(source, candidates):
    if (type(candidates) is not dict or len(candidates)>MAX_NEEDED or
            any(type(n) is not str or not VERSION_NAME.fullmatch(n) for n in candidates)):
        raise ValueError("invalid bounded explicit dependency map")
    source = canonical(source)
    need = inspect(source, versions=True)["version_needed"]
    if set(candidates) != set(need):
        raise ValueError("supply exactly one explicit candidate per version-needed SONAME")
    result = {}
    for soname, versions in sorted(need.items()):
        selected = canonical(candidates[soname])
        info = inspect(selected, versions=True)
        if selected == source or info["soname"] != soname or info["elf_type"] != "ET_DYN" or info["df_1_pie"]:
            raise ValueError("candidate is not matching shared object")
        missing = sorted(set(versions)-set(info["version_defined"]))
        # An internal libc version does not imply a public stable ABI.
        private = [v for v in versions if v.endswith("_PRIVATE")]
        result[soname] = {"required":versions,"missing":missing,"private_versions":private}
    ok = bool(result) and all(not row["missing"] and not row["private_versions"] for row in result.values())
    return {"status":"version_names_present" if ok else "hold",
            "dependencies":result,
            "loader_resolution_verified":False,"symbol_resolution_verified":False,
            "runtime_compatibility_verified":False,"npu_inference_verified":False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("--candidate",action="append",default=[],metavar="SONAME=/absolute/real/file")
    args = parser.parse_args()
    try:
        # Inventory mode only: no candidates means list exact required names.
        if not args.candidate:
            needed = inspect(canonical(args.source),versions=True)["version_needed"]
            print(json.dumps({"status":"inventory_only_hold","version_needed":needed,
                              "loader_resolution_verified":False,"npu_inference_verified":False},indent=2))
            return 3
        candidates={}
        for item in args.candidate:
            name, path = item.split("=",1)
            if name in candidates:
                raise ValueError("duplicate candidate")
            candidates[name]=Path(path)
        result=audit_versions(args.source,candidates)
        print(json.dumps(result,indent=2))
        return 0 if result["status"]=="version_names_present" else 3
    except (OSError,ValueError,TypeError,RuntimeError,UnicodeError):
        print("HOLD: invalid or unavailable ELF version evidence",file=sys.stderr)
        return 3


if __name__=="__main__":
    raise SystemExit(main())
