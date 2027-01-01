#!/usr/bin/env python3
"""Stage a trusted retained Stage 0–7/8/9 Gamescope build, never install or run it."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"xdna-cachyos-runtime"))
from elf_audit import inspect as inspect_elf

UPSTREAM="7b1e43e0d713808195b561b1544a9c37ad6ad2a0"
PATCHES=("gamescope-stage0-observer.patch","gamescope-stage1-stock-snapshot.patch",
         "gamescope-stage2-wayland-identity.patch","gamescope-stage3-raw-sample-capability.patch",
         "gamescope-stage4-stock-downscale.patch","gamescope-stage5-raw-sdr-admission.patch",
         "gamescope-stage6-composite-feedback-identity.patch","gamescope-stage7-rife-input.patch")
STAGE8="gamescope-stage8-rife-reduced-pair.patch"
STAGE9="gamescope-stage9-rife-full-source.patch"
STAGE9_SHA="20367c52a7d47bcaf5d8933ba9459dd10d66c3d7d59eeb8efa057d145327cc4b"
PROFILES=("0-7","0-8","0-9")
SUBMODULES={"src/reshade":"696b14cd6006ae9ca174e6164450619ace043283",
            "thirdparty/SPIRV-Headers":"d790ced752b5bfc06b6988baadef6eb2d16bdf96",
            "subprojects/wlroots":"d783533489e1f75d6886c2ab5c5960090ef268f8",
            "subprojects/libdisplay-info":"c67a3e9bedb05ab61c7443704a1a107e76254595",
            "subprojects/libliftoff":"47b903e6a0c018852ff327ececba2e9ad8c62c37",
            "subprojects/vkroots":"20733b938267dcac60f6ac105dbb757f9cc8df9c"}
WRAPS={"glm":"0af55ccecd98d4e5a8d1fad7de25ba429d60e863","stb":"5736b15f7ea0ffb08dd38af21067c314d6a3aae9"}
SHADERS=("cs_allyfg_diagnostic_downscale","cs_allyfg_rife_input")
LAYER="libVkLayer_FROG_gamescope_wsi_x86_64.so"
LAYER_JSON="VkLayer_FROG_gamescope_wsi.x86_64.json"
EXECUTABLES=("gamescope","gamescopereaper","gamescope-type","gamescopectl","gamescopestream")
MAX_FILE=512<<20
MAX_TOTAL=2<<30
MAX_FILES=512
SHA=re.compile(r"[0-9a-f]{64}\Z")
REV=re.compile(r"[0-9a-f]{40}\Z")
SONAME=re.compile(r"[A-Za-z0-9_.+\-]{1,255}\Z")


def unique(items):
    result={}
    for k,v in items:
        if k in result:raise ValueError("duplicate JSON key")
        result[k]=v
    return result


def safe_rel(value):
    p=PurePosixPath(value)
    if not value or p.is_absolute() or ".." in p.parts or "." in p.parts or "\\" in value or any(ord(c)<32 or ord(c)==127 for c in value) or str(p)!=value:
        raise ValueError("invalid bundle relative path")
    return Path(value)


def bounded_file(path,limit):
    if not stat.S_ISREG(path.stat().st_mode):raise ValueError("expected regular file")
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC),"rb") as f:
        info=os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size>limit:raise ValueError("file bound")
        data=f.read(limit+1)
        if len(data)>limit:raise ValueError("file exceeds bound")
        return data


def digest(path):
    if not stat.S_ISREG(path.stat().st_mode):raise ValueError("expected regular file")
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC),"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or not 0<st.st_size<=MAX_FILE:raise ValueError("artifact size/type")
        h=hashlib.sha256()
        remain=st.st_size
        while remain:
            b=f.read(min(remain,1<<20))
            if not b:raise ValueError("truncated artifact")
            remain-=len(b);h.update(b)
        end=os.fstat(f.fileno())
        current=path.stat()
        def identity(s):return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns
        if f.read(1) or identity(st)!=identity(end) or identity(st)!=identity(current):raise ValueError("artifact changed")
        return h.hexdigest(),st.st_size


def within(path,root):
    resolved=path.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise ValueError("artifact outside trusted root")
    return resolved


def git(root,*args,env=None):
    if env is None:
        env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1",
             "GIT_CONFIG_GLOBAL":"/dev/null","GIT_OPTIONAL_LOCKS":"0"}
    child=subprocess.run(["git","-c","safe.directory="+str(root),"-C",str(root),*args],
                         stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                         env=env,timeout=60,check=True)
    if len(child.stdout)>8<<20 or len(child.stderr)>8<<20:raise ValueError("git output bound")
    return child.stdout


def revision(root):
    rev=git(root,"rev-parse","HEAD").decode("ascii").strip()
    if not REV.fullmatch(rev):raise ValueError("invalid source revision")
    return rev


def log_digest(log,path):
    # Existing successful build script prints sha256sum of exact artifacts.
    # Require exactly one expected record (not a substring of a different path).
    pattern=re.compile(r"^([0-9a-f]{64})  "+re.escape(str(path))+r"$",re.M)
    rows=pattern.findall(log)
    if len(rows)!=1:raise ValueError("compile log artifact hash missing/ambiguous")
    actual,size=digest(path)
    if rows[0]!=actual:raise ValueError("compile log artifact hash mismatch")
    return actual,size


def checked_subtree(path,pin,allowed=()):
    if revision(path)!=pin:
        raise ValueError("subtree revision mismatch")
    def names(raw):
        return {x.decode("utf-8") for x in raw.split(b"\0") if x}
    changed=names(git(path,"diff","--name-only","--ignore-submodules=all","-z","HEAD"))
    untracked=names(git(path,"ls-files","--others","--exclude-standard","-z"))
    if not changed.issubset(allowed) or not untracked.issubset(allowed):
        raise ValueError("unexpected subtree tracked/untracked source")
    return True


def patch_sequence(profile):
    if profile not in PROFILES:
        raise ValueError("unsupported patch profile")
    return PATCHES+((STAGE8,STAGE9) if profile=="0-9" else (STAGE8,) if profile=="0-8" else ())


def check_stage_patch(patch,sha):
    # Stage9 is admitted only as the exact independently source/build
    # qualified overlay, not a similarly named later modification.
    if patch==STAGE9 and sha!=STAGE9_SHA:
        raise ValueError("Stage9 patch differs from qualified exact source")


def verify_patch_manifest(profile,patches):
    # JSON serialization sorts keys; only source replay/log order is ordered.
    # A retained bundle must still identify the exact complete patch set
    # for its selected profile, with no omitted or later overlays.
    expected=patch_sequence(profile)
    if type(patches) is not dict or set(patches)!=set(expected):
        raise ValueError("bundle patch identities differ from selected profile")
    for patch in expected:
        value=patches[patch]
        if type(value) is not str or not SHA.fullmatch(value):
            raise ValueError("invalid bundle patch digest")
        check_stage_patch(patch,value)


def check_patched_source(source,ally,private,expected,log,profile):
    if revision(source)!=UPSTREAM or revision(ally)!=expected:
        raise ValueError("source revision mismatch")
    if (log.splitlines().count("Ally-FG commit: "+expected)!=1 or
            log.splitlines().count("Gamescope commit: "+UPSTREAM)!=1 or
            log.splitlines().count("PASS: full pinned Gamescope no-VR source compile only. No installation or runtime qualification.")!=1):
        raise ValueError("compile log does not identify successful exact build")
    integration=ally/"tools/gamescope-integration"
    # Temporary index and object directory, no worktree/index/source git
    # mutation. Replay exact patches against upstream HEAD in the alternate
    # index and compare all expected postimages with actual built source.
    objects=private/"objects";objects.mkdir()
    original=(source/".git/objects").resolve(strict=True)
    if not original.is_dir():raise ValueError("retained build must use original checked out source")
    env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C","HOME":str(private),
         "GIT_INDEX_FILE":str(private/"index"),"GIT_OBJECT_DIRECTORY":str(objects),
         "GIT_ALTERNATE_OBJECT_DIRECTORIES":str(original),"GIT_CONFIG_NOSYSTEM":"1",
         "GIT_CONFIG_GLOBAL":"/dev/null","GIT_OPTIONAL_LOCKS":"0"}
    git(source,"read-tree","HEAD",env=env)
    manifest={}
    selected=patch_sequence(profile)
    logged=re.findall(r"^[0-9a-f]{64}  "+re.escape(str(integration))+r"/(gamescope-stage[^/\n]+\.patch)$",log,re.M)
    if tuple(logged)!=selected:
        raise ValueError("compile log patch sequence differs from selected profile")
    for patch in selected:
        path=integration/patch
        rel=str(path.relative_to(ally))
        if git(ally,"hash-object","--no-filters",str(path)).strip()!=git(ally,"rev-parse",expected+":"+rel).strip():
            raise ValueError("patch differs from exact Ally-FG revision")
        manifest[patch]=log_digest(log,path)[0]
        check_stage_patch(patch,manifest[patch])
        git(source,"apply","--cached","--check",str(path),env=env)
        git(source,"apply","--cached",str(path),env=env)
    def paths(raw):
        return {x.decode("utf-8") for x in raw.split(b"\0") if x}
    changed=paths(git(source,"diff","--cached","--name-only","--no-renames","-z","HEAD",env=env))
    if not changed or len(changed)>128:raise ValueError("patch path bound")
    actual=paths(git(source,"diff","--name-only","--ignore-submodules=all","--no-renames","-z","HEAD"))
    if not actual.issubset(changed):raise ValueError("unexpected tracked source changes")
    postimages={}
    for rel in sorted(changed):
        path=within(source/safe_rel(rel),source)
        if git(source,"hash-object","--no-filters",str(path)).strip()!=git(source,"rev-parse",":"+rel,env=env).strip():
            raise ValueError("built source differs from replayed patch stack")
        postimages[rel]=digest(path)[0]
    for rel,pin in SUBMODULES.items():
        p=source/rel
        checked_subtree(p,pin)
    for name,pin in WRAPS.items():
        p=source/"subprojects"/name
        checked_subtree(p,pin,("meson.build",))
        if bounded_file(p/"meson.build",1<<20)!=bounded_file(source/"subprojects/packagefiles"/name/"meson.build",1<<20):
            raise ValueError("wrap revision/overlay mismatch")
    # New patch files and checked wrap directories are expected; reject other
    # nonignored untracked paths. Ignored build-generated content is not
    # attested; this is trusted retained source, not a hermetic compiler.
    for rel in paths(git(source,"ls-files","--others","--exclude-standard","-z")):
        if rel not in changed and not any(rel==f"subprojects/{name}" or rel.startswith(f"subprojects/{name}/") for name in WRAPS):
            raise ValueError("unexpected untracked source")
    return manifest,postimages


def options(build):
    path=build/"meson-info/intro-buildoptions.json"
    values=json.loads(bounded_file(path,4<<20),object_pairs_hook=unique)
    if type(values) is not list or len(values)>4096:raise ValueError("invalid Meson options")
    items={}
    for entry in values:
        name=entry["name"]
        if name in items:raise ValueError("duplicate Meson option")
        items[name]=entry["value"]
    required={"wrap_mode":"nodownload","werror":True,"auto_features":"enabled","input_emulation":"disabled",
              "enable_openvr_support":False,"enable_gamescope":True,"enable_gamescope_wsi_layer":True,
              "enable_tests":False,"benchmark":"disabled"}
    if any(items.get(k)!=v for k,v in required.items()) or set(items.get("force_fallback_for",[]))!={"libliftoff","vkroots","wlroots-0.20","libdisplay-info"}:
        raise ValueError("Meson options differ from qualified no-VR profile")
    return {**required,"force_fallback_for":sorted(items["force_fallback_for"])},digest(path)[0]


def elf_extra(path):
    # ELF64 little endian program headers: interpreter and GNU build ID,
    # independent of external readelf output. Existing inspect_elf verifies
    # x86_64 and dynamic table; no execution or ldd.
    with path.open("rb") as f:
        h=struct.unpack("<16sHHIQQQIHHHHHH",f.read(64))
        f.seek(h[5]); segments=[struct.unpack("<IIQQQQQQ",f.read(56)) for _ in range(h[10])]
        interp=None; ids=set()
        for p in segments:
            if p[0] not in (3,4):continue
            if (p[0]==3 and not 1<=p[5]<=4096) or p[5]>1<<20:raise ValueError("ELF note/interpreter bound")
            f.seek(p[2]); data=f.read(p[5])
            if len(data)!=p[5]:raise ValueError("short ELF note/interpreter")
            if p[0]==3:
                if interp is not None or not data.endswith(b"\0") or b"\0" in data[:-1]:raise ValueError("ambiguous interpreter")
                interp=data[:-1].decode("ascii")
            else:
                i=0
                while i<len(data):
                    if len(data)-i<12:
                        if any(data[i:]):raise ValueError("malformed ELF note")
                        break
                    namesz,descsz,kind=struct.unpack_from("<III",data,i);i+=12
                    name=data[i:i+namesz];i+=(namesz+3)&~3
                    desc=data[i:i+descsz];i+=(descsz+3)&~3
                    if i>len(data):raise ValueError("ELF note outside segment")
                    if kind==3 and name==b"GNU\0":
                        if not 4<=len(desc)<=64:raise ValueError("build ID bound")
                        ids.add(desc.hex())
        if len(ids)>1:raise ValueError("ambiguous build ID")
        return interp,next(iter(ids),None)


def elf_metadata(path,exe=False):
    meta=inspect_elf(path)
    interp,build_id=elf_extra(path)
    if exe:
        if interp not in ("/lib64/ld-linux-x86-64.so.2","/usr/lib/ld-linux-x86-64.so.2","/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2") or (meta["elf_type"]=="ET_DYN" and not meta["df_1_pie"]) or not build_id:
            raise ValueError("invalid x86_64 dynamic executable")
    elif meta["elf_type"]!="ET_DYN" or meta["df_1_pie"] or interp is not None:
        raise ValueError("expected dynamic shared object")
    if (exe and not meta["needed"]) or len(set(meta["needed"]))!=len(meta["needed"]) or any(not SONAME.fullmatch(x) or x in (".","..") for x in meta["needed"]):
        raise ValueError("invalid dependency names")
    return {**meta,"interpreter":interp,"build_id":build_id}


def canonical_directory(path):
    original=path.absolute()
    cursor=Path("/")
    for part in original.parts[1:]:
        if part=="..":
            cursor=cursor.parent
        elif part!=".":
            cursor=cursor/part
            if cursor.is_symlink():raise ValueError("directory alias")
    resolved=original.resolve(strict=True)
    if resolved!=cursor or not resolved.is_dir():raise ValueError("noncanonical directory")
    return resolved


def local_dirs(path,build,meta):
    # Preserve build-relative directory hierarchy; refuse absolute/stale
    # paths, unspecified tokens and cwd-relative search paths.
    value=meta["runpath"] if meta["runpath"] is not None else meta["rpath"]
    result=[]
    if value is not None:
        entries=value.split(":")
        if len(entries)>32:raise ValueError("runtime search directory bound")
        for entry in entries:
            if not (entry=="$ORIGIN" or entry.startswith("$ORIGIN/") or entry=="${ORIGIN}" or entry.startswith("${ORIGIN}/")):
                raise ValueError("nonrelocatable ELF search path")
            suffix=re.sub(r"^\$\{?ORIGIN\}?","",entry).lstrip("/")
            if "$" in suffix:raise ValueError("unknown runtime search token")
            lexical=Path(os.path.normpath(path.parent/suffix))
            p=canonical_directory(path.parent/suffix)
            # Preserve the ELF's actual lexical ORIGIN search. Collapsing
            # a directory alias here would stage a different layout.
            if p!=lexical or not p.is_relative_to(build) or not p.is_dir():
                raise ValueError("runtime search escapes build or uses directory alias")
            if p not in result:result.append(p)
    return result


def candidates(dirs,name,root=None):
    results={}
    for d in dirs:
        p=d/name
        if not p.exists():continue
        real=p.resolve(strict=True)
        if root is not None and (not real.is_relative_to(root) or real.parent!=p.parent):raise ValueError("local DSO symlink escapes build/directory")
        if not real.is_file():raise ValueError("dependency not regular")
        results.setdefault(real,p)
    if len(results)>1:raise ValueError("ambiguous dependency candidates")
    return next(iter(results.values()),None)


def closure(build,initial,hosts):
    # Follow the local build ELF RUNPATH/DT_NEEDED closure. Host libs are
    # validated candidate SONAMEs, never copied or executed. No loader cache,
    # symbol version/transitive host/dlopen/driver/ABI qualification.
    for path,_ in initial:
        if path.is_symlink() or path.parent.resolve(strict=True)!=path.parent:
            raise ValueError("initial artifact uses symlink/parent alias")
    todo=list(initial);seen={};external={};expected_names={}
    while todo:
        path,exe=todo.pop(0)
        if path in seen:continue
        if len(seen)>=128:raise ValueError("local ELF closure bound")
        real=within(path,build);fingerprint=digest(real);meta=elf_metadata(real,exe)
        if digest(real)!=fingerprint or (path in expected_names and meta["soname"] not in (None,expected_names[path])):
            raise ValueError("ELF changed or local SONAME mismatch")
        if path==build/"src/gamescope" and (meta["elf_type"]!="ET_DYN" or not meta["df_1_pie"]):raise ValueError("Gamescope must be PIE")
        dirs=local_dirs(path,build,meta)
        resolved={}
        for name in meta["needed"]:
            local=candidates(dirs,name,build)
            if local:
                candidate=elf_metadata(within(local,build))
                if candidate["soname"] not in (None,name):raise ValueError("local SONAME mismatch")
                if local in expected_names and expected_names[local]!=name:raise ValueError("conflicting local SONAME roles")
                expected_names[local]=name
                todo.append((local,False))
                resolved[name]="runtime/"+str(local.relative_to(build))
            else:
                host=candidates(hosts,name)
                if host is None:raise ValueError("missing host dependency")
                candidate=inspect_elf(host.resolve(strict=True))
                if candidate["elf_type"]!="ET_DYN" or candidate["df_1_pie"]:
                    raise ValueError("host dependency is not ordinary shared object")
                _,candidate["build_id"]=elf_extra(host.resolve(strict=True))
                if candidate["soname"] not in (None,name):raise ValueError("host SONAME mismatch")
                observed=dict(soname=candidate["soname"],build_id=candidate["build_id"])
                if name in external and external[name]!=observed:raise ValueError("host dependency changed")
                external[name]=observed
                resolved[name]="host:"+name
        seen[path]=(real,meta,resolved,fingerprint)
    return seen,external


def tree_files(root,max_entries=40000,strict=False):
    count=0; stack=[(root,0)]
    while stack:
        path,depth=stack.pop()
        if depth>16:raise ValueError("tree depth bound")
        with os.scandir(path) as entries:
            for entry in entries:
                count+=1
                if count>max_entries:raise ValueError("tree entry bound")
                p=Path(entry.path)
                if entry.is_symlink():
                    if strict:raise ValueError("symlink in data tree")
                    continue
                if entry.is_dir(follow_symlinks=False):stack.append((p,depth+1))
                elif entry.is_file(follow_symlinks=False):yield p
                elif strict:raise ValueError("special file in data tree")


def generated_headers(build,log):
    files={s:[] for s in SHADERS}
    for path in tree_files(build):
        for s in SHADERS:
            if path.name==s+".h":files[s].append(path)
    result={}
    for s,paths in files.items():
        if len(paths)!=1 or s.encode() not in bounded_file(paths[0],8<<20):raise ValueError("missing/ambiguous generated shader header")
        log_digest(log,paths[0]);result[s]=paths[0]
    return result


def layer_manifest(path):
    value=json.loads(bounded_file(path,65536),object_pairs_hook=unique)
    if type(value) is not dict or set(value)!={"file_format_version","layer"} or value["file_format_version"]!="1.0.0":raise ValueError("unexpected WSI manifest")
    layer=value["layer"]
    lib=layer.get("library_path")
    expected={"name":"VK_LAYER_FROG_gamescope_wsi_x86_64","type":"GLOBAL","api_version":"1.3.221",
              "implementation_version":"1","description":"Gamescope WSI (XWayland Bypass) Layer (x86_64)",
              "functions":{"vkNegotiateLoaderLayerInterfaceVersion":"vkNegotiateLoaderLayerInterfaceVersion"},
              "enable_environment":{"ENABLE_GAMESCOPE_WSI":"1"},"disable_environment":{"DISABLE_GAMESCOPE_WSI":"1"}}
    if type(lib) is not str or not Path(lib).is_absolute() or Path(lib).name!=LAYER or {k:v for k,v in layer.items() if k!="library_path"}!=expected:
        raise ValueError("WSI manifest differs from pinned template")
    layer["library_path"]="../runtime/layer/"+LAYER
    return (json.dumps(value,indent=2,sort_keys=True)+"\n").encode()


def private_directory(path):
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
        raise ValueError("bundle directory is not private/current-user")


class Stage:
    def __init__(self,path):
        private_directory(path)
        self.path=path;self.files={};self.total=0
    def parents(self,relative):
        path=self.path
        for part in Path(relative).parent.parts:
            path=path/part
            try:
                path.mkdir(mode=0o700)
            except FileExistsError:
                pass
            else:
                path.chmod(0o700)
            private_directory(path)
    def add(self,rel,source=None,data=None,executable=False):
        rel=str(safe_rel(rel))
        if rel in self.files or len(self.files)>=MAX_FILES:raise ValueError("duplicate/bounded staging path")
        dest=self.path/rel;self.parents(rel)
        if data is not None:
            if source is not None:raise ValueError("ambiguous input")
            expected=hashlib.sha256(data).hexdigest();size=len(data)
            if not 0<size<=MAX_FILE or self.total+size>MAX_TOTAL:raise ValueError("bundle size bound")
            with dest.open("xb") as f:f.write(data)
        else:
            expected,size=digest(source)
            if self.total+size>MAX_TOTAL:raise ValueError("bundle size bound")
            with os.fdopen(os.open(source,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC),"rb") as src,dest.open("xb") as dst:
                info=os.fstat(src.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size!=size:raise ValueError("source type/size changed")
                remain=size
                while remain:
                    block=src.read(min(remain,1<<20))
                    if not block:raise ValueError("source truncated while copying")
                    remain-=len(block);dst.write(block)
                if src.read(1):raise ValueError("source grew while copying")
            if digest(source)!=(expected,size):raise ValueError("source changed while copying")
        if digest(dest)!=(expected,size):raise ValueError("staged digest mismatch")
        self.total+=size
        if self.total>MAX_TOTAL:raise ValueError("bundle size bound")
        mode=0o700 if executable else 0o600
        dest.chmod(mode)
        self.files[rel]=dict(sha256=expected,bytes=size,mode=mode)


def publish(staging,output):
    # Kernel atomic no-overwrite rename. No fallback to overwrite-capable
    # rename and never modify/remove an existing destination.
    libc=ctypes.CDLL(None,use_errno=True)
    rename=getattr(libc,"renameat2",None)
    if rename is None:raise OSError("renameat2 unavailable")
    rename.argtypes=(ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint)
    rename.restype=ctypes.c_int
    if rename(-100,os.fsencode(staging),-100,os.fsencode(output),1):
        raise OSError(ctypes.get_errno(),"atomic publication refused")


def stage_bundle(work,ally,expected,logpath,output,hosts,profile):
    if os.getuid()==0 or os.getuid()!=os.geteuid() or not REV.fullmatch(expected):raise ValueError("normal user and exact Ally-FG revision required")
    if not all(p.is_absolute() for p in (work,ally,logpath,output,*hosts)):
        raise ValueError("explicit absolute paths required")
    work=work.resolve(strict=True);ally=ally.resolve(strict=True)
    logpath=logpath.resolve(strict=True)
    lexical_parent=Path(os.path.normpath(output.parent))
    parent=canonical_directory(output.parent)
    output=parent/output.name
    info=parent.lstat()
    if (parent!=lexical_parent or not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)&0o022 or not output.name or os.path.lexists(output) or any(output.is_relative_to(Path(p)) for p in ("/usr","/etc","/bin","/lib","/sbin","/opt","/run"))):
        raise ValueError("new isolated user-owned output required")
    source=(work/"source").resolve(strict=True);build=(work/"build").resolve(strict=True)
    if source.parent!=work or build.parent!=work or output.is_relative_to(work) or output.is_relative_to(ally):raise ValueError("distinct output/source/build roots required")
    if not 1<=len(hosts)<=16:raise ValueError("explicit bounded host library directories required")
    hosts=[p.resolve(strict=True) for p in hosts]
    if len(set(hosts))!=len(hosts) or any(not p.is_dir() or p.is_relative_to(work) or p.is_relative_to(ally) for p in hosts):
        raise ValueError("invalid host library directories")
    logbytes=bounded_file(logpath,64<<20);log=logbytes.decode("utf-8",errors="strict")
    with tempfile.TemporaryDirectory(prefix=".allyfg-provenance-",dir=parent) as tmp:
        patches,postimages=check_patched_source(source,ally,Path(tmp),expected,log,profile)
    opts,opts_digest=options(build)
    main_sha,_=log_digest(log,build/"src/gamescope")
    headers=generated_headers(build,log)
    initial=[(build/"src"/name,True) for name in EXECUTABLES]+[(build/"layer"/LAYER,False)]
    elfs,external=closure(build,initial,hosts)
    main=elfs[build/"src/gamescope"][1]
    # file(1) line is evidence of this exact binary; compare actual note.
    file_records=[line for line in log.splitlines() if line.startswith(str(build/"src/gamescope")+":")]
    if len(file_records)!=1 or "BuildID[sha1]="+main["build_id"] not in file_records[0]:
        raise ValueError("compile log build ID mismatch")
    staging=Path(tempfile.mkdtemp(prefix=".allyfg-bundle-",dir=parent))
    staging.chmod(0o700)
    published=False
    try:
        stage=Stage(staging)
        elf_records={}
        for original,(real,meta,deps,fingerprint) in sorted(elfs.items()):
            rel="runtime/"+str(original.relative_to(build))
            if original==build/"src/gamescope":rel="runtime/src/gamescope-allyfg"
            stage.add(rel,source=real,executable=meta["interpreter"] is not None)
            if (stage.files[rel]["sha256"],stage.files[rel]["bytes"])!=fingerprint:raise ValueError("ELF changed after dependency inspection")
            elf_records[rel]={**meta,"dependency_candidates":deps}
        if stage.files["runtime/src/gamescope-allyfg"]["sha256"]!=main_sha:raise ValueError("staged main hash mismatch")
        manifest_path=build/"layer"/LAYER_JSON
        stage.add("evidence/"+LAYER_JSON,source=within(manifest_path,build))
        stage.add("inactive-wsi/"+LAYER_JSON,data=layer_manifest(manifest_path))
        for name,path in headers.items():stage.add("evidence/"+name+".h",source=path)
        for folder in ("scripts","looks"):
            for p in sorted(tree_files(source/folder,512,strict=True)):
                stage.add("share/gamescope/"+str(p.relative_to(source)),source=p)
        for dest,path in (("licenses/Gamescope-LICENSE",source/"LICENSE"),("licenses/Ally-FG-LICENSE",ally/"LICENSE"),
                          ("licenses/Ally-FG-THIRD_PARTY_NOTICES.md",ally/"THIRD_PARTY_NOTICES.md")):
            stage.add(dest,source=within(path,source if path.is_relative_to(source) else ally))
        for rel in (*SUBMODULES,*("subprojects/"+name for name in WRAPS)):
            for name in ("LICENSE","LICENSE.md","LICENSE.txt","COPYING","COPYING.md","COPYING.txt","license.txt"):
                path=source/rel/name
                if path.is_file() and not path.is_symlink():
                    stage.add("licenses/subprojects/"+rel.replace("/","-")+"/"+name,source=within(path,source))
        if digest(logpath)[0]!=hashlib.sha256(logbytes).hexdigest():raise ValueError("compile log changed")
        for name,path in headers.items():
            if stage.files["evidence/"+name+".h"]["sha256"]!=log_digest(log,path)[0]:raise ValueError("staged shader header hash mismatch")
        record=dict(format="allyfg.gamescope.developer-bundle.v1",stage_profile=profile,ally_commit=expected,upstream_commit=UPSTREAM,
                    patches=patches,patched_postimages=postimages,submodules=SUBMODULES,wraps=WRAPS,meson_options=opts,meson_options_sha256=opts_digest,
                    compile_log_sha256=hashlib.sha256(logbytes).hexdigest(),main_elf_sha256=main_sha,main_build_id=main["build_id"],
                    files=stage.files,elfs=elf_records,host_direct_candidates=external,
                    binary_source_attestation=False,loader_resolution_verified=False,runtime_verified=False,
                    model_inference_verified=False,hardware_verified=False,installed=False,activated=False)
        (staging/"manifest.json").write_text(json.dumps(record,indent=2,sort_keys=True)+"\n")
        (staging/"manifest.json").chmod(0o600)
        verify(staging)
        publish(staging,output)
        published=True
        return record
    finally:
        if not published and staging.exists():shutil.rmtree(staging)


def verify(path):
    path=canonical_directory(path)
    private_directory(path)
    manifest_path=path/"manifest.json"
    mi=manifest_path.lstat()
    if not stat.S_ISREG(mi.st_mode) or mi.st_uid!=os.getuid() or stat.S_IMODE(mi.st_mode)!=0o600:
        raise ValueError("bundle manifest is not private/current-user regular file")
    data=json.loads(bounded_file(manifest_path,1<<20),object_pairs_hook=unique)
    if type(data) is not dict or data.get("format")!="allyfg.gamescope.developer-bundle.v1" or type(data.get("files")) is not dict or not 1<=len(data["files"])<=MAX_FILES:raise ValueError("invalid bundle manifest")
    for flag in ("binary_source_attestation","loader_resolution_verified","runtime_verified","model_inference_verified","hardware_verified","installed","activated"):
        if data.get(flag) is not False:raise ValueError("invalid bundle qualification flag")
    if data.get("stage_profile") not in PROFILES:raise ValueError("invalid bundle profile")
    verify_patch_manifest(data["stage_profile"],data.get("patches"))
    if "manifest.json" in data["files"]:raise ValueError("manifest self-entry")
    expected=set(data["files"])|{"manifest.json"};found=set()
    expected_dirs=set()
    for rel in expected:
        p=safe_rel(rel)
        expected_dirs.update(str(parent) for parent in p.parents if parent!=Path("."))
    found_dirs=set()
    # Do not silently skip symlink/special output during validation.
    stack=[(path,0)];entries_count=0
    while stack:
        folder,depth=stack.pop()
        if depth>32:raise ValueError("bundle depth bound")
        private_directory(folder)
        with os.scandir(folder) as entries:
            for e in entries:
                entries_count+=1
                if entries_count>4096:raise ValueError("bundle inventory bound")
                p=Path(e.path);rel=str(p.relative_to(path));info=e.stat(follow_symlinks=False)
                if info.st_uid!=os.getuid():raise ValueError("foreign-owned bundle entry")
                if stat.S_ISLNK(info.st_mode):raise ValueError("symlink in bundle")
                if stat.S_ISDIR(info.st_mode):
                    if stat.S_IMODE(info.st_mode)!=0o700 or rel not in expected_dirs:
                        raise ValueError("extra/nonprivate bundle directory")
                    found_dirs.add(rel);stack.append((p,depth+1))
                elif stat.S_ISREG(info.st_mode):found.add(rel)
                else:raise ValueError("special bundle file")
                if len(found)>MAX_FILES+1 or len(stack)>MAX_FILES:raise ValueError("bundle inventory bound")
    if expected!=found or expected_dirs!=found_dirs:raise ValueError("bundle file/directory set mismatch")
    total=0
    for rel,item in data["files"].items():
        p=path/safe_rel(rel);info=p.lstat()
        if type(item) is not dict or set(item)!={"sha256","bytes","mode"} or item["mode"] not in (0o600,0o700):raise ValueError("invalid artifact manifest")
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=item["mode"] or digest(p)!=(item["sha256"],item["bytes"]):raise ValueError("bundle artifact mismatch")
        total+=item["bytes"]
        if total>MAX_TOTAL:raise ValueError("bundle total bound")
    return data

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest="command",required=True)
    stage=commands.add_parser("stage")
    for name in ("work-root","ally-root","compile-log","output"):stage.add_argument("--"+name,type=Path,required=True)
    stage.add_argument("--ally-commit",required=True)
    stage.add_argument("--stage-profile",choices=PROFILES,required=True)
    stage.add_argument("--host-lib-dir",type=Path,action="append",required=True)
    check=commands.add_parser("verify");check.add_argument("bundle",type=Path)
    args=parser.parse_args()
    try:
        if args.command=="stage":
            result=stage_bundle(args.work_root,args.ally_root,args.ally_commit,args.compile_log,args.output,args.host_lib_dir,args.stage_profile)
        else:result=verify(args.bundle)
        print(json.dumps({"status":"developer_bundle_integrity_only","stage_profile":result.get("stage_profile"),
                          "files":len(result["files"]),"runtime_verified":False,"hardware_verified":False,
                          "installed":False,"activated":False}))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,struct.error,subprocess.SubprocessError) as exc:
        print("HOLD: developer bundle ("+type(exc).__name__+")",file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":sys.exit(main())
