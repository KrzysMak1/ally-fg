"""No actual model or vendor Run; exact private boundaries and neutral wires."""
import hashlib
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch,Mock

import private_native_stream_diagnostic as d
from test_private_native_admission import ManifestFixture,BDF,NATIVE,VERSION,deadline


class TestStreamDiagnostic(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.fixture=ManifestFixture(Path(self.temp.name))
        # Only the synthetic fixture can create these fixed diagnostic files.
        # Attach bounded type metadata on failed admission without redirecting
        # private stdio or altering production receive/timeout behavior.
        admit=d._Client.admit
        def neutral_admit(client,root,until):
            try:return admit(client,root,until)
            except Exception as exc:
                for role in ("native","supervisor"):
                    try:
                        fd=os.open(root/("neutral-error-"+role),os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW|os.O_CLOEXEC)
                        try:code=os.read(fd,97).decode("ascii")
                        finally:os.close(fd)
                        phase,sep,kind=code.partition(":")
                        if (sep and phase in ("entry","descriptor-audit","native-admission","native-pairs",
                                "numpy-preload","supervisor-control") and 0<len(kind)<=64 and kind.isidentifier()):
                            exc.add_note("Neutral "+role+" exception: "+code)
                    except (OSError,UnicodeError):pass
                raise
        self.enterContext(patch.object(d._Client,"admit",new=neutral_admit))

    def test_native_neutral_wire_needs_no_site_packages(self):
        fixture=str(Path(__file__).resolve().with_name("private_stream_neutral_fixture.py"))
        cache=Path(self.temp.name)/"stdlib-cache";cache.mkdir(mode=0o700)
        model=b"neutral-stream-model"
        # Native endpoint is stdlib-only. Exact interpreter, no site/PYTHONPATH,
        # explicit synthetic bytes and bounded startup/terminal wire.
        child=subprocess.run([sys.executable,"-S","-B",fixture,"native",str(cache)],
            input=len(model).to_bytes(8,"little")+model+b"GO\n",capture_output=True,
            env=self.fixture.snapshot.env(),cwd="/",timeout=5)
        self.assertEqual(child.returncode,0,child.stderr[:1024].decode("ascii","replace"))
        self.assertEqual(child.stderr,b"")
        self.assertEqual(child.stdout,b"READY\nADMITTED\nDONE\n")
        self.assertEqual(d.admission.report_summary(cache)["counts"]["NPU"],1)

    def test_native_neutral_startup_diagnostic_does_not_change_stdout(self):
        fixture=str(Path(__file__).resolve().with_name("private_stream_neutral_fixture.py"))
        cache=Path(self.temp.name)/"bad-cache";cache.mkdir(mode=0o700)
        child=subprocess.run([sys.executable,"-S","-B",fixture,"native",str(cache)],
            input=b"\0"*8,capture_output=True,env=self.fixture.snapshot.env(),cwd="/",timeout=5)
        self.assertNotEqual(child.returncode,0)
        self.assertEqual(child.stdout,b"READY\n")
        self.assertEqual((cache/"neutral-error-native").read_bytes(),b"native-admission:AssertionError")

    def test_production_no_authority_before_any_model_or_go(self):
        with patch.object(d.launch,"_prepare") as prep,patch.object(d.admission,"pinned_model") as model, \
             patch.object(d,"_spawn_stream") as spawn,patch.object(d.native,"open_admitted") as open_admitted:
            with self.assertRaisesRegex(RuntimeError,"HOLD"):d._production_streaming_hold()
            prep.assert_not_called();model.assert_not_called();spawn.assert_not_called();open_admitted.assert_not_called()

    def counter(self):
        path=Path(self.fixture.cfg["xrt_root"])/"bin/xrt-smi"
        path.write_bytes(b"neutral-counter-tool");path.chmod(0o700)
        return path,hashlib.sha256(path.read_bytes()).hexdigest()

    def test_pinned_counter_tool_selector_and_no_ambient_environment(self):
        path,sha=self.counter()
        f=self.fixture
        def runner(args,env,_seconds):
            if "--help" in args:return b"examine --format JSON"
            report={"schema_version":{"schema":"JSON"},"devices":[{"interface_type":"pcie",
                    "device_id":BDF,"aie_partitions":{"partitions":[]}}]}
            import json
            Path(args[-1]).write_text(json.dumps(report))
            return b""
        with patch.object(d.sdk,"run_bounded",side_effect=runner) as run:
            tool=d._prepare_counter(path,sha,"format",f.snapshot,deadline())
            self.assertEqual(tool.selector(),["--format","JSON"])
            self.assertEqual(run.call_args_list[0].args[0],[str(path),"examine","--help"])
            self.assertEqual(run.call_args_list[0].args[1],f.snapshot.env())
            self.assertEqual(run.call_args.args[0][1:-1],["examine","--device",BDF,"--report","aie-partitions","--format","JSON","--output"])
            self.assertEqual(run.call_args.args[1],f.snapshot.env())
        path.write_bytes(b"changed")
        with self.assertRaises(ValueError):tool.check(f.snapshot)

    def test_missing_counter_capability_or_generic_refuses_before_stream(self):
        f=self.fixture
        path,sha=self.counter()
        with patch.object(d.launch,"_prepare",return_value=f.snapshot), \
             patch.object(d.sdk,"run_bounded",return_value=b"no JSON selector"), \
             patch.object(d,"_spawn_stream") as spawn,patch.object(d.admission,"pinned_model") as model:
            with self.assertRaises(ValueError):
                d._launch_private_stream_diagnostic(f.path,Path("/nonexistent-model"),BDF,path,sha,"format",1,30)
            spawn.assert_not_called();model.assert_not_called()
        with patch.object(d.sdk,"run_bounded",return_value=NATIVE.replace(b"vitisai_available=true",b"vitisai_available=false")), \
             patch.object(d.sdk,"device_snapshot") as device,patch.object(d,"_prepare_counter") as counter, \
             patch.object(d,"_spawn_stream") as spawn,patch.object(d.admission,"pinned_model") as model:
            with self.assertRaises(ValueError):
                d._launch_private_stream_diagnostic(f.path,Path("/nonexistent-model"),BDF,path,sha,"format",1,30)
            device.assert_not_called();counter.assert_not_called();spawn.assert_not_called();model.assert_not_called()

    def test_counter_report_capability_wrong_bdf_before_launch(self):
        f=self.fixture;path,sha=self.counter()
        import json
        def runner(args,_env,_seconds):
            if "--help" in args:return b"examine --format JSON"
            Path(args[-1]).write_text(json.dumps({"schema_version":{"schema":"JSON"},
                "devices":[{"interface_type":"pcie","device_id":"0000:01:00.2","aie_partitions":{"partitions":[]}}]}))
            return b""
        with patch.object(d.launch,"_prepare",return_value=f.snapshot), \
             patch.object(d.sdk,"run_bounded",side_effect=runner), \
             patch.object(d,"_spawn_stream") as spawn,patch.object(d.admission,"pinned_model") as model:
            with self.assertRaises(ValueError):
                d._launch_private_stream_diagnostic(f.path,Path("/nonexistent-model"),BDF,path,sha,"format",1,30)
            spawn.assert_not_called();model.assert_not_called()

    def test_reject_only_hook_before_model_send_and_go(self):
        for stop in (1,2,3):
            with self.subTest(stop=stop):
                check=Mock(side_effect=[None]*(stop-1)+[ValueError("snapshot changed")])
                child=Mock()
                with patch.object(d.admission,"marker"),patch.object(d.admission,"pinned_model",return_value=b"neutral") as model, \
                     patch.object(d.admission,"report_summary",return_value={"report_sha256":"a"*64}), \
                     patch.object(d.admission,"write_all") as write:
                    with self.assertRaises(ValueError):
                        d.native.open_admitted(child,Path("/neutral"),Path("/nonexistent-model"),30,admission_check=check)
                    self.assertEqual(model.call_count,0 if stop==1 else 1)
                    self.assertEqual(write.call_count,0 if stop<3 else 2)
                    self.assertFalse(any(c.args[1]==b"GO\n" for c in write.call_args_list))

    def test_actual_neutral_seven_pipe_stream_discards_fields_and_exact_terminal(self):
        owner=d.launch._Owner()
        client=None
        try:
            fixture=str(Path(__file__).resolve().with_name("private_stream_neutral_fixture.py"))
            until=deadline(5)
            native_argv=[sys.executable,"-B",fixture,"native",str(owner.cache)]
            supervisor_argv=[sys.executable,"-B",fixture,"supervisor",str(owner.cache),"1",str(until)]
            env=self.fixture.snapshot.env()
            if "PYTHONPATH" in os.environ:env["PYTHONPATH"]=os.environ["PYTHONPATH"]
            client=d._spawn_stream(owner,native_argv,supervisor_argv,env,1)
            client.admit(owner.cache,until)
            data=bytes(d.sc.FRAME_BYTES)
            for i in (1,2):
                k=d.result.PairKey(1,i,i,i+1,384,256,100+(i-1)*5,100+i*5,deadline())
                self.assertIsNone(client.exchange(owner.cache,k,data,data))
            self.assertEqual(len(client.records),2)
            for row in client.records:
                self.assertEqual(set(row),{"pair","profile","fields_sha256","pair_roundtrip_ns"})
                self.assertEqual(row["fields_sha256"],"0a1102557bb4e8249f76e6043a41aae20be6d69c7fab371a1f05d192ebb3a4bc")
            finish=deadline()
            client.finish(owner.cache,finish)
            owner.wait_success(finish)
            self.assertEqual(owner.retire(),{"native":0,"supervisor":0})
            client.recheck(owner.cache)
        finally:
            if client:client.cancel()
            owner.retire()
            owner.remove_cache()

    def test_owned_pair_requires_exact_hashes_and_normalized_input(self):
        now=time.monotonic_ns();key=d.result.PairKey(1,1,1,2,2,2,now-10,now,now-10+250_000_000)
        full=bytes(16);a=bytes(d.sc.FRAME_BYTES);frames=(full,full,a,a)
        hashes=tuple(hashlib.sha256(x).hexdigest() for x in frames)
        d._OwnedPair(key,1,*frames,hashes).validate()
        with self.assertRaises(ValueError):d._OwnedPair(key,1,*frames,("0"*64,*hashes[1:])).validate()
        import struct
        invalid=struct.pack("<f",float("nan"))+a[4:]
        frames=(full,full,invalid,a);hashes=tuple(hashlib.sha256(x).hexdigest() for x in frames)
        with self.assertRaises(ValueError):d._OwnedPair(key,1,*frames,hashes).validate()

    def test_actual_owned_pair_metadata_and_stale_cancel(self):
        owner=d.launch._Owner();client=None
        try:
            fixture=str(Path(__file__).resolve().with_name("private_stream_neutral_fixture.py"))
            until=deadline(5);env=self.fixture.snapshot.env()
            if "PYTHONPATH" in os.environ:env["PYTHONPATH"]=os.environ["PYTHONPATH"]
            client=d._spawn_stream(owner,[sys.executable,"-B",fixture,"native",str(owner.cache)],
                [sys.executable,"-B",fixture,"supervisor",str(owner.cache),"1",str(until)],env,1)
            client.admit(owner.cache,until)
            full=bytes(384*256*4);reduced=bytes(d.sc.FRAME_BYTES)
            frames=(full,full,reduced,reduced);digests=tuple(hashlib.sha256(x).hexdigest() for x in frames)
            now=time.monotonic_ns()
            key=d.result.PairKey(1,1,1,2,384,256,now-10,now,now-10+250_000_000)
            pair=d._OwnedPair(key,17,*frames,digests)
            out=client._exchange_owned(owner.cache,pair,lambda obj:obj is pair)
            self.assertEqual(out["native_a_sha256"],digests[0]);self.assertEqual(out["reduced_b_sha256"],digests[3])
            self.assertFalse(out["source_authority"]);self.assertFalse(out["hardware_verified"])
            self.assertEqual(out["fields_sha256"],"0a1102557bb4e8249f76e6043a41aae20be6d69c7fab371a1f05d192ebb3a4bc")
            now=time.monotonic_ns();key2=d.result.PairKey(1,2,3,4,384,256,now-10,now,now-10+250_000_000)
            pair2=d._OwnedPair(key2,17,*frames,digests);calls=0
            def current(obj):
                nonlocal calls
                calls+=1;return obj is pair2 and calls<7
            with self.assertRaisesRegex(ValueError,"no longer current"):
                client._exchange_owned(owner.cache,pair2,current)
            self.assertFalse(client.fds);self.assertEqual(len(client.records),1)
        finally:
            if client:client.cancel()
            owner.retire();owner.remove_cache()

    def test_actual_neutral_explicit_vaiml_config_and_mutation(self):
        fixture=str(Path(__file__).resolve().with_name("private_stream_neutral_fixture.py"))
        for mutate in (False,True):
            with self.subTest(mutate=mutate):
                owner=d.launch._Owner();client=None
                try:
                    until=deadline(5)
                    env=self.fixture.snapshot.env()
                    if "PYTHONPATH" in os.environ:env["PYTHONPATH"]=os.environ["PYTHONPATH"]
                    client=d._spawn_stream(owner,
                        [sys.executable,"-B",fixture,"native",str(owner.cache),"--vaiml-level=2"],
                        [sys.executable,"-B",fixture,"supervisor",str(owner.cache),"1",str(until),"--vaiml-level=2"],
                        env,1,level=2)
                    client.admit(owner.cache,until)
                    self.assertEqual(client.profile_config,
                                     d.admission.profile_result(owner.cache,2))
                    data=bytes(d.sc.FRAME_BYTES)
                    k=d.result.PairKey(1,1,1,2,384,256,100,105,deadline())
                    client.exchange(owner.cache,k,data,data)
                    if mutate:
                        (owner.cache/"rife_vaiml.json").write_bytes(d.admission.vaiml_bytes(3))
                        k=d.result.PairKey(1,2,2,3,384,256,105,110,deadline())
                        with self.assertRaises(ValueError):client.exchange(owner.cache,k,data,data)
                        self.assertEqual(len(client.records),1)
                    else:
                        finish=deadline();client.finish(owner.cache,finish)
                        owner.wait_success(finish)
                        self.assertEqual(owner.retire(),{"native":0,"supervisor":0})
                        client.recheck(owner.cache)
                finally:
                    if client:client.cancel()
                    owner.retire();owner.remove_cache()

    def test_actual_mismatched_native_level_refuses_before_model(self):
        fixture=str(Path(__file__).resolve().with_name("private_stream_neutral_fixture.py"))
        owner=d.launch._Owner();client=None
        try:
            until=deadline(5);env=self.fixture.snapshot.env()
            if "PYTHONPATH" in os.environ:env["PYTHONPATH"]=os.environ["PYTHONPATH"]
            client=d._spawn_stream(owner,
                [sys.executable,"-B",fixture,"native",str(owner.cache),"--vaiml-level=1"],
                [sys.executable,"-B",fixture,"supervisor",str(owner.cache),"1",str(until),"--vaiml-level=2"],
                env,1,level=2)
            with self.assertRaises((ValueError,TimeoutError,OSError)):client.admit(owner.cache,until)
            self.assertIsNone(client.report)
            self.assertFalse((owner.cache/"vitisai_ep_report.json").exists())
            self.assertEqual(client.records,[])
        finally:
            if client:client.cancel()
            owner.retire();owner.remove_cache()

    def test_explicit_config_change_during_native_run_no_receipt(self):
        fixture=str(Path(__file__).resolve().with_name("private_stream_neutral_fixture.py"))
        owner=d.launch._Owner();client=None
        try:
            until=deadline(5);env=self.fixture.snapshot.env()
            if "PYTHONPATH" in os.environ:env["PYTHONPATH"]=os.environ["PYTHONPATH"]
            client=d._spawn_stream(owner,
                [sys.executable,"-B",fixture,"native",str(owner.cache),"--vaiml-level=3",
                 "--mutate-config-before-response"],
                [sys.executable,"-B",fixture,"supervisor",str(owner.cache),"1",str(until),"--vaiml-level=3"],
                env,1,level=3)
            client.admit(owner.cache,until)
            data=bytes(d.sc.FRAME_BYTES)
            k=d.result.PairKey(1,1,1,2,384,256,100,105,deadline())
            with self.assertRaises((ValueError,TimeoutError,OSError)):client.exchange(owner.cache,k,data,data)
            self.assertEqual(client.records,[])
            self.assertNotEqual((owner.cache/"rife_vaiml.json").read_bytes(),d.admission.vaiml_bytes(3))
        finally:
            if client:client.cancel()
            owner.retire();owner.remove_cache()

    def test_outer_explicit_level_propagates_exact_args_before_model(self):
        f=self.fixture;path,sha=self.counter()
        tool=d._tool(path,sha,"format",f.snapshot)
        with patch.object(d.launch,"_prepare",return_value=f.snapshot) as prepare, \
             patch.object(d.launch,"_revalidate"),patch.object(d,"_prepare_counter",return_value=tool), \
             patch.object(d,"_spawn_stream",side_effect=ValueError("neutral no launch")) as spawn, \
             patch.object(d.admission,"pinned_model") as model:
            for level in (True,0,4,"2"):
                with self.assertRaises(ValueError):
                    d._launch_private_stream_diagnostic(f.path,Path("/nonexistent-model"),BDF,path,sha,"format",1,30,level=level)
            prepare.assert_not_called();spawn.assert_not_called();model.assert_not_called()
            for level in (1,2,3):
                with self.assertRaises(d.DiagnosticFailure):
                    d._launch_private_stream_diagnostic(f.path,Path("/nonexistent-model"),BDF,path,sha,"format",1,30,level=level)
                args=spawn.call_args
                self.assertEqual(args.args[1][-1],f"--vaiml-level={level}")
                self.assertEqual(args.args[2][-1],f"--vaiml-level={level}")
                self.assertEqual(args.kwargs,{"level":level})
                model.assert_not_called()

    def test_missing_same_session_context_after_warmup_no_summary_and_cleanup(self):
        # Actual neutral native+supervisor wire, but a synthetic empty
        # counter report cannot qualify the native PID. No physical query.
        f=self.fixture;path,sha=self.counter()
        tool=d._tool(path,sha,"format",f.snapshot)
        fixture=str(Path(__file__).resolve().with_name("private_stream_neutral_fixture.py"))
        actual_spawn=d._spawn_stream
        def neutral_spawn(owner,_native,_supervisor,env,generation):
            until=int(_supervisor[-1])
            env=dict(env)
            if "PYTHONPATH" in os.environ:env["PYTHONPATH"]=os.environ["PYTHONPATH"]
            return actual_spawn(owner,[sys.executable,"-B",fixture,"native",str(owner.cache)],
                [sys.executable,"-B",fixture,"supervisor",str(owner.cache),str(generation),str(until)],env,generation)
        import json
        empty=json.dumps({"schema_version":{"schema":"JSON"},"devices":[{"interface_type":"pcie",
            "device_id":BDF,"aie_partitions":{"partitions":[]}}]}).encode()
        with patch.object(d.launch,"_prepare",return_value=f.snapshot), \
             patch.object(d.launch,"_revalidate"),patch.object(d,"_prepare_counter",return_value=tool), \
             patch.object(d,"_spawn_stream",side_effect=neutral_spawn), \
             patch.object(d,"_synthetic_frames",return_value=[bytes(d.sc.FRAME_BYTES)]*3), \
             patch.object(d.sdk,"device_snapshot",return_value=f.target), \
             patch.object(d.xdna,"device_identity",return_value={"bdf":BDF,"vendor":"0x1022","device":"0x17f0","driver":"amdxdna"}), \
             patch.object(d,"_query_report",return_value=(empty,1,2)):
            with self.assertRaises(d.DiagnosticFailure) as failure:
                d._launch_private_stream_diagnostic(f.path,Path("/nonexistent-model"),BDF,path,sha,"format",1,30)
            self.assertIsInstance(failure.exception.cause,ValueError)
            self.assertIsNone(failure.exception.cleanup_error)
            self.assertEqual(set(failure.exception.owner.statuses),{"native","supervisor"})
            self.assertIsNone(failure.exception.owner.cache)
            self.assertIsNone(failure.exception.client)

    def test_full_neutral_diagnostic_bracket_summary_never_enables_output(self):
        self._full_neutral(None)

    def test_full_neutral_explicit_level_bracket_summary_never_enables_output(self):
        self._full_neutral(2)

    def test_full_neutral_reference_exact_native_bytes_and_lanes(self):
        self._full_neutral(2,reference=True)

    def test_reference_single_measured_no_extra_native_runs(self):
        self._full_neutral(3,reference=True,pairs=1)

    def test_reference_counter_failure_no_comparison_or_retained_fields(self):
        self._full_neutral(1,reference=True,counter_failure=True)

    def _reference_fixture(self):
        import reference_evidence as ref
        frames=ref.fixed_frames()
        keys=[ref.input_key(dict(a=frames[i],b=frames[(i+1)%3])) for i in range(3)]
        raw=ref.HEADER.pack(ref.MAGIC,bytes.fromhex(ref.MODEL),ref.H,ref.W,3)
        for i,key in enumerate(keys):
            flow=ref.np.empty((1,4,ref.H,ref.W),ref.np.float32)
            for lane,value in enumerate((1.,-2.,3.,-4.)):flow[0,lane]=value+i
            mask=ref.np.full((1,1,ref.H,ref.W),.25+i*.125,ref.np.float32)
            raw+=bytes.fromhex(key[0])+bytes.fromhex(key[1])+b"".join(ref.fields(flow,mask))
        path=Path(self.temp.name)/"reference.rifref01";path.write_bytes(raw)
        return path,ref.digest(raw)

    def test_reference_options_and_wrong_hash_fail_before_spawn(self):
        f=self.fixture;path,sha=self.counter();reference,digest=self._reference_fixture()
        tool=d._tool(path,sha,"json",f.snapshot)
        with patch.object(d.launch,"_prepare",return_value=f.snapshot) as prepare, \
             patch.object(d,"_prepare_counter",return_value=tool),patch.object(d,"_spawn_stream") as spawn:
            for options in (dict(reference_path=reference,reference_sha256=digest),
                            dict(level=2,reference_path=reference),dict(level=2,reference_sha256=digest)):
                with self.assertRaises(ValueError):
                    d._launch_private_stream_diagnostic(f.path,Path("/nonexistent-model"),BDF,path,sha,"json",1,30,**options)
            prepare.assert_not_called()
            with self.assertRaises(ValueError):
                d._launch_private_stream_diagnostic(f.path,Path("/nonexistent-model"),BDF,path,sha,"json",1,30,
                    level=2,reference_path=reference,reference_sha256="1"*64)
            spawn.assert_not_called()

    def _full_neutral(self,requested_level,reference=False,pairs=2,counter_failure=False):
        # Actual complete 7-pipe launcher/controller/neutral peer transport.
        # Only SDK, deterministic input and counter-query/device metadata are
        # mocked; real direct native PID is used. This is parser/lifecycle
        # coverage, not physical counter or hardware verification.
        f=self.fixture;path,sha=self.counter()
        tool=d._tool(path,sha,"json",f.snapshot)
        fixture=str(Path(__file__).resolve().with_name("private_stream_neutral_fixture.py"))
        actual_spawn=d._spawn_stream
        owners=[]
        def neutral_spawn(owner,_native,_supervisor,env,generation,*,level=None):
            owners.append(owner)
            self.assertEqual(level,requested_level)
            token=[] if level is None else [f"--vaiml-level={level}"]
            until=int(_supervisor[-1 if level is None else -2])
            if token:
                self.assertEqual(_native[-1:],token)
                self.assertEqual(_supervisor[-1:],token)
            env=dict(env)
            if "PYTHONPATH" in os.environ:env["PYTHONPATH"]=os.environ["PYTHONPATH"]
            return actual_spawn(owner,[sys.executable,"-B",fixture,"native",str(owner.cache)]+token+(["--reference"] if reference else []),
                [sys.executable,"-B",fixture,"supervisor",str(owner.cache),str(generation),str(until)]+token,
                env,generation,level=level)
        import json
        samples=[]
        def query(_tool,bdf,_snapshot,_deadline):
            owner=owners[0]
            pid=owner.children["native"].pid
            self.assertIsNone(owner._observe(owner.children["native"]))
            count=4 if not samples or counter_failure else 7
            now=time.monotonic_ns()
            report={"schema_version":{"schema":"JSON"},"devices":[{"interface_type":"pcie",
                "device_id":bdf,"aie_partitions":{"partitions":[{"start_col":"0","num_cols":"4","hw_contexts":[
                    {"pid":pid,"context_id":"9","status":"Idle","command_submissions":str(count),
                     "command_completions":str(count),"errors":"0"}]}]}}]}
            samples.append(pid)
            return json.dumps(report).encode(),now,now+1
        options={}
        if reference:
            ref_path,ref_sha=self._reference_fixture()
            options=dict(reference_path=ref_path,reference_sha256=ref_sha)
        import reference_evidence as ref
        real_compare=ref.compare
        def checked_compare(reference,captured):
            self.assertEqual(owners[0].statuses,{"native":0,"supervisor":0})
            return real_compare(reference,captured)
        clients=[]
        old_spawn=neutral_spawn
        def observe_spawn(*args,**kwargs):
            client=old_spawn(*args,**kwargs);clients.append(client);return client
        with patch.object(ref,"compare",side_effect=checked_compare) as compare, \
             patch.object(d.launch,"_prepare",return_value=f.snapshot), \
             patch.object(d.launch,"_revalidate"),patch.object(d,"_prepare_counter",return_value=tool), \
             patch.object(d,"_spawn_stream",side_effect=observe_spawn), \
             patch.object(d,"_synthetic_frames",return_value=[bytes(d.sc.FRAME_BYTES)]*3) as old_frames, \
             patch.object(d.sdk,"device_snapshot",return_value=f.target), \
             patch.object(d.xdna,"device_identity",return_value={"bdf":BDF,"vendor":"0x1022","device":"0x17f0","driver":"amdxdna"}), \
             patch.object(d,"_query_report",side_effect=query):
            if counter_failure:
                with self.assertRaises(d.DiagnosticFailure):
                    d._launch_private_stream_diagnostic(f.path,Path("/nonexistent-model"),BDF,path,sha,"json",pairs,30,level=requested_level,**options)
                compare.assert_not_called()
                self.assertEqual(clients[0]._captured,[])
                self.assertIsNone(clients[0]._reference)
                self.assertIsNone(owners[0].cache)
                return
            summary=d._launch_private_stream_diagnostic(f.path,Path("/nonexistent-model"),BDF,path,sha,"json",pairs,30,level=requested_level,**options)
            if reference:old_frames.assert_not_called();compare.assert_called_once()
            else:compare.assert_not_called()
            self.assertEqual(clients[0]._captured,[])
            self.assertIsNone(clients[0]._reference)
        if reference:
            info=summary["offline_reference"]
            self.assertEqual(info["reference_sha256"],ref_sha)
            self.assertIs(info["fp32_reference_provenance_verified"],False)
            self.assertIs(info["output_quality_verified"],False)
            self.assertEqual([x["reference_pair"] for x in info["measured_pairs"]],list(range(1,pairs+1)))
            for i,row in enumerate(info["measured_pairs"],1):
                self.assertEqual(row["flow_abs_error"]["max"],i)
                self.assertEqual(row["flow_abs_error"]["mean"],i)
                self.assertEqual(row["mask_abs_error"]["max"],i*.125)
        else:self.assertNotIn("offline_reference",summary)
        self.assertEqual(len(samples),2)
        self.assertEqual(samples[0],samples[1])
        self.assertEqual(summary["context_evidence"]["process"]["pid"],samples[0])
        self.assertEqual(summary["context_evidence"]["context_deltas"],[{"context_id":9,"submitted":3,"completed":3}])
        self.assertEqual(summary["status"],"private_native_synthetic_counter_correlation_only")
        if requested_level is not None:
            self.assertEqual(summary["requested_vaiml_level"],requested_level)
            self.assertEqual(summary["config_sha256"],hashlib.sha256(d.admission.vaiml_bytes(requested_level)).hexdigest())
            self.assertIs(summary["compiler_options_effective_verified"],False)
        else:
            self.assertNotIn("requested_vaiml_level",summary)
        self.assertEqual((summary["warmup_runs"],summary["measured_runs"]),(1,pairs))
        self.assertEqual(len(summary["records"]),pairs+1)
        for record in summary["records"]:
            self.assertEqual(set(record),{"pair","profile","fields_sha256","pair_roundtrip_ns"})
        for key in ("hardware_verified","npu_only_verified","hardware_attestation",
                    "bf16_reference_compared","streaming_qualified","live_pipeline_verified"):
            self.assertIs(summary[key],False)
        self.assertEqual(owners[0].statuses,{"native":0,"supervisor":0})
        self.assertIsNone(owners[0].cache)

    def test_counter_correlation_cannot_reuse_fixture_or_other_process(self):
        process={"pid":77,"start_ticks":123,"boot_id":"12345678-1234-1234-1234-123456789abc"}
        device={"bdf":BDF,"vendor":"0x1022","device":"0x17f0","driver":"amdxdna"}
        selector=["--format","JSON"]
        def snap(origin,pid,begin,end,count):
            return dict(schema=d.xdna.SCHEMA,origin=origin,process=dict(process,pid=pid),
                        device=device,xrt_selector=selector,sample_begin_monotonic_ns=begin,
                        sample_end_monotonic_ns=end,report_sha256="a"*64,
                        contexts=[dict(context_id=1,partition_start=0,partition_columns=4,
                                       command_submissions=count,command_completions=count,errors=0)])
        for before,after in [(snap("synthetic_fixture",77,1,2,1),snap("synthetic_fixture",77,5,6,2)),
                             (snap("local_xrt_snapshot",77,1,2,1),snap("local_xrt_snapshot",88,5,6,2)),
                             (snap("local_xrt_snapshot",77,1,2,1),snap("local_xrt_snapshot",77,5,6,1))]:
            with self.assertRaises(ValueError):
                d._compare_owned(before,after,3,4,process,device,selector)
        # Parser arithmetic only on deliberately synthetic local-shaped
        # records. Even this mocked positive correlation grants no flag.
        got=d._compare_owned(snap("local_xrt_snapshot",77,1,2,1),snap("local_xrt_snapshot",77,5,6,2),
                             3,4,process,device,selector)
        self.assertIs(got["hardware_attestation"],False)
        self.assertIs(got["npu_only_verified"],False)

    def test_positive_capture_exact_owned_pid_selector_and_context_filter(self):
        # Actual direct child identity and real bounded report file/parser;
        # only local hardware query/device metadata are synthetic in test.
        import json
        import subprocess
        f=self.fixture;path,sha=self.counter()
        owner=d.launch._Owner()
        child=subprocess.Popen([sys.executable,"-I","-B","-c","import time;time.sleep(20)"],
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            close_fds=True,start_new_session=True)
        owner.children["native"]=child
        device={"bdf":BDF,"vendor":"0x1022","device":"0x17f0","driver":"amdxdna"}
        target={"pid":child.pid,"context_id":"7","status":"Idle",
                "command_submissions":"4","command_completions":"4","errors":"0"}
        foreign={"pid":child.pid+1,"name":"unrelated-process"}
        report={"schema_version":{"schema":"JSON"},"devices":[{"interface_type":"pcie",
                "device_id":BDF,"aie_partitions":{"partitions":[{"start_col":"0","num_cols":"4",
                "hw_contexts":[target,foreign]}]}}]}
        raw=json.dumps(report).encode()
        try:
            for abi in ("format","json"):
                tool=d._tool(path,sha,abi,f.snapshot)
                def query(args,env,_seconds):
                    self.assertEqual(args[0],str(path))
                    self.assertEqual(args[1:6],["examine","--device",BDF,"--report","aie-partitions"])
                    self.assertEqual(args[6:8],tool.selector())
                    self.assertEqual(env,f.snapshot.env())
                    Path(args[-1]).write_bytes(raw)
                    return b""
                with patch.object(d.sdk,"device_snapshot",return_value=f.target), \
                     patch.object(d.xdna,"device_identity",return_value=device), \
                     patch.object(d.sdk,"run_bounded",side_effect=query):
                    captured=d._capture(owner,f.path,BDF,f.snapshot,tool,deadline())
                    begin,end,rows=d.xdna.verify_snapshot(captured)
                    self.assertLess(begin,end)
                    self.assertEqual(captured["process"],d.xdna.proc_identity(child.pid))
                    self.assertEqual(captured["device"],device)
                    self.assertEqual(captured["xrt_selector"],tool.selector())
                    self.assertEqual(captured["report_sha256"],hashlib.sha256(raw).hexdigest())
                    self.assertEqual(list(rows),[7])
                    self.assertNotIn("unrelated-process",json.dumps(captured))
        finally:
            owner.retire()
            owner.remove_cache()

    def test_synthetic_input_fixed_normalized_planar_bytes(self):
        frames=d._synthetic_frames()
        self.assertEqual(len(frames),3)
        self.assertTrue(all(type(f) is bytes and len(f)==d.sc.FRAME_BYTES for f in frames))
        self.assertEqual(len(set(frames)),3)


if __name__=="__main__":unittest.main()
