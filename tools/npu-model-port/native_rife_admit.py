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
MAX_CACHE_ENTRIES = 4096
MAX_CACHE_DEPTH = 8


def bounded_read(path, limit, *, dir_fd=None, private_single=False, identity_out=None):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC,
                 dir_fd=dir_fd)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError("Invalid bounded file")
        if private_single and (info.st_uid!=os.getuid() or info.st_nlink!=1 or info.st_mode&0o22):
            raise ValueError("Unexpected private evidence ownership/link")
        data = stream.read(info.st_size+1)
        if len(data) != info.st_size:
            raise ValueError("File size changed")
        if private_single:
            identity=lambda st:(st.st_dev,st.st_ino,st.st_uid,st.st_mode,st.st_nlink,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
            if identity(os.fstat(fd))!=identity(info) or identity(os.stat(path,dir_fd=dir_fd,follow_symlinks=False))!=identity(info):
                raise ValueError("Private evidence file changed")
            if identity_out is not None:identity_out.append(identity(info))
        return data


def pinned_model(path):
    data = bounded_read(path, 64 << 20)
    if hashlib.sha256(data).hexdigest() != PINNED:
        raise ValueError("Pinned graph digest mismatch")
    return data


def read_cache_report(root, *, held_fd=None, identity_out=None):
    # Iterate incrementally, before materializing any complete directory.
    # Directory-relative opens never follow symlinks, including after stat.
    seen=0
    report=None
    flags=os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC

    def scan(fd, depth, components=()):
        nonlocal seen, report
        with os.scandir(fd) as entries:
            for entry in entries:
                seen+=1
                if seen>MAX_CACHE_ENTRIES:
                    raise ValueError("Cache traversal bound")
                info=entry.stat(follow_symlinks=False)
                mode=info.st_mode
                if stat.S_ISDIR(mode):
                    if entry.name==REPORT or depth>=MAX_CACHE_DEPTH:
                        raise ValueError("Cache directory bound or invalid report")
                    sub=os.open(entry.name,flags,dir_fd=fd)
                    try:
                        if held_fd is not None:
                            actual=os.fstat(sub)
                            if ((actual.st_dev,actual.st_ino)!=(info.st_dev,info.st_ino) or
                                    actual.st_uid!=os.getuid() or actual.st_mode&0o22):
                                raise ValueError("Private cache directory changed")
                        component=(entry.name,info.st_dev,info.st_ino) if held_fd is not None else entry.name
                        scan(sub,depth+1,components+(component,))
                    finally:
                        os.close(sub)
                elif stat.S_ISREG(mode):
                    if entry.name==REPORT:
                        if report is not None:
                            raise ValueError("Multiple compiler reports")
                        observed=[] if identity_out is not None else None
                        report=(bounded_read(entry.name,16 << 20,dir_fd=fd) if held_fd is None else
                                bounded_read(entry.name,16 << 20,dir_fd=fd,private_single=True,identity_out=observed))
                        if identity_out is not None:identity_out.append((components+(entry.name,),tuple(observed)))
                else:
                    # Do not open or traverse symbolic links, FIFOs, sockets,
                    # device nodes or any unexpected cache object.
                    raise ValueError("Unexpected cache object")

    fd=os.open(root,flags) if held_fd is None else os.open(".",flags,dir_fd=held_fd)
    try:
        if held_fd is not None and not stat.S_ISDIR(os.fstat(fd).st_mode):raise ValueError("Invalid held cache directory")
        scan(fd,0)
    finally:
        os.close(fd)
    if report is None:
        raise ValueError("Expected one fresh compiler report")
    return report


def report_summary(root, *, held_fd=None, identity_out=None):
    raw=read_cache_report(root) if held_fd is None else read_cache_report(root,held_fd=held_fd,identity_out=identity_out)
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


def expect_eof(pipe, timeout):
    if not select.select([pipe],[],[],timeout)[0]:
        raise TimeoutError("Native child EOF timeout")
    if os.read(pipe.fileno(),1):
        raise ValueError("Unexpected trailing native output")


def wait_leader_unreaped(child, timeout):
    # WNOWAIT observes exit but deliberately reserves the leader PID/PGID.
    # Do NOT use Popen.poll()/wait() until this group's signal is sent.
    deadline=time.monotonic()+timeout
    while True:
        info=os.waitid(os.P_PID,child.pid,os.WEXITED | os.WNOHANG | os.WNOWAIT)
        if info is not None:
            if info.si_code!=os.CLD_EXITED or info.si_status!=0:
                raise RuntimeError("Native admission child failed")
            return
        remaining=deadline-time.monotonic()
        if remaining<=0:
            raise TimeoutError("Native child exit timeout")
        time.sleep(min(remaining,0.02))


def terminate_owned_group(child):
    # start_new_session creates PGID == child.pid. Its unreaped leader
    # reserves that ID even if it already exited. Kill the group BEFORE
    # wait() reaps it; a descendant holding stdout cannot escape cleanup
    # just because the leader exited. Never signal after a successful wait.
    try:
        os.waitid(os.P_PID,child.pid,os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        # Ownership no longer provable (unexpected external reaper). Never
        # signal a numeric group ID which might already have been reused.
        raise RuntimeError("Native child ownership no longer established") from None
    try:
        os.killpg(child.pid,signal.SIGTERM)
    except ProcessLookupError:
        pass
    else:
        # Bounded courtesy shutdown; leader stays unreaped throughout.
        time.sleep(0.1)
    try:
        os.killpg(child.pid,signal.SIGKILL)
    except ProcessLookupError:
        pass
    return child.wait(timeout=30)


def vaiml_bytes(level):
    if type(level) is not int or level not in (1,2,3):
        raise ValueError("Unsupported VAIML level")
    passes=[dict(name="init",plugin="vaip-pass_init"),
            dict(name="vaiml_partition",plugin="vaip-pass_vaiml_partition",
                 vaiml_config=dict(optimize_level=level,preferred_data_storage="auto"))]
    doc={"passes":passes,"target":"VAIML",
         "targets":[{"name":"VAIML","pass":["init","vaiml_partition"]}]}
    return (json.dumps(doc,separators=(",",":"))+"\n").encode()


def profile_guard(child,root,level):
    if level is None:
        return None
    expected=vaiml_bytes(level)
    marker(child.stdout,f"VAIML{level}\n".encode(),30)

    def verify():
        if bounded_read(root/"rife_vaiml.json",1024)!=expected:
            raise ValueError("Unexpected VAIML configuration")
    return verify


def profile_result(root,level,*,held_fd=None,identity_out=None):
    if level is None:
        return {}
    expected=vaiml_bytes(level)
    actual=bounded_read(root/"rife_vaiml.json",1024) if held_fd is None else bounded_read("rife_vaiml.json",1024,dir_fd=held_fd,private_single=True,identity_out=identity_out)
    if actual!=expected:
        raise ValueError("VAIML configuration changed during teardown")
    return dict(requested_vaiml_level=level,config_sha256=hashlib.sha256(expected).hexdigest(),
                compiler_options_effective_verified=False)


def supervise(child,root,model,compile_timeout,*,level=None):
    """The real child owns admission; no frame/socket API is exposed here."""
    verify=profile_guard(child,root,level)
    marker(child.stdout,b"READY\n",30)
    if verify: verify()
    data=pinned_model(model)
    write_all(child.stdin,struct.pack("<Q",len(data)),60)
    write_all(child.stdin,data,60)
    del data
    marker(child.stdout,b"ADMITTED\n",compile_timeout)
    before=report_summary(root)
    if verify: verify()
    write_all(child.stdin,b"stop\n",15)
    child.stdin.close()
    marker(child.stdout,b"DONE\n",30)
    expect_eof(child.stdout,5)
    wait_leader_unreaped(child,30)
    return before


def run(binary,library,model,compile_timeout,*,level=None):
    if level is not None:
        vaiml_bytes(level)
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
        child=subprocess.Popen([str(binary),"--admit-trusted-vitisai-only",str(library),str(root)]
                               + ([] if level is None else [f"--vaiml-level={level}"]),
                               stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0,
                               env=env,start_new_session=True)
        try:
            before=supervise(child,root,model,compile_timeout,level=level)
        finally:
            # Even on success, eliminate any private descendants before
            # reaping the leader. No poll/wait or PID reuse window above.
            try:
                status=terminate_owned_group(child)
            finally:
                child.stdin.close()
                child.stdout.close()
        if status!=0:
            raise RuntimeError("Native admission child failed")
        if report_summary(root)!=before:
            raise ValueError("Compiler report changed during teardown")
        return dict(status="native_vitisai_session_admission_only",model_sha256=PINNED,
                    **profile_result(root,level),compiler=before,graph_assignment="exclusive_vitisai",
                    model_inference_run=False,hardware_verified=False,
                    streaming_qualified=False,live_pipeline_verified=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary",required=True,type=Path)
    parser.add_argument("--trusted-vitisai-library",required=True,type=Path)
    parser.add_argument("--model",required=True,type=Path)
    parser.add_argument("--compile-timeout",type=int,default=1800)
    parser.add_argument("--vaiml-level",type=int,choices=(1,2,3))
    args=parser.parse_args()
    try:
        result=run(args.binary,args.trusted_vitisai_library,args.model,args.compile_timeout,level=args.vaiml_level)
        print(json.dumps(result))
    except (OSError,ValueError,RuntimeError,TimeoutError,KeyError,TypeError,
            subprocess.TimeoutExpired,ImportError) as error:
        raise SystemExit(f"HOLD: native admission failed ({type(error).__name__})") from None


if __name__=="__main__":
    main()
