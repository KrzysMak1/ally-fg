"""Private synthetic native stream qualification; never a renderer authority."""
from dataclasses import dataclass, replace
import array
import hashlib
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
sys.path.insert(0,str(HERE.parent/"xdna-hardware-evidence"))
import private_native_admission as launch
import native_rife_stream as native
import rife_verified_stream as result
import supervisor_control as sc
import evidence as xdna

sdk=launch.sdk
admission=launch.admission
ENDPOINT="--private-inherited-stream-diagnostic"
MAX_MEASURED=16
MAX_PAIR_SECONDS=30


def _production_streaming_hold():
    # Deliberately no caller-supplied bool, JSON or prior-session ticket can
    # authorize live capture, renderer, or a separately launched model.
    raise RuntimeError("HOLD: no qualified same-session production stream authority")


@dataclass(frozen=True)
class _CounterTool:
    pin: tuple
    abi: str

    def digest(self):
        path,resolved,identity,sha=self.pin
        return hashlib.sha256(json.dumps([str(path),str(resolved),identity,sha,self.abi],
                                         separators=(",",":")).encode()).hexdigest()

    def selector(self):
        return ["--format","JSON"] if self.abi=="format" else ["--json","default"]

    def check(self,snapshot):
        path,resolved,_,sha=self.pin
        if sdk.file_pin({"path":str(path),"sha256":sha})!=self.pin:
            raise ValueError("Pinned XRT counter tool changed")
        _,roots,lists,_=snapshot.manifest
        if (not resolved.is_relative_to(roots["xrt_root"])
                or resolved.parent not in lists["path_dirs"]
                or not os.access(resolved,os.X_OK)):
            raise ValueError("Counter tool not in explicit trusted XRT path")


def _tool(path,sha,abi,snapshot):
    if abi not in ("format","json"):
        raise ValueError("Explicit advertised XRT output ABI required")
    pinned=_CounterTool(sdk.file_pin({"path":str(path),"sha256":sha}),abi)
    pinned.check(snapshot)
    return pinned


def _query_report(tool,bdf,snapshot,deadline):
    with tempfile.TemporaryDirectory(prefix="ally-native-xdna-",dir="/tmp") as tmp:
        report=Path(tmp)/"report.json"
        flag,value=tool.selector()
        args=[str(tool.pin[1]),"examine","--device",bdf,"--report","aie-partitions",
              flag,value,"--output",str(report)]
        begin=time.monotonic_ns()
        sdk.run_bounded(args,snapshot.env(),min(20,launch._remaining(deadline)))
        end=time.monotonic_ns()
        # One nofollow bounded regular file; raw unrelated contexts never
        # retained or exposed. Exact known report schema only.
        raw=admission.bounded_read(report,xdna.MAX_JSON_BYTES)
        return raw,begin,end


def _validate_empty_capability(raw,bdf):
    # Before model/session creation there may be no contexts. Verify the
    # actual selected report schema/BDF and query shape, not hardware proof.
    item=xdna.decode(raw)
    if item["schema_version"]["schema"] not in xdna.SCHEMAS:
        raise ValueError("Unsupported counter report schema")
    devices=item["devices"]
    if not isinstance(devices,list) or len(devices)!=1:
        raise ValueError("Expected one counter report device")
    device=devices[0]
    if device["interface_type"]!="pcie" or device["device_id"].lower()!=bdf:
        raise ValueError("Counter capability BDF mismatch")
    partitions=device["aie_partitions"]["partitions"]
    if not isinstance(partitions,list):
        raise ValueError("Unsupported counter partitions")
    for row in partitions:
        if (not xdna.integer(row["num_cols"],"num_cols")
                or not isinstance(row["hw_contexts"],list)):
            raise ValueError("Unsupported counter context list")
        xdna.integer(row["start_col"],"start_col")


def _prepare_counter(path,sha,abi,snapshot,deadline):
    tool=_tool(path,sha,abi,snapshot)
    # No xrt-smi discovery from ambient PATH, no invented fallback ABI.
    raw=sdk.run_bounded([str(tool.pin[1]),"examine","--help"],snapshot.env(),
                        min(10,launch._remaining(deadline)))
    flag=tool.selector()[0]
    if not re.search(r"(?<![\w-])"+re.escape(flag)+r"(?![\w-])",raw.decode("utf-8",errors="replace")):
        raise ValueError("Pinned counter tool ABI not advertised")
    tool.check(snapshot)
    bdf=snapshot.manifest[0]["device_bdf"]
    report,_,_=_query_report(tool,bdf,snapshot,deadline)
    _validate_empty_capability(report,bdf)
    tool.check(snapshot)
    return tool

def _live_native(owner,bdf,snapshot):
    child=owner.children.get("native")
    if child is None or owner._observe(child) is not None:
        raise ValueError("Exact owned native leader not live")
    process=xdna.proc_identity(child.pid)
    if process["pid"]!=child.pid:
        raise ValueError("Counter target is not the owned native process")
    if sdk.device_snapshot(snapshot.manifest[0])!=snapshot.target:
        raise ValueError("Target accelerator changed")
    device=xdna.device_identity(bdf)
    if device!={"bdf":bdf,"vendor":"0x1022","device":"0x17f0","driver":"amdxdna"}:
        raise ValueError("Unexpected current XDNA identity")
    return process,device


def _capture(owner,manifest,bdf,snapshot,tool,deadline):
    # Derive PID only from exact own unreaped live native process. There
    # is no caller numeric PID, manual report file or previous-session path.
    launch._revalidate(manifest,bdf,snapshot,deadline)
    tool.check(snapshot)
    process,device=_live_native(owner,bdf,snapshot)
    raw,begin,end=_query_report(tool,bdf,snapshot,deadline)
    rows=xdna.contexts(xdna.decode(raw),bdf,process["pid"])
    if _live_native(owner,bdf,snapshot)!=(process,device):
        raise ValueError("Owned process/device changed during counter query")
    tool.check(snapshot)
    launch._revalidate(manifest,bdf,snapshot,deadline)
    snap=dict(schema=xdna.SCHEMA,origin="local_xrt_snapshot",process=process,device=device,
              sample_begin_monotonic_ns=begin,sample_end_monotonic_ns=end,
              report_sha256=hashlib.sha256(raw).hexdigest(),
              xrt_selector=tool.selector(),contexts=rows)
    xdna.verify_snapshot(snap)
    return snap


def _compare_owned(before,after,start,end,process,device,selector):
    # Only actual in-process collector snapshots from this exact live native
    # process are accepted at this private boundary. Synthetic fixtures or
    # copied prior-session records cannot authorize anything.
    for snap in (before,after):
        if (snap.get("origin")!="local_xrt_snapshot" or snap.get("process")!=process
                or snap.get("device")!=device or snap.get("xrt_selector")!=selector):
            raise ValueError("Counter evidence not from exact current native session")
    correlation=xdna.compare(before,after,start,end)
    if (correlation["status"]!="correlated_counter_activity"
            or correlation["process"]!=process or correlation["device"]!=device
            or correlation["hardware_attestation"] is not False
            or correlation["npu_only_verified"] is not False):
        raise ValueError("No current attributable counter activity")
    return correlation


def _stream_endpoint(manifest,model,root,bdf,digest,counter_path,counter_sha,abi,counter_digest,
                     generation,compile_timeout,admission_deadline,*fds,level=None):
    launch._normal_user()
    if level is not None: admission.vaiml_bytes(level)
    if (not sdk.SHA.fullmatch(digest) or not sdk.SHA.fullmatch(counter_digest)
            or not sdk.BDF.fullmatch(bdf)):
        raise ValueError("Invalid private diagnostic pin")
    for path in (manifest,model,root,counter_path):sdk.absolute(str(path))
    sc._validate_fds(fds)
    snapshot=launch._revalidate_digest(manifest,bdf,digest,admission_deadline)
    if dict(os.environ)!=snapshot.env():
        raise ValueError("Private diagnostic supervisor environment mismatch")
    launch._verify_current_python(snapshot)
    tool=_tool(counter_path,counter_sha,abi,snapshot)
    if tool.digest()!=counter_digest:
        raise ValueError("Counter tool snapshot changed")
    def check():
        # Reject-only hook at native READY/pre-model, post-model/pre-send,
        # and after strict compiler report immediately before GO.
        launch._revalidate(manifest,bdf,snapshot,admission_deadline)
        tool.check(snapshot)
        launch._remaining(admission_deadline)
    profile_args={} if level is None else {"level":level}
    sc.serve_inherited(root,model,compile_timeout,generation,admission_deadline,*fds,
                       idle_timeout=30,admission_check=check,**profile_args)


@dataclass(frozen=True)
class _OwnedPair:
    # Explicit future source owner supplies immutable owned bytes, exact
    # PairKey/revocation and independently retained digests. These are not
    # proof of GPU provenance, title ownership or presentation authority.
    key: result.PairKey
    revocation: int
    native_a: bytes
    native_b: bytes
    reduced_a: bytes
    reduced_b: bytes
    hashes: tuple

    def validate(self):
        if type(self.key) is not result.PairKey or type(self.revocation) is not int or not 0<self.revocation<result.U64:
            raise ValueError("Exact owned pair identity required")
        self.key.validate()
        size=self.key.width*self.key.height*4
        frames=(self.native_a,self.native_b,self.reduced_a,self.reduced_b)
        if (type(self.hashes) is not tuple or len(self.hashes)!=4 or
                any(type(x) is not bytes or len(x)!=n for x,n in zip(frames,(size,size,sc.FRAME_BYTES,sc.FRAME_BYTES))) or
                any(type(h) is not str or hashlib.sha256(x).hexdigest()!=h for x,h in zip(frames,self.hashes))):
            raise ValueError("Exact independently supplied owned pair digests required")
        import numpy as np
        for raw in frames[2:]:
            values=np.frombuffer(raw,"<f4")
            if not np.isfinite(values).all() or values.min()<0 or values.max()>1:
                raise ValueError("Invalid reduced FP32 input")
        self.check_deadline()

    def check_deadline(self):
        now=time.monotonic_ns()
        if not 0<self.key.a_pts<self.key.b_pts<=now<self.key.deadline<=self.key.a_pts+250_000_000:
            raise ValueError("Owned pair deadline expired or inconsistent")


class _Client:
    """Single exact private diagnostic controller; never returns field bytes."""
    def __init__(self,request,cancel,status,rs,ra,generation,*,level=None):
        self.fds=dict(request=request,cancel=cancel,status=status,rs=rs,ra=ra)
        self.generation=generation
        self.level=level
        self.profile_config={} if level is None else dict(
            requested_vaiml_level=level,config_sha256=hashlib.sha256(admission.vaiml_bytes(level)).hexdigest(),
            compiler_options_effective_verified=False)
        self.report=None
        self.last=None
        self.active=None
        self.chain=hashlib.sha256()
        self.records=[]
        self._reference=None
        self._captured=[]
        self.last_status_ns=None
        for fd in self.fds.values():os.set_blocking(fd,False)

    def close(self,name):
        fd=self.fds.pop(name,None)
        if fd is not None:os.close(fd)

    def cancel(self):
        self._captured.clear()
        self._reference=None
        fd=self.fds.get("cancel")
        if fd is not None:
            current=self.active or self.last
            try:os.write(fd,sc.CANCEL.pack(b"CX01",1,0,self.generation,current.pair if current else 0))
            except OSError:pass
        for name in list(self.fds):self.close(name)

    def _read(self,name,size,deadline,check=None):
        fd=self.fds[name]
        buf=bytearray()
        while len(buf)<size:
            if check is not None:check()
            if not select.select([fd],[],[],min(.05,launch._remaining(deadline)))[0]:continue
            try:block=os.read(fd,min(65536,size-len(buf)))
            except BlockingIOError:continue
            if not block:raise ValueError("Truncated private diagnostic record")
            buf.extend(block)
        launch._remaining(deadline)
        if check is not None:check()
        return bytes(buf)

    def _write(self,name,data,deadline):
        fd=self.fds[name]
        view=memoryview(data)
        while view:
            if not select.select([],[fd],[],min(.05,launch._remaining(deadline)))[1]:continue
            try:n=os.write(fd,view[:65536])
            except BlockingIOError:continue
            if n<=0:raise OSError("Private diagnostic no write progress")
            view=view[n:]

    def _eof(self,name,deadline):
        fd=self.fds[name]
        while True:
            if not select.select([fd],[],[],min(.05,launch._remaining(deadline)))[0]:continue
            try:block=os.read(fd,1)
            except BlockingIOError:continue
            if block:raise ValueError("Trailing private diagnostic record")
            return

    def _check_config(self,root):
        if admission.profile_result(root,self.level)!=self.profile_config:
            raise ValueError("Private native compiler options changed")

    def admit(self,root,deadline):
        raw=self._read("status",sc.STATUS.size,deadline)
        compiler=admission.report_summary(root)
        report=result.digest(compiler["report_sha256"])
        expected=sc._admitted_header(self.generation,deadline)+report+sc.ZERO+sc.ZERO
        if raw!=expected:raise ValueError("Exact compiler admission status mismatch")
        self._check_config(root)
        self.report=compiler

    def _stage_duplex(self,key,parts,check=None):
        # Single-threaded bounded duplex transfer. Drain tentative RS01 while
        # writing SC01, so neither ordinary pipe capacity can deadlock us.
        req,rs=self.fds["request"],self.fds["rs"]
        parts=iter(parts);pending=memoryview(next(parts))
        header=bytearray();payload=bytearray()
        while pending or len(header)<result.HEADER.size or len(payload)<result.PAYLOAD_BYTES:
            if check is not None:check()
            reads=[rs] if len(payload)<result.PAYLOAD_BYTES else []
            writes=[req] if pending else []
            readable,writable,_=select.select(reads,writes,[],min(.05,launch._remaining(key.deadline)))
            if req in writable:
                try:n=os.write(req,pending[:65536])
                except BlockingIOError:n=None
                if n is not None:
                    if n<=0:raise OSError("Private request no progress")
                    pending=pending[n:]
                    while not pending:
                        part=next(parts,None)
                        if part is None:break
                        pending=memoryview(part)
            if rs in readable:
                if len(header)<result.HEADER.size:
                    try:block=os.read(rs,result.HEADER.size-len(header))
                    except BlockingIOError:continue
                    if not block:raise ValueError("Missing tentative result header")
                    header.extend(block)
                    if len(header)==result.HEADER.size:
                        expected=sc._header(b"RS01",0,result.PAYLOAD_BYTES,key)
                        if (header[:sc.REQUEST.size]!=expected or header[84:116]!=result.PIN
                                or header[116:148]!=result.digest(self.report["report_sha256"])):
                            raise ValueError("Tentative result identity mismatch")
                else:
                    try:block=os.read(rs,min(65536,result.PAYLOAD_BYTES-len(payload)))
                    except BlockingIOError:continue
                    if not block:raise ValueError("Incomplete tentative field bytes")
                    payload.extend(block)
        launch._remaining(key.deadline)
        if check is not None:check()
        return bytes(header),bytes(payload)

    def exchange(self,root,key,a,b,*,_check=None):
        if self.report is None or len(self.records)>=native.MAX_PAIRS:
            raise ValueError("No admitted diagnostic session or pair limit")
        if len(a)!=sc.FRAME_BYTES or len(b)!=sc.FRAME_BYTES or type(a) is not bytes or type(b) is not bytes:
            raise ValueError("Fixed synthetic reduced frame size required")
        key.validate()
        if _check is not None:_check()
        if self._reference is not None:
            import reference_evidence as ref
            input_key=(ref.digest(a),ref.digest(b))
            if key.pair!=len(self.records)+1 or input_key!=self._reference.records[(key.pair-1)%3].key:
                raise ValueError("Unexpected actual RIFREF01 pair bytes/order")
        self._check_config(root)
        request=sc._header(b"SC01",sc.PAIR,native.INPUT_BYTES,key)
        sc._parse(request,self.generation,self.last)
        self.active=key
        started=time.monotonic_ns()
        header,payload=self._stage_duplex(key,(request,a,b),_check)
        receipt=self._read("ra",result.HEADER.size,key.deadline,_check)
        def receipt_current(current):
            if _check is not None:_check()
            return current==key and time.monotonic_ns()<key.deadline
        record=result.decode_with_receipt(header,payload,receipt,key,self.report["report_sha256"],receipt_current)
        # Exact RA01 first; SA01 status cannot independently authorize.
        profile=result.digest(record.profile_sha256)
        fields=result.digest(record.field_sha256)
        published=self._read("status",sc.STATUS.size,key.deadline,_check)
        self.last_status_ns=time.monotonic_ns()
        expected=sc._header(b"SA01",sc.PUBLISHED,0,key)+result.digest(self.report["report_sha256"])+profile+fields
        if published!=expected:
            raise ValueError("Private status/receipt evidence mismatch")
        del payload,header,receipt
        actual_profile=native.profile_record(root,key.generation,key.pair)
        if result.digest(actual_profile["sha256"])!=profile or admission.report_summary(root)!=self.report:
            raise ValueError("Independent compiler/profile evidence mismatch")
        self._check_config(root)
        retained=None
        if self._reference is not None and key.pair>1:
            import reference_evidence as ref
            if len(self._captured)>=MAX_MEASURED:
                raise ValueError("Reference measured pair limit")
            # Exact admitted provider output: undo transport RGBA interleave,
            # not a new inference or a conversion through lower precision.
            flow=ref.np.frombuffer(record.flow,"<f4").reshape(native.H,native.W,4)
            flow=flow.transpose(2,0,1).copy(order="C").reshape(1,4,native.H,native.W)
            mask=ref.np.frombuffer(record.mask,"<f4").reshape(1,1,native.H,native.W)
            retained=ref.Record(input_key,*ref.fields(flow,mask))
        del record
        ended=time.monotonic_ns()
        launch._remaining(key.deadline)
        if _check is not None:_check()
        if retained is not None:self._captured.append(retained)
        self.chain.update(published)
        self.last=key
        self.active=None
        self.records.append(dict(pair=key.pair,profile=actual_profile,
                                 fields_sha256=fields.hex(),pair_roundtrip_ns=ended-started))
        # No field output, even on successful receipt/counter correlation.

    def _exchange_owned(self,root,pair,current):
        """Reject-only owned input bridge into the existing physical diagnostic.

        Trusted synchronous control owner only; never expose field bytes or
        enable a production session. Caller owns exact group retirement.
        The callback must be bounded, nonreentrant and only observe source
        currency; even true cannot authorize GPU provenance or title identity.
        """
        record_count=len(self.records)
        try:
            if type(pair) is not _OwnedPair or not callable(current) or self._reference is not None:
                raise ValueError("Explicit owned pair diagnostic required")
            def check():
                pair.check_deadline()
                if current(pair) is not True:raise ValueError("Owned pair no longer current")
                pair.check_deadline()
            check()
            pair.validate()
            check()
            self.exchange(root,pair.key,pair.reduced_a,pair.reduced_b,_check=check)
            check()
            return dict(pair=pair.key.pair,generation=pair.key.generation,revocation=pair.revocation,
                        native_a_sha256=pair.hashes[0],native_b_sha256=pair.hashes[1],
                        reduced_a_sha256=pair.hashes[2],reduced_b_sha256=pair.hashes[3],
                        fields_sha256=self.records[-1]["fields_sha256"],source_authority=False,
                        hardware_verified=False,streaming_qualified=False,live_pipeline_verified=False)
        except BaseException:
            try:self.cancel()
            finally:del self.records[record_count:]
            raise

    def finish(self,root,deadline):
        if self.last is None:raise ValueError("No completed diagnostic pair")
        key=replace(self.last,deadline=deadline)
        self._check_config(root)
        self._write("request",sc._header(b"SC01",sc.FINISH,0,key),deadline)
        self.close("request")
        raw=self._read("status",sc.STATUS.size,deadline)
        expected=sc._header(b"SA01",sc.DONE,0,key)+result.digest(self.report["report_sha256"])+self.chain.digest()+sc.ZERO
        if raw!=expected:raise ValueError("Terminal status mismatch")
        for channel in ("status","rs","ra"):
            self._eof(channel,deadline);self.close(channel)
        self.recheck(root)

    def recheck(self,root):
        self._check_config(root)
        if admission.report_summary(root)!=self.report:
            raise ValueError("Compiler report changed")
        for item in self.records:
            if native.profile_record(root,self.generation,item["pair"])!=item["profile"]:
                raise ValueError("Completed profile changed")


def _spawn_stream(owner,native_argv,supervisor_argv,env,generation,*,level=None):
    """Outer direct groups and all seven private anonymous pipes."""
    # Construct every pipe CLOEXEC and record ownership before either spawn.
    if level is not None: admission.vaiml_bytes(level)
    pipes=[]
    try:
        for _ in range(7):
            pair=os.pipe2(os.O_CLOEXEC);pipes.extend(pair)
        if min(pipes)<3:raise ValueError("Standard descriptors must be present")
        nin_r,nin_w,nout_r,nout_w,req_r,req_w,cancel_r,cancel_w,status_r,status_w,rs_r,rs_w,ra_r,ra_w=pipes
        inherited=(nin_w,nout_r,req_r,cancel_r,status_w,rs_w,ra_w)
        sc._validate_fds(inherited)
        client=_Client(req_w,cancel_w,status_r,rs_r,ra_r,generation,level=level)
        native_child=subprocess.Popen(native_argv,stdin=nin_r,stdout=nout_w,stderr=subprocess.DEVNULL,
            env=env,cwd="/",close_fds=True,start_new_session=True)
        owner.children["native"]=native_child
        supervisor=subprocess.Popen(supervisor_argv+[str(fd) for fd in inherited],stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env,cwd="/",close_fds=True,
            pass_fds=inherited,start_new_session=True)
        owner.children["supervisor"]=supervisor
        # Only five controller endpoints survive in outer owner.
        for fd in (nin_r,nout_w,*inherited):
            os.close(fd);pipes.remove(fd)
        pipes.clear() # ownership transferred to client
        return client
    finally:
        for fd in pipes:os.close(fd)


def _synthetic_frames():
    # Deterministic local input only, not a motion estimator or real game.
    # Three normalized planar RGB patterns with horizontal translation.
    if sys.byteorder!="little":raise RuntimeError("Native LE diagnostic required")
    frames=[]
    for shift in (0,5,-3):
        values=array.array("f",(((x+shift)%native.W+3*y+17*c)%257/256
                               for c in range(3) for y in range(native.H) for x in range(native.W)))
        frames.append(values.tobytes())
    return frames


class DiagnosticFailure(RuntimeError):
    def __init__(self,cause,owner,client,cleanup_error):
        super().__init__("HOLD: private stream diagnostic "+type(cause).__name__)
        self.cause=cause;self.owner=owner;self.client=client;self.cleanup_error=cleanup_error

    def retry_cleanup(self,timeout=5):
        if self.client is not None:self.client.cancel();self.client=None
        statuses=self.owner.retire(timeout)
        self.owner.remove_cache()
        self.cleanup_error=None
        return statuses


def _launch_private_stream_diagnostic(manifest,model,expected_bdf,counter_path,counter_sha,abi,
                                     measured_pairs=4,compile_timeout=1800,*,level=None,
                                     reference_path=None,reference_sha256=None):
    """Explicit local synthetic qualification ONLY. No production launch.

    No outputs/fields exposed to renderer; no previous-session or caller
    snapshot input, no arbitrary PID, no hardware-attestation mint.
    """
    if level is not None: admission.vaiml_bytes(level)
    reference_requested=reference_path is not None or reference_sha256 is not None
    if reference_requested and (level is None or reference_path is None
            or type(reference_sha256) is not str or not sdk.SHA.fullmatch(reference_sha256)):
        raise ValueError("Paired reference options require explicit VAIML level")
    manifest=sdk.absolute(str(manifest));model=sdk.absolute(str(model));counter_path=sdk.absolute(str(counter_path))
    if (type(expected_bdf) is not str or not sdk.BDF.fullmatch(expected_bdf)
            or type(counter_sha) is not str or not sdk.SHA.fullmatch(counter_sha)
            or type(measured_pairs) is not int or not 1<=measured_pairs<=MAX_MEASURED
            or type(compile_timeout) is not int or not 1<=compile_timeout<=3600):
        raise ValueError("Explicit bounded diagnostic inputs required")
    admission_deadline=time.monotonic_ns()+(compile_timeout+100)*1_000_000_000
    snapshot=launch._prepare(manifest,expected_bdf,admission_deadline)
    tool=_prepare_counter(counter_path,counter_sha,abi,snapshot,admission_deadline)
    reference=None
    if reference_requested:
        import reference_evidence as ref
        if sys.byteorder!="little" or (native.H,native.W)!=(ref.H,ref.W):
            raise ValueError("Fixed little-endian RIFREF01 geometry required")
        frames=ref.fixed_frames()
        feeds=[dict(a=frames[i],b=frames[(i+1)%3]) for i in range(3)]
        reference=ref.load(sdk.absolute(str(reference_path)),reference_sha256,admission.PINNED,feeds)
        frames=tuple(ref.tensor(frame,3) for frame in frames)
        del feeds
    _,_,_,pins=snapshot.manifest
    owner=launch._Owner();client=None
    try:
        launch._revalidate(manifest,expected_bdf,snapshot,admission_deadline)
        tool.check(snapshot)
        launch._remaining(admission_deadline)
        native_argv=[str(pins["native_stream"][1]),"--stream-trusted-vitisai-only",
                     str(pins["ort_library"][1]),str(owner.cache)]
        generation=1
        supervisor_argv=[str(pins["python"][0]),"-I","-B",str(Path(__file__).resolve()),ENDPOINT,
                         str(manifest),str(model),str(owner.cache),expected_bdf,snapshot.digest(),
                         str(counter_path),counter_sha,abi,tool.digest(),str(generation),
                         str(compile_timeout),str(admission_deadline)]
        profile_args={}
        if level is not None:
            native_argv.append(f"--vaiml-level={level}")
            supervisor_argv.append(f"--vaiml-level={level}")
            profile_args={"level":level}
        client=_spawn_stream(owner,native_argv,supervisor_argv,snapshot.env(),generation,**profile_args)
        client.admit(owner.cache,admission_deadline)
        # Exact one native process/session retained throughout warmup,
        # baseline, measured pairs, after and only then FINISH.
        process,device=_live_native(owner,expected_bdf,snapshot)
        if reference is None:frames=_synthetic_frames()
        else:client._reference=reference
        def pair(i):
            return result.PairKey(generation,i,i,i+1,native.W,native.H,100+(i-1)*5,100+i*5,
                                  time.monotonic_ns()+MAX_PAIR_SECONDS*1_000_000_000)
        client.exchange(owner.cache,pair(1),frames[0],frames[1])
        before=_capture(owner,manifest,expected_bdf,snapshot,tool,
                        min(time.monotonic_ns()+20_000_000_000,client.last_status_ns+25_000_000_000))
        launch._remaining(client.last_status_ns+25_000_000_000)
        if before["process"]!=process or before["device"]!=device:
            raise ValueError("Warmup context not owned native session")
        _,_,rows=xdna.verify_snapshot(before)
        if any(row["command_submissions"]!=row["command_completions"] for row in rows.values()):
            raise ValueError("Warmup baseline has in-flight commands")
        start=time.monotonic_ns()
        for i in range(2,measured_pairs+2):
            client.exchange(owner.cache,pair(i),frames[(i-1)%3],frames[i%3])
        end=time.monotonic_ns()
        after=_capture(owner,manifest,expected_bdf,snapshot,tool,
                       min(time.monotonic_ns()+20_000_000_000,client.last_status_ns+25_000_000_000))
        launch._remaining(client.last_status_ns+25_000_000_000)
        correlation=_compare_owned(before,after,start,end,process,device,tool.selector())
        finish_deadline=time.monotonic_ns()+30_000_000_000
        client.finish(owner.cache,finish_deadline)
        owner.wait_success(finish_deadline)
        if owner.retire(min(5,launch._remaining(finish_deadline)))!={"native":0,"supervisor":0}:
            raise RuntimeError("Both exact native/supervisor exits required")
        client.recheck(owner.cache)
        launch._revalidate(manifest,expected_bdf,snapshot,finish_deadline)
        tool.check(snapshot)
        reference_result={}
        if reference is not None:
            if len(client._captured)!=measured_pairs:
                raise ValueError("Incomplete native reference captures")
            reference_result["offline_reference"]=ref.compare(reference,client._captured)
            client._captured.clear()
            client._reference=None
            client.recheck(owner.cache)
            launch._revalidate(manifest,expected_bdf,snapshot,finish_deadline)
            tool.check(snapshot)
            launch._remaining(finish_deadline)
        client.close("cancel")
        owner.remove_cache()
        return dict(status="private_native_synthetic_counter_correlation_only",
                    snapshot_sha256=snapshot.digest(),counter_tool_sha256=tool.pin[3],
                    model_sha256=admission.PINNED,compiler=client.report,**client.profile_config,**reference_result,
                    warmup_runs=1,measured_runs=measured_pairs,records=client.records,
                    before_report_sha256=before["report_sha256"],after_report_sha256=after["report_sha256"],
                    context_evidence=correlation,hardware_verified=False,npu_only_verified=False,
                    hardware_attestation=False,bf16_reference_compared=False,
                    streaming_qualified=False,live_pipeline_verified=False)
    except BaseException as cause:
        failure=DiagnosticFailure(cause,owner,client,None)
        try:failure.retry_cleanup()
        except BaseException as cleanup:failure.cleanup_error=cleanup
        raise failure from cause


def _endpoint_main():
    args=sys.argv[1:]
    if len(args) not in (20,21) or args[0]!=ENDPOINT:
        raise SystemExit("HOLD: private inherited diagnostic endpoint required")
    _,manifest,model,cache,bdf,digest,tool,sha,abi,tool_digest,generation,compile_timeout,deadline,*fds=args
    profile_args={}
    if len(args)==21:
        token=fds.pop(0)
        if token not in ("--vaiml-level=1","--vaiml-level=2","--vaiml-level=3"):
            raise ValueError("Invalid inherited VAIML level")
        profile_args={"level":int(token[-1])}
    _stream_endpoint(Path(manifest),Path(model),Path(cache),bdf,digest,Path(tool),sha,abi,tool_digest,
                     int(generation),int(compile_timeout),int(deadline),*map(int,fds),**profile_args)


if __name__=="__main__":
    try:_endpoint_main()
    except Exception as error:
        raise SystemExit("HOLD: private stream endpoint "+type(error).__name__) from None
