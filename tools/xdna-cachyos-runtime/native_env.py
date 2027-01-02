#!/usr/bin/env python3
"""Explicit trusted native SDK environment diagnostic; no model, session or launch."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import pwd
import re
import selectors
import signal
import stat
import subprocess
import sys
import time

EP="VitisAIExecutionProvider"
RELEASE="ryzen-ai-1.9.0"
VERSION=re.compile(r"[A-Za-z0-9._+\-]{1,127}\Z")
SHA=re.compile(r"[0-9a-f]{64}\Z")
BDF=re.compile(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]\Z")
NODE=re.compile(r"accel[0-9]{1,3}\Z")
MAX_MANIFEST=32768
MAX_FILE=2<<30
MAX_TOTAL=4<<30
MAX_OUTPUT=65536
REQUIRED={"native_probe","native_stream","ort_library","python","python_ort_extension",
          "xrt_version_json","xrt_core","xdna_shim"}
FIELDS={"release","ort_version","xrt_version","sdk_root","xrt_root","venv_root",
        "lib_dirs","path_dirs","device_bdf","device_node","artifacts"}


def unique(items):
    result={}
    for k,v in items:
        if k in result:
            raise ValueError("duplicate JSON key")
        result[k]=v
    return result


def read_regular(path,limit):
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("expected regular file")
    fd=os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as f:
        info=os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size>limit:
            raise ValueError("expected bounded regular file")
        data=f.read(limit+1)
        if len(data)>limit:
            raise ValueError("file exceeds bound")
        return data


def absolute(value):
    # No shell expansion, relative entries, loader-list separators or control
    # characters. Keep Python's lexical venv path (resolving it changes prefix).
    if (type(value) is not str or not 1<=len(value)<=4096 or
            not value.startswith("/") or ":" in value or ";" in value or "$" in value or
            any(ord(c)<32 or ord(c)==127 for c in value) or ".." in Path(value).parts):
        raise ValueError("explicit unambiguous absolute path required")
    return Path(value)


def directory(value):
    p=absolute(value).resolve(strict=True)
    if not p.is_dir():
        raise ValueError("expected directory")
    # Canonical resolution may itself produce invalid list characters.
    return absolute(str(p))


def version(value):
    if type(value) is not str or not VERSION.fullmatch(value):
        raise ValueError("invalid version")
    return value


def file_pin(item):
    if type(item) is not dict or set(item)!={"path","sha256"} or type(item["sha256"]) is not str or not SHA.fullmatch(item["sha256"]):
        raise ValueError("artifact path and exact SHA-256 required")
    p=absolute(item["path"])
    resolved=absolute(str(p.resolve(strict=True)))
    if not stat.S_ISREG(resolved.stat().st_mode):
        raise ValueError("expected regular artifact")
    fd=os.open(resolved,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        before=os.fstat(f.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0<before.st_size<=MAX_FILE:
            raise ValueError("artifact size or type not admitted")
        h=hashlib.sha256()
        remain=before.st_size
        while remain:
            data=f.read(min(remain,1<<20))
            if not data:
                raise ValueError("artifact truncated")
            remain-=len(data); h.update(data)
        after=os.fstat(f.fileno())
        current=p.stat()
        def identity(st):
            return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns
        if f.read(1) or identity(before)!=identity(after) or identity(before)!=identity(current):
            raise ValueError("artifact changed")
        if h.hexdigest()!=item["sha256"]:
            raise ValueError("artifact SHA-256 mismatch")
    return p,resolved,identity(before),h.hexdigest()


def manifest(path):
    data=json.loads(read_regular(path,MAX_MANIFEST),object_pairs_hook=unique)
    if type(data) is not dict or set(data)!=FIELDS or data["release"]!=RELEASE:
        raise ValueError("unknown manifest fields or release")
    for key in ("ort_version","xrt_version"):version(data[key])
    if (type(data["device_bdf"]) is not str or not BDF.fullmatch(data["device_bdf"]) or
            type(data["device_node"]) is not str or not NODE.fullmatch(data["device_node"])):
        raise ValueError("exact device BDF and accel node required")
    roots={key:directory(data[key]) for key in ("sdk_root","xrt_root","venv_root")}
    lists={}
    for key in ("lib_dirs","path_dirs"):
        values=data[key]
        if type(values) is not list or not 1<=len(values)<=16:
            raise ValueError("bounded directory list required")
        dirs=[directory(p) for p in values]
        if len(set(dirs))!=len(dirs):
            raise ValueError("duplicate search directory")
        lists[key]=dirs
    items=data["artifacts"]
    if type(items) is not dict or set(items)!=REQUIRED:
        raise ValueError("missing or unexpected artifact role")
    pins={};size=0;identities=set()
    for role in sorted(REQUIRED):
        p,resolved,identity,digest=file_pin(items[role])
        size+=identity[2]
        if size>MAX_TOTAL or identity[:2] in identities:
            raise ValueError("artifact total or alias not admitted")
        identities.add(identity[:2]);pins[role]=(p,resolved,identity,digest)
    if (pins["ort_library"][1].parent not in lists["lib_dirs"] or
            not pins["ort_library"][1].is_relative_to(roots["sdk_root"]) or
            any(pins[k][1].parent not in lists["lib_dirs"] or not pins[k][1].is_relative_to(roots["xrt_root"])
                for k in ("xrt_core","xdna_shim")) or
            not pins["xrt_version_json"][1].is_relative_to(roots["xrt_root"]) or
            not pins["python_ort_extension"][1].is_relative_to(roots["venv_root"]) or
            pins["python"][0].parent.resolve()!=roots["venv_root"]/"bin"):
        raise ValueError("artifact outside configured role directory")
    for role in ("native_probe","native_stream","python"):
        if not os.access(pins[role][0],os.X_OK):
            raise ValueError("artifact not executable")
    v=json.loads(read_regular(pins["xrt_version_json"][0],MAX_MANIFEST),object_pairs_hook=unique)
    if type(v) is not dict or v.get("BUILD_VERSION")!=data["xrt_version"]:
        raise ValueError("pinned XRT version metadata mismatch")
    return data,roots,lists,pins


def environment(roots,lists):
    # Deliberately do not inherit LD_*, PYTHON*, arbitrary provider variables,
    # user PATH, shell startup or device spoofing flags.
    home=absolute(pwd.getpwuid(os.getuid()).pw_dir)
    return dict(HOME=str(home),LANG="C",LC_ALL="C",PATH=":".join(map(str,lists["path_dirs"])),
                LD_LIBRARY_PATH=":".join(map(str,lists["lib_dirs"])),
                RYZEN_AI_INSTALLATION_PATH=str(roots["sdk_root"]),
                XILINX_XRT=str(roots["xrt_root"]),VIRTUAL_ENV=str(roots["venv_root"]),
                ORT_LOAD_CONFIG_FROM_MODEL="0")


def run_bounded(argv,env,seconds=30,*,max_output=MAX_OUTPUT,reject_stderr=False):
    if type(max_output) is not int or not 1<=max_output<=16<<20 or type(reject_stderr) is not bool:
        raise ValueError("Invalid bounded probe output policy")
    # Trusted local executable only; no shell, model path or external pixels.
    child=subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE,env=env,cwd="/",start_new_session=True)
    streams={child.stdout:bytearray(),child.stderr:bytearray()}
    deadline=time.monotonic()+seconds
    try:
        with selectors.DefaultSelector() as selector:
            for stream in streams:
                os.set_blocking(stream.fileno(),False)
                selector.register(stream,selectors.EVENT_READ)
            while selector.get_map():
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    raise TimeoutError("probe output deadline")
                for key,_ in selector.select(remaining):
                    block=os.read(key.fileobj.fileno(),8192)
                    if block:
                        streams[key.fileobj].extend(block)
                        if len(streams[key.fileobj])>max_output:
                            raise ValueError("probe output exceeds bound")
                    else:
                        selector.unregister(key.fileobj)
        while time.monotonic()<deadline:
            state=os.waitid(os.P_PID,child.pid,os.WEXITED|os.WNOHANG|os.WNOWAIT)
            if state is not None:
                break
            time.sleep(.01)
        else:
            raise TimeoutError("probe exit deadline")
        if state.si_code!=os.CLD_EXITED or state.si_status!=0:
            raise ValueError("trusted probe refused")
        if reject_stderr and streams[child.stderr]:
            raise ValueError("Unexpected probe diagnostics")
        return bytes(streams[child.stdout])
    finally:
        # Keep the original leader unreaped while signaling its own session
        # group. Never poll()/wait() before cleanup (PGID reuse hazard).
        try:
            os.waitid(os.P_PID,child.pid,os.WEXITED|os.WNOHANG|os.WNOWAIT)
        except ChildProcessError:
            raise RuntimeError("unexpected external child reaper") from None
        else:
            try:os.killpg(child.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            child.wait(timeout=5)
        finally:
            child.stdout.close();child.stderr.close()


def native_result(raw,expected):
    out={}
    for line in raw.decode("ascii").splitlines():
        key,sep,value=line.partition("=")
        if not sep or key in out:
            raise ValueError("malformed native probe output")
        out[key]=value
    count=out.pop("registered_provider_count",None)
    if (count is None or not re.fullmatch(r"[1-9][0-9]{0,2}",count) or int(count)>128 or
            out!={"ort_version":expected,"ort_c_api_25_available":"true",
                  "run_options_profiling_api_callable":"true","vitisai_available":"true",
                  "status":"api_surface_only","session_created":"false","model_inference_run":"false",
                  "hardware_verified":"false","streaming_qualified":"false"}):
        raise ValueError("native provider or API/version mismatch")


PY_PROBE="""import json,platform,sys
import numpy,onnxruntime as ort
from onnxruntime.capi import onnxruntime_pybind11_state as state
print(json.dumps(dict(implementation=platform.python_implementation(),python=list(sys.version_info[:2]),
    isolated=bool(sys.flags.isolated),prefix=sys.prefix,base_prefix=sys.base_prefix,
    ort=ort.__version__,providers=ort.get_available_providers(),
    ort_file=ort.__file__,extension=state.__file__,numpy_file=numpy.__file__)))
"""


def python_result(raw,expected,venv,extension):
    item=json.loads(raw,object_pairs_hook=unique)
    fields={"implementation","python","isolated","prefix","base_prefix","ort","providers",
            "ort_file","extension","numpy_file"}
    if (type(item) is not dict or set(item)!=fields or item["implementation"]!="CPython" or
            item["python"]!=[3,12] or item["isolated"] is not True or item["ort"]!=expected or
            directory(item["prefix"])!=venv or directory(item["base_prefix"])==venv):
        raise ValueError("Python runtime/version mismatch")
    providers=item["providers"]
    if (type(providers) is not list or not 1<=len(providers)<=128 or
            not all(type(p) is str and VERSION.fullmatch(p) for p in providers) or providers.count(EP)!=1):
        raise ValueError("Python VitisAI provider missing or ambiguous")
    for key in ("ort_file","numpy_file","extension"):
        p=absolute(item[key]).resolve(strict=True)
        if not p.is_file() or not p.is_relative_to(venv):
            raise ValueError("Python module outside explicit venv")
        if key=="extension" and p!=extension:
            raise ValueError("Python native extension mismatch")


def sysfs_text(path):
    # Sysfs files often report PAGE_SIZE regardless of actual content.
    return read_regular(path,4096).decode("ascii").strip()


def device_snapshot(data,root=Path("/"),access=os.access):
    bdf,node=data["device_bdf"],data["device_node"]
    device=root/"sys/bus/pci/devices"/bdf
    accel=root/"sys/class/accel"/node
    bound=device.resolve(strict=True)
    if (bound.name!=bdf or (accel/"device").resolve(strict=True)!=bound or
            (bound/"driver").resolve(strict=True)!=(root/"sys/bus/pci/drivers/amdxdna").resolve(strict=True) or
            sysfs_text(bound/"vendor")!="0x1022" or sysfs_text(bound/"device")!="0x17f0"):
        raise ValueError("target is not expected driver-bound AMD STX/KRK-family accelerator")
    children=0
    with os.scandir(root/"sys/class/accel") as entries:
        for i,entry in enumerate(entries):
            if i>=32:
                raise ValueError("accelerator inventory bound")
            if NODE.fullmatch(entry.name):
                children+=1
                if entry.name!=node:
                    # No verified EP device selector: don't guess among
                    # multiple accelerators, even if one is inaccessible.
                    raise ValueError("ambiguous accelerator inventory")
    if children!=1:
        raise ValueError("accelerator inventory missing target")
    p=root/"dev/accel"/node
    info=p.stat()
    if not stat.S_ISCHR(info.st_mode) or not access(p,os.R_OK|os.W_OK):
        raise ValueError("target accelerator node not accessible")
    actual=f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}"
    if sysfs_text(accel/"dev")!=actual:
        raise ValueError("accelerator node major/minor mismatch")
    # Snapshot exact local device association, not proof ORT will use it.
    return bdf,node,actual,bound.stat().st_dev,bound.stat().st_ino,info.st_dev,info.st_ino


def check(path,runner=run_bounded,device=device_snapshot):
    if platform.system()!="Linux" or platform.machine()!="x86_64" or os.getuid()==0 or os.getuid()!=os.geteuid():
        raise ValueError("normal Linux x86_64 user required")
    data,roots,lists,pins=manifest(path)
    env=environment(roots,lists)
    # Native provider first: no model argument exists, generic runtime
    # failure prevents Python imports and any target admission.
    native_result(runner([str(pins["native_probe"][0]),"--probe-trusted-library",
                          str(pins["ort_library"][1])],env),data["ort_version"])
    target=device(data)
    python_result(runner([str(pins["python"][0]),"-I","-B","-c",PY_PROBE],env),
                  data["ort_version"],roots["venv_root"],pins["python_ort_extension"][1])
    if device(data)!=target:
        raise ValueError("accelerator identity changed during probe")
    # Revalidate all artifact bytes and manifest after the two probes.
    if manifest(path)!=(data,roots,lists,pins):
        raise ValueError("manifest or artifact changed during probe")
    return dict(status="local_sdk_environment_snapshot_only",release=RELEASE,
                ort_version=data["ort_version"],xrt_metadata_version=data["xrt_version"],
                device_bdf=target[0],device_node=target[1],device_major_minor=target[2],
                native_api25=True,native_vitisai_registered=True,python_vitisai_registered=True,
                pinned_artifacts={role:pin[3] for role,pin in pins.items()},
                native_python_build_equivalence_verified=False,
                transitive_loader_dependencies_verified=False,xrt_actual_loaded_version_verified=False,
                provider_device_selection_verified=False,session_created=False,model_read=False,
                model_inference_run=False,hardware_verified=False,streaming_qualified=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",type=Path,required=True)
    parser.add_argument("--probe-trusted-local-sdk",action="store_true",required=True)
    args=parser.parse_args()
    try:
        print(json.dumps(check(args.manifest),indent=2))
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,TimeoutError,RecursionError,subprocess.TimeoutExpired) as exc:
        # Do not echo arbitrary manifest paths/child output or vendor logs.
        print("HOLD: native SDK environment ("+type(exc).__name__+")",file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":
    sys.exit(main())
