"""Read-only, targeted XRT/XDNA symbol diagnostic; never load target libraries."""
import argparse
import json
import os
import re
import sys

import elf_audit
import native_env as sdk

SYMBOL=b"_ZN8xrt_core7elf_int18get_partition_sizeERKN3xrt3elfE"
MAX_OUTPUT=16<<20
MAX_SYMBOLS=100000
SONAME=re.compile(r"libxrt_coreutil\.so(?:\.[0-9]+){1,4}\Z")
HEADER=re.compile(rb"Symbol table for image contains ([0-9]+) entries:\Z")
ROW=re.compile(rb"\s*([0-9]+):\s+[0-9a-fA-F]+\s+[0-9]+\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)(?:\s+(.*?))?\s*\Z")
NAME=re.compile(re.escape(SYMBOL)+rb"(?:(@@?)([A-Za-z0-9_.+\-]{1,128}))?(?: \([0-9]+\))?\Z")


def symbol_rows(raw):
    """Only a complete dynamic-image table can answer the narrow question."""
    if type(raw) is not bytes or len(raw)>MAX_OUTPUT:raise ValueError("Invalid dynamic table output")
    lines=iter(line for line in raw.splitlines() if line.strip())
    found=HEADER.fullmatch(next(lines,b""))
    if not found or not 1<=int(found[1])<=MAX_SYMBOLS:
        raise ValueError("Missing or oversized dynamic symbol table")
    count=int(found[1])
    if next(lines,b"").split()!=b"Num: Value Size Type Bind Vis Ndx Name".split():
        raise ValueError("Unexpected dynamic symbol heading")
    selected=[]
    i=-1
    for i,line in enumerate(lines):
        row=ROW.fullmatch(line)
        if not row or int(row[1])!=i or i>=count:
            raise ValueError("Invalid dynamic symbol row")
        name=row[6] or b""
        if name.split(b"@",1)[0].split(b" ",1)[0]!=SYMBOL:continue
        parsed=NAME.fullmatch(name)
        if not parsed:raise ValueError("Unknown target symbol version syntax")
        selected.append((row[2],row[3],row[4],row[5],parsed[1],parsed[2]))
    if i+1!=count:raise ValueError("Incomplete dynamic symbol table")
    return selected


def assess(shim,core):
    # The reported undefined strong symbol is the specific historical break.
    # No general ABI or relocation/dynamic lookup simulation is attempted.
    imported=[r for r in shim if r[3]==b"UND"]
    if not imported:
        return "known_reference_absent"
    if len(imported)!=1 or len(shim)!=1:
        raise ValueError("Ambiguous known symbol references")
    kind,bind,vis,_,mark,version=imported[0]
    if kind not in (b"FUNC",b"NOTYPE") or bind!=b"GLOBAL" or vis!=b"DEFAULT" or mark==b"@@":
        raise ValueError("Unsupported known symbol reference")
    matches=[]
    for r in core:
        typ,binding,visibility,section,export_mark,export_version=r
        if (section==b"UND" or not section.isdigit() or typ!=b"FUNC" or
                binding not in (b"GLOBAL",b"WEAK") or visibility not in (b"DEFAULT",b"PROTECTED")):
            continue
        if (version is not None and version==export_version or
                version is None and export_mark in (None,b"@@")):
            matches.append(r)
    if len(matches)>1:raise ValueError("Ambiguous known export candidates")
    return "known_symbol_candidate_present" if matches else "known_symbol_candidate_missing"


def check(readelf,readelf_sha,shim,shim_sha,coreutil,core_sha):
    roles={"readelf":(readelf,readelf_sha),"shim":(shim,shim_sha),"coreutil":(coreutil,core_sha)}
    def pins():return {name:sdk.file_pin(dict(path=path,sha256=sha)) for name,(path,sha) in roles.items()}
    pinned=pins()
    if len({x[2][:2] for x in pinned.values()})!=3 or not os.access(pinned["readelf"][1],os.X_OK):
        raise ValueError("Distinct pinned tool and libraries required")
    shim_file=pinned["shim"][1];core_file=pinned["coreutil"][1]
    src=elf_audit.inspect(shim_file,versions=True);dst=elf_audit.inspect(core_file,versions=True)
    if (src["elf_type"]!="ET_DYN" or dst["elf_type"]!="ET_DYN" or src["df_1_pie"] or dst["df_1_pie"] or
            not SONAME.fullmatch(dst["soname"] or "") or dst["soname"] not in src["needed"]):
        raise ValueError("Selected shim does not directly need selected XRT coreutil SONAME")
    # Use trusted local GNU readelf as a static parser, not ldd, ld.so,
    # dlopen, or execution of either target. -D uses the dynamic image table.
    env={"LANG":"C","LC_ALL":"C","PATH":"/usr/bin:/bin"}
    def rows(path):
        raw=sdk.run_bounded([str(pinned["readelf"][1]),"-DsW",str(path)],env,30,
                            max_output=MAX_OUTPUT,reject_stderr=True)
        return symbol_rows(raw)
    status=assess(rows(shim_file),rows(core_file))
    if pins()!=pinned:raise ValueError("Readelf or selected ELF files changed")
    return dict(status=status,known_symbol=SYMBOL.decode("ascii"),
                pinned_sha256={k:v[3] for k,v in pinned.items()},direct_needed_soname=dst["soname"],
                loader_resolution_verified=False,full_abi_verified=False,
                runtime_loaded=False,device_verified=False,hardware_verified=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for role in ("readelf","shim","coreutil"):
        parser.add_argument("--"+role,required=True)
        parser.add_argument("--"+role+"-sha256",required=True)
    args=parser.parse_args()
    try:
        report=check(args.readelf,args.readelf_sha256,args.shim,args.shim_sha256,args.coreutil,args.coreutil_sha256)
        print(json.dumps(report,indent=2,sort_keys=True))
    except Exception:
        print("HOLD: targeted XRT symbol inspection failed",file=sys.stderr)
        return 1
    return 1 if report["status"]=="known_symbol_candidate_missing" else 0


if __name__=="__main__":sys.exit(main())
