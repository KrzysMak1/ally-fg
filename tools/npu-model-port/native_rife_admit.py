"""Private native VitisAI admission supervisor. No frames or inference."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import stat
import struct
import subprocess
import tempfile
import time

PINNED = "dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24"
REPORT = "vitisai_ep_report.json"


def bounded_read(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError("Invalid bounded file")
        data = stream.read(info.st_size+1)
        if len(data) != info.st_size:
            raise ValueError("File size changed")
        return data


def pinned_model(path):
    data = bounded_read(path, 64 << 20)
    if hashlib.sha256(data).hexdigest() != PINNED:
        raise ValueError("Pinned graph digest mismatch")
    return data


def report_summary(root):
    # Trusted SDK produces files in an ephemeral private cache. Bound the
    # search; do not follow symlink directories or read other SDK artifacts.
    def walk_error(error):
        raise error
    paths=[]
    seen=0
    for where, dirs, names in os.walk(root, followlinks=False, onerror=walk_error):
        seen += len(dirs)+len(names)
        if seen > 4096 or len(Path(where).relative_to(root).parts)>8:
            raise ValueError("Cache traversal bound")
        if REPORT in names:
            paths.append(Path(where)/REPORT)
        if REPORT in dirs:
            raise ValueError("Invalid report path")
    if len(paths)!=1:
        raise ValueError("Expected one fresh compiler report")
    raw=bounded_read(paths[0],16 << 20)
    def unique(items):
        obj=dict(items)
        if len(obj)!=len(items):
            raise ValueError("Duplicate JSON evidence")
        return obj
    report=json.loads(raw,object_pairs_hook=unique)
    # Reuse the production-independent Python admission's strict report
    # semantics. This is imported only after native VitisAI attachment.
    from midpoint import MODEL, check_report
    if MODEL != PINNED:
        raise ValueError("Model pin disagreement")
    check_report(report)
    return dict(report_sha256=hashlib.sha256(raw).hexdigest(),
                counts={item["name"]:item["nodeNum"] for item in report["deviceStat"]})


def marker(pipe, expected, timeout):
    deadline=time.monotonic()+timeout
    data=bytearray()
    while len(data)<64:
        remaining=deadline-time.monotonic()
        if remaining<=0 or not select.select([pipe],[],[],remaining)[0]:
            raise TimeoutError("Native child response timeout")
        chunk=os.read(pipe.fileno(),1)
        if not chunk:
            raise ValueError("Native child closed before marker")
        data+=chunk
        if chunk==b"\n":
            if bytes(data)!=expected:
                raise ValueError("Unexpected native child marker")
            return
    raise ValueError("Native child marker too long")


def write_all(pipe,data,timeout):
    deadline=time.monotonic()+timeout
    fd=pipe.fileno()
    os.set_blocking(fd,False)
    pending=memoryview(data)
    while pending:
        remaining=deadline-time.monotonic()
        if remaining<=0 or not select.select([],[fd],[],remaining)[1]:
            raise TimeoutError("Native child input timeout")
        try:
            n=os.write(fd,pending[:65536])
        except BlockingIOError:
            continue
        if n<=0:
            raise OSError("Native child short write")
        pending=pending[n:]


def supervise(child,root,model,compile_timeout):
    """The real child owns admission; no frame/socket API is exposed here."""
    # Do not open the model before native provider availability AND actual
    # provider attachment succeed. Generic CPU-only ORT closes here instead.
    marker(child.stdout,b"READY\n",30)
    data=pinned_model(model)
    write_all(child.stdin,struct.pack("<Q",len(data)),60)
    write_all(child.stdin,data,60)
    del data
    marker(child.stdout,b"ADMITTED\n",compile_timeout)
    before=report_summary(root)
    write_all(child.stdin,b"stop\n",15)
    child.stdin.close()
    marker(child.stdout,b"DONE\n",30)
    if child.wait(timeout=30)!=0:
        raise RuntimeError("Native admission child failed")
    if not select.select([child.stdout],[],[],5)[0] or os.read(child.stdout.fileno(),1):
        raise ValueError("Unexpected trailing native output")
    if report_summary(root)!=before:
        raise ValueError("Compiler report changed during teardown")
    return dict(status="native_vitisai_session_admission_only",model_sha256=PINNED,
                compiler=before,graph_assignment="exclusive_vitisai",
                model_inference_run=False,hardware_verified=False,
                streaming_qualified=False,live_pipeline_verified=False)


def run(binary,library,model,compile_timeout):
    if (not binary.is_absolute() or not library.is_absolute()
            or type(compile_timeout) is not int or not 1<=compile_timeout<=3600):
        raise ValueError("Explicit trusted paths and bounded compile timeout required")
    if os.getuid()==0 or os.getuid()!=os.geteuid():
        raise ValueError("Normal-user diagnostic required")
    env=dict(os.environ)
    for name,value in (("XLNX_ONNX_EP_REPORT_FILE",REPORT),("ORT_LOAD_CONFIG_FROM_MODEL","0")):
        if name in env and env[name]!=value:
            raise ValueError("Conflicting admission environment")
        env[name]=value
    with tempfile.TemporaryDirectory(prefix="ally-rife-native-admit-") as tmp:
        root=Path(tmp).resolve()
        child=subprocess.Popen([str(binary),"--admit-trusted-vitisai-only",str(library),str(root)],
                               stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0,
                               env=env,start_new_session=True)
        try:
            return supervise(child,root,model,compile_timeout)
        finally:
            if child.poll() is None:
                # The child has a separate process group; never signal an
                # unrelated runtime or user process on timeout.
                try:
                    os.killpg(child.pid,signal.SIGKILL)
                except ProcessLookupError:
                    pass
                child.wait()
            child.stdin.close()
            child.stdout.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary",required=True,type=Path)
    parser.add_argument("--trusted-vitisai-library",required=True,type=Path)
    parser.add_argument("--model",required=True,type=Path)
    parser.add_argument("--compile-timeout",type=int,default=1800)
    args=parser.parse_args()
    try:
        result=run(args.binary,args.trusted_vitisai_library,args.model,args.compile_timeout)
        print(json.dumps(result))
    except (OSError,ValueError,RuntimeError,TimeoutError,KeyError,TypeError,
            subprocess.TimeoutExpired,ImportError) as error:
        raise SystemExit(f"HOLD: native admission failed ({type(error).__name__})") from None


if __name__=="__main__":
    main()
