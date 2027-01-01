"""Private, admission-only pinned native launch; no frames, GO, Run or CLI."""
from dataclasses import dataclass
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import select
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time

# The isolated pinned Python entry point imports only the trusted repository
# siblings plus its already verified local venv, not ambient PYTHONPATH.
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
sys.path.insert(0,str(HERE.parent/"xdna-cachyos-runtime"))
import native_env as sdk
import native_rife_admit as admission

MAX_STATUS=4096
STATUS=struct.Struct("<4sI")
PRIVATE_ENDPOINT="--private-inherited-admission"
MAX_SECONDS=3780


def _remaining(deadline):
    remaining=(deadline-time.monotonic_ns())/1e9
    if remaining<=0:
        raise TimeoutError("Admission deadline")
    if remaining>MAX_SECONDS:
        raise ValueError("Invalid bounded admission deadline")
    return remaining


def _normal_user():
    if (platform.system()!="Linux" or platform.machine()!="x86_64"
            or os.getuid()==0 or os.getuid()!=os.geteuid()
            or signal.getsignal(signal.SIGCHLD)==signal.SIG_IGN):
        raise ValueError("Normal Linux x86_64 exclusive child owner required")


@dataclass(frozen=True)
class _Snapshot:
    # Private data, never a caller-provided launch ticket.
    manifest: tuple
    target: tuple

    def digest(self):
        data,roots,lists,pins=self.manifest
        obj=dict(data=data,roots={k:str(v) for k,v in roots.items()},
                 lists={k:[str(p) for p in v] for k,v in lists.items()},
                 pins={k:[str(v[0]),str(v[1]),list(v[2]),v[3]] for k,v in pins.items()},
                 target=list(self.target))
        return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":")).encode()).hexdigest()

    def env(self):
        _,roots,lists,_=self.manifest
        env=sdk.environment(roots,lists)
        env["XLNX_ONNX_EP_REPORT_FILE"]=admission.REPORT
        return env


def _snapshot_now(path,expected_bdf,deadline):
    _remaining(deadline)
    parsed=sdk.manifest(path)
    if parsed[0]["device_bdf"]!=expected_bdf:
        raise ValueError("Explicit BDF mismatch")
    target=sdk.device_snapshot(parsed[0])
    _remaining(deadline)
    return _Snapshot(parsed,target)


def _revalidate(path,expected_bdf,snapshot,deadline):
    if _snapshot_now(path,expected_bdf,deadline)!=snapshot:
        raise ValueError("SDK pin or accelerator identity changed")


def _revalidate_digest(path,bdf,digest,deadline):
    snapshot=_snapshot_now(path,bdf,deadline)
    if snapshot.digest()!=digest:
        raise ValueError("SDK snapshot changed")
    return snapshot


def _prepare(path,expected_bdf,deadline):
    """Reuse exact native_env gates, retaining actual local identities."""
    _normal_user()
    _remaining(deadline)
    data,roots,lists,pins=sdk.manifest(path)
    if data["device_bdf"]!=expected_bdf:
        raise ValueError("Explicit BDF mismatch")
    env=sdk.environment(roots,lists)
    # Generic/native API failure precedes device access, Python import,
    # native session launch and any model-file read.
    sdk.native_result(sdk.run_bounded(
        [str(pins["native_probe"][0]),"--probe-trusted-library",str(pins["ort_library"][1])],
        env,min(30,_remaining(deadline))),data["ort_version"])
    target=sdk.device_snapshot(data)
    sdk.python_result(sdk.run_bounded(
        [str(pins["python"][0]),"-I","-B","-c",sdk.PY_PROBE],env,min(30,_remaining(deadline))),
        data["ort_version"],roots["venv_root"],pins["python_ort_extension"][1])
    snapshot=_Snapshot((data,roots,lists,pins),target)
    _revalidate(path,expected_bdf,snapshot,deadline)
    return snapshot


def _private_fds(fds):
    if len(fds)!=3 or len(set(fds))!=3:
        raise ValueError("Exactly three private endpoints required")
    identities=set()
    for fd,access in zip(fds,(os.O_WRONLY,os.O_RDONLY,os.O_WRONLY)):
        if type(fd) is not int or fd<3:
            raise ValueError("Private descriptor required")
        info=os.fstat(fd)
        link=os.readlink(f"/proc/self/fd/{fd}")
        if (not stat.S_ISFIFO(info.st_mode) or not link.startswith("pipe:[")
                or not link.endswith("]") or not link[6:-1].isdigit()
                or fcntl.fcntl(fd,fcntl.F_GETFL)&os.O_ACCMODE!=access):
            raise ValueError("Anonymous pipe with exact access required")
        identity=(info.st_dev,info.st_ino)
        if identity in identities:
            raise ValueError("Private endpoint alias")
        for std in (0,1,2):
            try: other=os.fstat(std)
            except OSError as e:
                if e.errno!=errno.EBADF: raise
                continue
            if (other.st_dev,other.st_ino)==identity:
                raise ValueError("Standard stream alias")
        identities.add(identity)
    if os.fpathconf(fds[2],"PC_PIPE_BUF")<MAX_STATUS:
        raise ValueError("Atomic private status capacity")


def _summary(digest,bdf,compiler):
    return dict(status="native_vitisai_session_admission_only",snapshot_sha256=digest,
                device_bdf=bdf,model_sha256=admission.PINNED,compiler=compiler,
                native_api25=True,native_vitisai_registered=True,python_vitisai_registered=True,
                graph_assignment="exclusive_vitisai",model_inference_run=False,
                per_run_profiles_verified=False,hardware_verified=False,
                streaming_qualified=False,live_pipeline_verified=False,
                provider_device_selection_verified=False)


def _write_status(fd,item,deadline):
    raw=json.dumps(item,sort_keys=True,separators=(",",":")).encode()
    message=STATUS.pack(b"AU01",len(raw))+raw
    if len(message)>MAX_STATUS:
        raise ValueError("Private admission status bound")
    while True:
        if not select.select([],[fd],[],min(.05,_remaining(deadline)))[1]:
            continue
        _remaining(deadline)
        try: count=os.write(fd,message)
        except BlockingIOError: continue
        if count!=len(message):
            raise OSError("Non-atomic admission status")
        return


def _read_status(fd,deadline):
    raw=bytearray()
    while True:
        if not select.select([fd],[],[],min(.05,_remaining(deadline)))[0]:
            continue
        try: block=os.read(fd,MAX_STATUS+1-len(raw))
        except BlockingIOError: continue
        if not block: break
        raw.extend(block)
        if len(raw)>MAX_STATUS:
            raise ValueError("Admission status bound")
    _remaining(deadline)
    if len(raw)<STATUS.size:
        raise ValueError("Missing admission status")
    magic,length=STATUS.unpack(raw[:STATUS.size])
    if magic!=b"AU01" or length!=len(raw)-STATUS.size:
        raise ValueError("Admission status framing")
    return json.loads(raw[STATUS.size:],object_pairs_hook=sdk.unique)


def _verify_current_python(snapshot):
    data,roots,_,pins=snapshot.manifest
    if Path(sys.executable)!=pins["python"][0]:
        raise ValueError("Pinned lexical Python executable mismatch")
    import numpy
    import onnxruntime as ort
    from onnxruntime.capi import onnxruntime_pybind11_state as state
    item=dict(implementation=platform.python_implementation(),python=list(sys.version_info[:2]),
              isolated=bool(sys.flags.isolated),prefix=sys.prefix,base_prefix=sys.base_prefix,
              ort=ort.__version__,providers=ort.get_available_providers(),
              ort_file=ort.__file__,extension=state.__file__,numpy_file=numpy.__file__)
    sdk.python_result(json.dumps(item).encode(),data["ort_version"],roots["venv_root"],
                      pins["python_ort_extension"][1])


def _endpoint(manifest,model,root,bdf,digest,compile_timeout,deadline,native_in,native_out,status_fd):
    """Pinned isolated Python intermediary. Only inherited pipes; no PID."""
    _normal_user()
    if (not sdk.SHA.fullmatch(digest) or not sdk.BDF.fullmatch(bdf)
            or type(compile_timeout) is not int or not 1<=compile_timeout<=3600):
        raise ValueError("Invalid private admission parameters")
    for path in (manifest,model,root):
        sdk.absolute(str(path)) # lexical only, no model access here
    _private_fds((native_in,native_out,status_fd))
    # Transfer after preflight. Dedicated endpoint exits on any error.
    native_request=None;native_response=None
    try:
        for fd in (native_in,native_out,status_fd):
            os.set_inheritable(fd,False)
        os.set_blocking(status_fd,False)
        native_request=os.fdopen(native_in,"wb",buffering=0)
        native_response=os.fdopen(native_out,"rb",buffering=0)
        snapshot=_revalidate_digest(manifest,bdf,digest,deadline)
        if dict(os.environ)!=snapshot.env():
            # CPython may add LC_CTYPE while configuring locale; explicit C
            # LANG+LC_ALL and pinned isolated interpreter should not do so.
            raise ValueError("Private supervisor environment mismatch")
        if not sys.flags.isolated or sys.version_info[:2]!=(3,12):
            raise ValueError("Pinned isolated CPython 3.12 required")
        _verify_current_python(snapshot)
        # Actual C host emits READY only after native API25 VitisAI attach.
        admission.marker(native_response,b"READY\n",min(30,_remaining(deadline)))
        _revalidate(manifest,bdf,snapshot,deadline)
        data=admission.pinned_model(model)
        _revalidate(manifest,bdf,snapshot,deadline)
        admission.write_all(native_request,struct.pack("<Q",len(data)),min(60,_remaining(deadline)))
        admission.write_all(native_request,data,min(60,_remaining(deadline)))
        del data
        admission.marker(native_response,b"ADMITTED\n",min(compile_timeout,_remaining(deadline)))
        compiler=admission.report_summary(root)
        _revalidate(manifest,bdf,snapshot,deadline)
        # Admission-only branch: no GO, frames, candidate or Run.
        admission.write_all(native_request,b"stop\n",min(15,_remaining(deadline)))
        native_request.close()
        admission.marker(native_response,b"DONE\n",min(30,_remaining(deadline)))
        admission.expect_eof(native_response,min(5,_remaining(deadline)))
        if admission.report_summary(root)!=compiler:
            raise ValueError("Compiler report changed before status")
        _revalidate(manifest,bdf,snapshot,deadline)
        _write_status(status_fd,_summary(digest,bdf,compiler),deadline)
    finally:
        for stream,fd in ((native_request,native_in),(native_response,native_out)):
            if stream is None: os.close(fd)
            else: stream.close()
        os.close(status_fd)


class _Owner:
    """Direct children only, no PID/group accepted from pipe/worker."""
    def __init__(self):
        self.cache=Path(tempfile.mkdtemp(prefix="ally-rife-private-admission-",dir="/tmp"))
        flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
        self.cache_fd=os.open(self.cache,flags)
        info=os.fstat(self.cache_fd)
        self.identity=(info.st_dev,info.st_ino)
        self.children={}
        self.statuses={}
        self.status_fd=None

    def _observe(self,child):
        return os.waitid(os.P_PID,child.pid,os.WEXITED|os.WNOHANG|os.WNOWAIT)

    def _signal(self,child,sig):
        # No signal if exact direct leader ownership has been lost.
        self._observe(child)
        try: os.killpg(child.pid,sig)
        except ProcessLookupError: pass

    def wait_success(self,deadline):
        if set(self.children)!={"native","supervisor"}:
            raise RuntimeError("Both direct groups required")
        while True:
            pending=False
            for child in self.children.values():
                state=self._observe(child)
                if state is None: pending=True
                elif state.si_code!=os.CLD_EXITED or state.si_status!=0:
                    raise RuntimeError("Private admission child failed")
            _remaining(deadline)
            if not pending:return
            time.sleep(min(.01,_remaining(deadline)))

    def retire(self,timeout=5):
        if not 0<timeout<=30:
            raise ValueError("Bounded cleanup required")
        deadline=time.monotonic()+timeout
        errors=[]
        for child in list(self.children.values()):
            try:self._signal(child,signal.SIGTERM)
            except (OSError,RuntimeError) as e:errors.append(e)
        if self.children:
            time.sleep(min(.1,max(0,deadline-time.monotonic())))
        eligible=set()
        for name,child in list(self.children.items()):
            try:
                self._signal(child,signal.SIGKILL)
                eligible.add(name)
            except (OSError,RuntimeError) as e:errors.append(e)
        # Attempt independent retirement even if one lost ownership.
        while eligible:
            for name in list(eligible):
                child=self.children[name]
                try:
                    if self._observe(child) is not None:
                        status=child.wait(timeout=max(0,deadline-time.monotonic()))
                        self.statuses[name]=status
                        del self.children[name]
                        eligible.remove(name)
                except (OSError,RuntimeError,subprocess.TimeoutExpired) as e:
                    errors.append(e);eligible.remove(name)
            if eligible:
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    errors.append(TimeoutError("Private group cleanup deadline"));break
                time.sleep(min(.01,remaining))
        if errors: raise errors[0]
        if self.children:raise RuntimeError("Unretired private group")
        return dict(self.statuses)

    def close_status(self):
        if self.status_fd is not None:
            fd=self.status_fd;self.status_fd=None;os.close(fd)

    def remove_cache(self):
        if self.children:
            raise RuntimeError("Retain cache until both groups retired")
        if self.cache is None:return
        info=self.cache.lstat()
        held=os.fstat(self.cache_fd)
        if (not stat.S_ISDIR(info.st_mode) or (info.st_dev,info.st_ino)!=self.identity
                or (held.st_dev,held.st_ino)!=self.identity
                or info.st_uid!=os.getuid() or info.st_mode&0o077):
            raise RuntimeError("Private cache ownership changed; retain for review")
        # Never recursively traverse a substituted path. Walk the exact
        # directory descriptor held from creation, bounded even on failure,
        # without following symlinks. No vendor process remains owned/live.
        visited=0
        flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
        def clear(fd,depth):
            nonlocal visited
            with os.scandir(fd) as entries:
                for entry in entries:
                    visited+=1
                    if visited>admission.MAX_CACHE_ENTRIES:
                        raise ValueError("Cache cleanup entry bound; retain remainder")
                    before=entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(before.st_mode):
                        if depth>=admission.MAX_CACHE_DEPTH:
                            raise ValueError("Cache cleanup depth bound; retain remainder")
                        sub=os.open(entry.name,flags,dir_fd=fd)
                        try:
                            opened=os.fstat(sub)
                            identity=(opened.st_dev,opened.st_ino)
                            if identity!=(before.st_dev,before.st_ino):
                                raise RuntimeError("Cache subdirectory identity changed")
                            clear(sub,depth+1)
                            current=os.stat(entry.name,dir_fd=fd,follow_symlinks=False)
                            if (current.st_dev,current.st_ino)!=identity:
                                raise RuntimeError("Cache subdirectory moved")
                            os.rmdir(entry.name,dir_fd=fd)
                        finally:os.close(sub)
                    else:
                        # Unlink leaf, including a symlink itself; no target read.
                        os.unlink(entry.name,dir_fd=fd)
        clear(self.cache_fd,0)
        final=self.cache.lstat()
        if (final.st_dev,final.st_ino)!=self.identity:
            raise RuntimeError("Cache path moved during cleanup")
        os.rmdir(self.cache)
        os.close(self.cache_fd)
        self.cache_fd=None;self.cache=None


class AdmissionFailure(RuntimeError):
    """HOLD; retains exact owner/cache on cleanup failure for explicit retry."""
    def __init__(self,cause,owner,cleanup_error):
        super().__init__("HOLD: "+type(cause).__name__)
        self.cause=cause
        self.owner=owner
        self.cleanup_error=cleanup_error

    def retry_cleanup(self,timeout=5):
        self.owner.close_status()
        result=self.owner.retire(timeout)
        self.owner.remove_cache()
        self.cleanup_error=None
        return result


def _spawn_private(owner,native_argv,supervisor_argv,env):
    # Only called with fixed trusted native admission command and exact
    # pinned Python endpoint by _launch_admission_only; neutral tests use
    # their own explicit fixtures. No shell, ambient env or inherited FDs.
    status_r,status_w=os.pipe2(os.O_CLOEXEC)
    if min(status_r,status_w)<3:
        os.close(status_r);os.close(status_w)
        raise ValueError("Standard descriptors must already be available")
    owner.status_fd=status_r
    try:
        os.set_blocking(status_r,False)
        native=subprocess.Popen(native_argv,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,bufsize=0,env=env,cwd="/",close_fds=True,start_new_session=True)
        owner.children["native"]=native
        try:
            inherited=(native.stdin.fileno(),native.stdout.fileno(),status_w)
            supervisor=subprocess.Popen(supervisor_argv+[str(fd) for fd in inherited],
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                env=env,cwd="/",close_fds=True,pass_fds=inherited,start_new_session=True)
            owner.children["supervisor"]=supervisor
        finally:
            # Outer owns group leases, not duplicate native control ends.
            native.stdin.close();native.stdout.close()
    finally:
        os.close(status_w)


def _complete_owner(owner,snapshot,manifest,bdf,deadline):
    item=_read_status(owner.status_fd,deadline)
    owner.close_status()
    owner.wait_success(deadline)
    remaining=_remaining(deadline)
    statuses=owner.retire(min(5,remaining))
    if statuses!={"native":0,"supervisor":0}:
        raise RuntimeError("Both native and supervisor exits required")
    _revalidate(manifest,bdf,snapshot,deadline)
    compiler=admission.report_summary(owner.cache)
    if item!=_summary(snapshot.digest(),bdf,compiler):
        raise ValueError("Private status/final report mismatch")
    _remaining(deadline)
    owner.remove_cache()
    return item


def _launch_admission_only(manifest,model,expected_bdf,compile_timeout=1800):
    """Private actual vendor admission diagnostic, never enables streaming.

    Caller independently trusts explicit local SDK/repository code; no
    CLI/public activation and no hardware-inference result. May execute
    trusted vendor code if all real local gates pass.
    """
    manifest=sdk.absolute(str(manifest));model=sdk.absolute(str(model))
    if (type(expected_bdf) is not str or not sdk.BDF.fullmatch(expected_bdf)
            or type(compile_timeout) is not int or not 1<=compile_timeout<=3600):
        raise ValueError("Explicit trusted paths/BDF and compile timeout required")
    deadline=time.monotonic_ns()+(compile_timeout+180)*1_000_000_000
    snapshot=_prepare(manifest,expected_bdf,deadline)
    _,_,_,pins=snapshot.manifest
    owner=_Owner()
    try:
        _revalidate(manifest,expected_bdf,snapshot,deadline)
        native_argv=[str(pins["native_stream"][1]),"--admit-trusted-vitisai-only",
                     str(pins["ort_library"][1]),str(owner.cache)]
        supervisor_argv=[str(pins["python"][0]),"-I","-B",str(Path(__file__).resolve()),
                         PRIVATE_ENDPOINT,str(manifest),str(model),str(owner.cache),
                         expected_bdf,snapshot.digest(),str(compile_timeout),str(deadline)]
        _spawn_private(owner,native_argv,supervisor_argv,snapshot.env())
        return _complete_owner(owner,snapshot,manifest,expected_bdf,deadline)
    except BaseException as cause:
        failure=AdmissionFailure(cause,owner,None)
        try: failure.retry_cleanup()
        except BaseException as cleanup: failure.cleanup_error=cleanup
        raise failure from cause


def _endpoint_main():
    # Deliberately no user-facing CLI; only inherited private endpoint.
    args=sys.argv[1:]
    if len(args)!=11 or args[0]!=PRIVATE_ENDPOINT:
        raise SystemExit("HOLD: private inherited endpoint required")
    _,manifest,model,cache,bdf,digest,compile_timeout,deadline,native_in,native_out,status_fd=args
    _endpoint(Path(manifest),Path(model),Path(cache),bdf,digest,int(compile_timeout),
              int(deadline),int(native_in),int(native_out),int(status_fd))


if __name__=="__main__":
    try:_endpoint_main()
    except Exception as error:
        raise SystemExit("HOLD: private admission endpoint "+type(error).__name__) from None
