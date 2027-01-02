"""Independent private cache owner report binding; no launch/Run or wire input."""
import os
import hashlib
import stat
import threading
from pathlib import Path

import private_native_stream_diagnostic as stream

launch=stream.launch
admission=stream.admission
sdk=stream.sdk
xdna=stream.xdna


class _FreshReportVerifier:
    """One trusted outer owner, empty cache before spawn, exact owned children.

    This callable returns only the independently checked 32-byte report hash.
    It never accepts a worker path/hash, reads wire status, or enables fields.
    Rust admission must still compare SA01 and recheck current/deadline.
    """
    def __init__(self,owner,manifest,model,bdf,snapshot,tool,deadline,level):
        launch._normal_user()
        launch._remaining(deadline)
        if (type(owner) is not launch._Owner or owner.children or owner.statuses or
                type(snapshot) is not launch._Snapshot or type(tool) is not stream._CounterTool):
            raise ValueError("Fresh actual private owner required")
        if level is not None:admission.vaiml_bytes(level)
        self.owner=owner;self.path=owner.cache;self.fd=owner.cache_fd;self.identity=owner.identity
        self.manifest=sdk.absolute(str(manifest));self.model=sdk.absolute(str(model))
        self.bdf=bdf;self.snapshot=snapshot;self.snapshot_digest=snapshot.digest()
        self.tool=tool;self.tool_digest=tool.digest();self.deadline=deadline;self.level=level
        self.config_digest=None if level is None else hashlib.sha256(admission.vaiml_bytes(level)).hexdigest()
        self.pid=os.getpid();self.thread=threading.current_thread()
        self.groups=None;self.arm_spent=False;self.spent=False
        self._cache()
        with os.scandir(self.fd) as entries:
            if next(entries,None) is not None:raise ValueError("Fresh empty private cache required")
        launch._revalidate(self.manifest,bdf,snapshot,deadline);tool.check(snapshot)
        self.model_pin=self._model()
        self._cache();launch._remaining(deadline)

    def _owner_thread(self):
        if os.getpid()!=self.pid or threading.current_thread() is not self.thread:
            raise ValueError("Original private owner thread required")

    def _thread(self):
        self._owner_thread();launch._remaining(self.deadline)

    def _cache(self):
        self._thread()
        if self.snapshot.digest()!=self.snapshot_digest or self.tool.digest()!=self.tool_digest:
            raise ValueError("Pinned SDK or counter snapshot changed")
        if (self.owner.cache!=self.path or self.owner.cache_fd!=self.fd or self.owner.identity!=self.identity or
                os.get_inheritable(self.fd)):
            raise ValueError("Private cache owner changed")
        named=self.path.lstat();held=os.fstat(self.fd)
        for info in (named,held):
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700 or
                    (info.st_dev,info.st_ino)!=self.identity):raise ValueError("Private cache directory changed")

    def _model(self):
        # Same pinned graph hash as admission, with bounded regular canonical
        # file and existing stable SDK file identity/digest verifier.
        info=self.model.lstat()
        if (self.model.resolve(strict=True)!=self.model or not stat.S_ISREG(info.st_mode) or
                not 0<info.st_size<=64<<20):raise ValueError("Pinned model file invalid")
        return sdk.file_pin({"path":str(self.model),"sha256":admission.PINNED})

    def _current_groups(self):
        self._thread()
        if set(self.owner.children)!={"native","supervisor"}:raise ValueError("Exact two owned groups required")
        native,supervisor=(self.owner.children[name] for name in ("native","supervisor"))
        if native is supervisor or native.pid==supervisor.pid:
            raise ValueError("Distinct owned groups required")
        out=[];pgids=[]
        for child in (native,supervisor):
            if self.owner._observe(child) is not None:
                raise ValueError("Owned direct group not live")
            pgid=os.getpgid(child.pid)
            if pgid!=child.pid:raise ValueError("Owned direct group not live")
            out.append((child,xdna.proc_identity(child.pid)));pgids.append(pgid)
        if pgids[0]==pgids[1] or out[0][1]==out[1][1]:
            raise ValueError("Distinct owned groups required")
        process,_=stream._live_native(self.owner,self.bdf,self.snapshot)
        if process!=out[0][1]:raise ValueError("Exact native identity changed")
        return tuple(out)

    def arm(self):
        self._owner_thread()
        if self.arm_spent or self.spent:raise ValueError("Fresh report arm consumed")
        self.arm_spent=True
        self._cache();groups=self._current_groups();self._cache()
        self.groups=groups

    def _config(self,identity_out):
        if self.level is None:
            try:os.stat("rife_vaiml.json",dir_fd=self.fd,follow_symlinks=False)
            except FileNotFoundError:pass
            else:raise ValueError("Unexpected unrequested VAIML config")
        config=admission.profile_result(self.path,self.level,held_fd=self.fd,identity_out=identity_out)
        if config.get("config_sha256")!=self.config_digest:
            raise ValueError("Requested profile identity changed")
        return config

    def __call__(self):
        self._owner_thread()
        if self.spent:raise ValueError("Fresh report verification consumed")
        self.spent=True
        launch._remaining(self.deadline)
        if self.groups is None:raise ValueError("Owned report verification not armed")
        self._cache()
        if self._current_groups()!=self.groups:raise ValueError("Owned groups changed")
        launch._revalidate(self.manifest,self.bdf,self.snapshot,self.deadline);self.tool.check(self.snapshot)
        if self._model()!=self.model_pin:raise ValueError("Pinned model identity changed")
        config_pin=[];report_pin=[];config_after=[];report_after=[]
        config=self._config(config_pin)
        report=admission.report_summary(self.path,held_fd=self.fd,identity_out=report_pin)
        launch._revalidate(self.manifest,self.bdf,self.snapshot,self.deadline);self.tool.check(self.snapshot)
        if self._model()!=self.model_pin or self._current_groups()!=self.groups:
            raise ValueError("Owned model or groups changed")
        if (self._config(config_after)!=config or
                admission.report_summary(self.path,held_fd=self.fd,identity_out=report_after)!=report or
                config_pin!=config_after or report_pin!=report_after or len(report_pin)!=1 or
                len(config_pin)!=(0 if self.level is None else 1)):
            raise ValueError("Compiler admission evidence changed")
        if self._current_groups()!=self.groups:raise ValueError("Owned groups changed")
        self._cache();launch._remaining(self.deadline)
        return stream.result.digest(report["report_sha256"])
