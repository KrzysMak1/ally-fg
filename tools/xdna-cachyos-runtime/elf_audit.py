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


VERNEED, VERNEEDNUM = 0x6ffffffe, 0x6fffffff
VERDEF, VERDEFNUM = 0x6ffffffc, 0x6ffffffd
VERSION_NAME = re.compile(r"[A-Za-z0-9._+\-]{1,128}\Z")


def elf_name_hash(name):
    value = 0
    for byte in name.encode("ascii"):
        value = (value << 4) + byte
        high = value & 0xf0000000
        if high:
            value ^= high >> 24
        value &= ~high
    return value


def validated_load_mapper(segments, file_size):
    """Return unique actual file-backed virtual span mapping for version audit."""
    maximum = (1 << 64)-1
    loads = [p for p in segments if p[0] == 1]
    if not loads:
        raise ValueError("no load segments")
    for p in loads:
        off, addr, filesz, memsz, align = p[2],p[3],p[5],p[6],p[7]
        if (filesz > memsz or off > file_size or filesz > file_size-off or
                memsz > maximum-addr or
                (align > 1 and (align & (align-1) or off % align != addr % align))):
            raise ValueError("invalid load segment")
    def mapped(address, size):
        if not 0 <= address <= maximum or not 1 <= size <= maximum-address:
            raise ValueError("invalid virtual span")
        end = address+size
        # A partial overlap with another LOAD is ambiguous too, even if
        # both map the same file offset or overlap only zero-fill memory.
        touching = [p for p in loads if p[6] and p[3] < end and address < p[3]+p[6]]
        if len(touching) != 1:
            raise ValueError("ambiguous/unmapped virtual span")
        p = touching[0]
        if not p[3] <= address or end > p[3]+p[5]:
            raise ValueError("virtual span not entirely file-backed")
        return p[2]+address-p[3], p[3]+p[5]
    return mapped


def version_metadata(read, mapped, single, string, needed):
    """Bounded GNU Verneed/Verdef dynamic chains, not symbol resolution."""
    count = 0
    def table(pointer_tag, count_tag):
        addr, num = single(pointer_tag, True), single(count_tag, True)
        if addr is None and num is None:
            return None, 0
        if addr is None or num is None or not 1 <= num <= MAX_ENTRIES:
            raise ValueError("invalid version table dynamic tags")
        _, end = mapped(addr,1)
        return (addr,end), num

    def unpack(bounds, offset, fmt):
        nonlocal count
        count += 1
        size = struct.calcsize(fmt)
        if count > MAX_ENTRIES or offset < bounds[0] or offset + size > bounds[1]:
            raise ValueError("version record bound")
        file_offset,_ = mapped(offset,size)
        return struct.unpack(fmt, read(file_offset,size))

    def name(index):
        result = string(index)
        if not VERSION_NAME.fullmatch(result):
            raise ValueError("invalid bounded version name")
        return result

    def step(offset, delta, minimum, limit):
        if delta < minimum or delta % 4 or offset + delta >= limit:
            raise ValueError("invalid version-chain offset")
        return offset + delta

    requirements = {}
    indices = set()
    bounds, num = table(VERNEED, VERNEEDNUM)
    if bounds:
        pos = bounds[0]
        for i in range(num):
            revision, naux, file, aux, nxt = unpack(bounds,pos,"<HHIII")
            dependency = name(file)
            if revision != 1 or not 1 <= naux <= MAX_ENTRIES or dependency not in needed or dependency in requirements:
                raise ValueError("invalid version requirement")
            last = i == num-1
            if (nxt == 0) != last:
                raise ValueError("version requirement chain count mismatch")
            end = bounds[1] if last else step(pos,nxt,16,bounds[1])
            aux_pos = step(pos,aux,16,end)
            values = set()
            for j in range(naux):
                if aux_pos + 16 > end:
                    raise ValueError("version auxiliary overlaps requirement")
                h, flags, index, string_idx, aux_next = unpack(bounds,aux_pos,"<IHHII")
                value = name(string_idx)
                if flags & ~2 or not 2 <= index < 0x8000 or index in indices or value in values or elf_name_hash(value) != h:
                    raise ValueError("invalid version auxiliary")
                indices.add(index)
                values.add(value)
                if (aux_next == 0) != (j == naux-1):
                    raise ValueError("version auxiliary count mismatch")
                if aux_next:
                    aux_pos = step(aux_pos,aux_next,16,end)
            requirements[dependency] = sorted(values)
            pos = end

    definitions = set()
    primary_names = set()
    bounds, num = table(VERDEF, VERDEFNUM)
    if bounds:
        pos = bounds[0]
        for i in range(num):
            revision, flags, index, naux, h, aux, nxt = unpack(bounds,pos,"<HHHHIII")
            if (revision != 1 or flags & ~3 or not 1 <= index < 0x8000 or index in indices or
                    bool(flags & 1) != (index == 1) or not 1 <= naux <= MAX_ENTRIES):
                raise ValueError("invalid version definition")
            indices.add(index)
            last = i == num-1
            if (nxt == 0) != last:
                raise ValueError("version definition chain count mismatch")
            end = bounds[1] if last else step(pos,nxt,20,bounds[1])
            aux_pos = step(pos,aux,20,end)
            for j in range(naux):
                if aux_pos + 8 > end:
                    raise ValueError("definition auxiliary overlaps record")
                string_idx, aux_next = unpack(bounds,aux_pos,"<II")
                value = name(string_idx)
                if j == 0:
                    if value in primary_names or elf_name_hash(value) != h:
                        raise ValueError("invalid primary version definition")
                    primary_names.add(value)
                    if not flags & 1:
                        definitions.add(value)
                if (aux_next == 0) != (j == naux-1):
                    raise ValueError("definition auxiliary count mismatch")
                if aux_next:
                    aux_pos = step(aux_pos,aux_next,8,end)
            pos = end
    return dict(version_needed=requirements, version_defined=sorted(definitions))


def inspect(path, *, versions=False):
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
        mapped = validated_load_mapper(segments,info.st_size) if versions else None
        dynamic = [p for p in segments if p[0] == 2]
        if len(dynamic) != 1:
            raise ValueError("expected one PT_DYNAMIC segment")
        p = dynamic[0]
        if p[5] % 16 or not 1 <= p[5]//16 <= MAX_ENTRIES:
            raise ValueError("invalid dynamic table size")
        if versions and (p[5]>p[6] or p[6]>(1<<64)-1-p[3] or mapped(p[3],p[5])[0]!=p[2]):
            raise ValueError("PT_DYNAMIC is not mapped at declared offset")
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
        if versions:
            string_offset,_ = mapped(address,size)
        else:
            offsets = [p[2]+address-p[3] for p in segments
                       if p[0] == 1 and p[3] <= address and address+size <= p[3]+p[5]]
            if len(set(offsets)) != 1 or not offsets:
                raise ValueError("unmapped or ambiguous dynamic string table")
            string_offset=offsets[0]
        strings = read(string_offset, size)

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
        result = dict(needed=[string(x) for x in tags.get(1, [])],
                      soname=optional(14), rpath=optional(15), runpath=optional(29),
                      elf_type="ET_DYN" if h[1]==3 else "ET_EXEC",
                      df_1_pie=bool((single(0x6ffffffb,True) or 0) & 0x08000000),
                      bytes=info.st_size)
        if versions:
            result.update(version_metadata(read,mapped,single,string,result["needed"]))
            def identity(st):
                return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
            if identity(info) != identity(os.fstat(file.fileno())) or identity(info) != identity(path.stat()):
                raise ValueError("ELF changed during version inspection")
        return result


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
