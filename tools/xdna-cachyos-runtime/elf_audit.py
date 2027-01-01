"""Read-only ELF64 x86-64 direct dependency candidate audit, not a loader."""
import argparse
import json
import os
import re
from pathlib import Path
import stat
import struct
import sys

MAX_ENTRIES = 4096
MAX_STRINGS = 1024 * 1024
MAX_NEEDED = 128
MAX_STRING_LENGTH = 4096
MAX_SEARCH_ENTRIES = 128
MAX_PROBES = 4096
MAX_CANDIDATES = 256


def inspect(path):
    path = Path(path)
    # O_NONBLOCK prevents a swapped FIFO from blocking; reject special files.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("not a regular ELF file")

        def read(off, size):
            if off < 0 or size < 0 or off + size > info.st_size:
                raise ValueError("ELF data outside file")
            file.seek(off)
            data = file.read(size)
            if len(data) != size:
                raise ValueError("short ELF read")
            return data

        h = struct.unpack("<16sHHIQQQIHHHHHH", read(0, 64))
        if h[0][:7] != b"\x7fELF\x02\x01\x01" or h[1] not in (2, 3) or h[2] != 62 or h[3] != 1:
            raise ValueError("expected little-endian x86-64 ELF executable/shared object")
        if h[9] != 56 or not 1 <= h[10] <= MAX_ENTRIES:
            raise ValueError("unsupported program header table")
        segments = [struct.unpack("<IIQQQQQQ", read(h[5]+i*56, 56)) for i in range(h[10])]
        dynamic = [p for p in segments if p[0] == 2]
        if len(dynamic) != 1:
            raise ValueError("expected one PT_DYNAMIC segment")
        p = dynamic[0]
        if p[5] % 16 or not 1 <= p[5]//16 <= MAX_ENTRIES:
            raise ValueError("invalid dynamic table size")
        tags = {}
        for tag, value in struct.iter_unpack("<qQ", read(p[2], p[5])):
            if tag == 0:
                break
            tags.setdefault(tag, []).append(value)
        else:
            raise ValueError("unterminated dynamic table")
        def single(tag, optional=False):
            values = tags.get(tag, [])
            if optional and not values:
                return None
            if len(values) != 1:
                raise ValueError("missing or ambiguous dynamic tag")
            return values[0]
        if len(tags.get(1, [])) > MAX_NEEDED:
            raise ValueError("needed entry bound exceeded")
        address, size = single(5), single(10)
        if not 1 <= size <= MAX_STRINGS:
            raise ValueError("invalid dynamic string table size")
        offsets = [p[2]+address-p[3] for p in segments
                   if p[0] == 1 and p[3] <= address and address+size <= p[3]+p[5]]
        if len(set(offsets)) != 1 or not offsets:
            raise ValueError("unmapped or ambiguous dynamic string table")
        strings = read(offsets[0], size)

        def string(offset):
            if offset >= len(strings):
                raise ValueError("dynamic string outside table")
            end = strings.find(b"\0", offset, min(len(strings), offset+MAX_STRING_LENGTH+1))
            if end < 0:
                raise ValueError("unterminated or oversized dynamic string")
            return strings[offset:end].decode("utf-8", errors="strict")

        def optional(tag):
            n = single(tag, True)
            return string(n) if n is not None else None
        return dict(needed=[string(x) for x in tags.get(1, [])],
                    soname=optional(14), rpath=optional(15), runpath=optional(29),
                    elf_type="ET_DYN" if h[1]==3 else "ET_EXEC",
                    df_1_pie=bool((single(0x6ffffffb,True) or 0) & 0x08000000),
                    bytes=info.st_size)


def audit(path, dirs):
    path = Path(path).resolve(strict=True)
    source = inspect(path)
    if len(dirs) > 64:
        raise ValueError("maximum 64 explicit search directories")
    search = []
    unresolved = []
    embedded = source["runpath"] if source["runpath"] is not None else source["rpath"]
    if len(dirs) + (embedded.count(":")+1 if embedded is not None else 0) > MAX_SEARCH_ENTRIES:
        raise ValueError("search entry bound exceeded")
    entries = [str(d) for d in dirs] + (embedded.split(":") if embedded is not None else [])
    for entry in entries:
        if not entry:
            unresolved.append("<empty search entry / current working directory>")
            continue
        if len(entry) > MAX_STRING_LENGTH:
            raise ValueError("search path length bound exceeded")
        origin = str(path.parent)
        token = re.compile(r"\$\{ORIGIN\}|\$ORIGIN(?![A-Za-z0-9_])")
        expanded_len = len(entry) + sum(len(origin)-(m.end()-m.start()) for m in token.finditer(entry))
        if expanded_len > MAX_STRING_LENGTH:
            raise ValueError("expanded search path length bound exceeded")
        entry = token.sub(lambda _: origin, entry)
        if len(entry) > MAX_STRING_LENGTH:
            raise ValueError("expanded search path length bound exceeded")
        if "$" in entry or not Path(entry).is_absolute():
            unresolved.append(entry)
            continue
        d = Path(entry).resolve()
        if len(str(d)) > MAX_STRING_LENGTH:
            raise ValueError("resolved search path length bound exceeded")
        if d not in search:
            search.append(d)
    if len(search) * len(source["needed"]) > MAX_PROBES:
        raise ValueError("candidate probe bound exceeded")
    cache = {}
    dependencies = []
    for name in source["needed"]:
        candidates = []
        seen = set()
        # DT_NEEDED containing a slash has special loader semantics; do not
        # reinterpret as a basename or expand environment tokens.
        if name and "/" not in name and "$" not in name and name not in (".",".."):
            for d in search:
                candidate = d / name
                try:
                    if not stat.S_ISREG(candidate.stat().st_mode):
                        continue
                except FileNotFoundError:
                    continue
                actual = candidate.resolve()
                if actual in seen:
                    continue
                seen.add(actual)
                item = dict(path=str(actual), search_directory=str(d))
                if actual not in cache:
                    if len(cache) >= MAX_CANDIDATES:
                        raise ValueError("unique candidate inspection bound exceeded")
                    try:
                        metadata = inspect(actual)
                        cache[actual] = {k:metadata[k] for k in ("soname","elf_type","df_1_pie")}
                    except (ValueError,OSError,RuntimeError) as exc:
                        cache[actual] = {"error": str(exc)}
                item.update(cache[actual])
                if "error" not in item:
                    item["soname_mismatch"] = item["soname"] not in (None,name)
                    if item["elf_type"] != "ET_DYN" or item["df_1_pie"]:
                        item["error"] = "candidate is executable or DF_1_PIE, not an ordinary shared object"
                candidates.append(item)
        dependencies.append(dict(name=name,candidates=candidates,ambiguous=len(candidates)>1))
    return dict(path=str(path),source=source,search_directories=[str(d) for d in search],
                unresolved_search_entries=unresolved,dependencies=dependencies,
                loader_resolution_verified=False,npu_inference_verified=False,
                note="Explicit directories and object-local RPATH/RUNPATH candidates only; no loader/cache/transitive or symbol-version resolution.")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf",type=Path)
    parser.add_argument("--lib-dir",type=Path,action="append",default=[])
    args=parser.parse_args()
    try:
        report=audit(args.elf,args.lib_dir)
        print(json.dumps(report,indent=2))
        return int(bool(report["unresolved_search_entries"] or any(
            not d["candidates"] or d["ambiguous"] or any(c.get("error") or c.get("soname_mismatch") for c in d["candidates"])
            for d in report["dependencies"])))
    except (ValueError,OSError,RuntimeError) as exc:
        print(f"ELF audit blocked: {exc}",file=sys.stderr)
        return 1


if __name__=="__main__":
    sys.exit(main())
