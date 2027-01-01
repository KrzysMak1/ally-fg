"""Private admission-only launcher tests. Neutral fixtures, no vendor Run."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import select
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import private_native_admission as p

BDF="0000:01:00.1"
MODEL=b"neutral-admission-model"
REPORT={"deviceStat":[{"name":"all","nodeNum":1},{"name":"NPU","nodeNum":1}]}
VERSION="1.25.0-test"
NATIVE=("ort_version="+VERSION+"\nort_c_api_25_available=true\n"
        "run_options_profiling_api_callable=true\nregistered_provider_count=2\n"
        "vitisai_available=true\nstatus=api_surface_only\n"
        "session_created=false\nmodel_inference_run=false\nhardware_verified=false\n"
        "streaming_qualified=false\n").encode()


def deadline(seconds=5):return time.monotonic_ns()+int(seconds*1e9)


class ManifestFixture:
    def __init__(self,root):
        self.root=root
        sdk=root/"sdk";xrt=root/"xrt";venv=root/"venv"
        lib=sdk/"lib";xlib=xrt/"lib"
        for path in (lib,xlib,xrt/"bin",venv/"bin",venv/"lib"):path.mkdir(parents=True)
        self.files={"native_probe":root/"probe","native_stream":root/"stream",
                    "ort_library":lib/"libort.so","python":venv/"bin/python",
                    "python_ort_extension":venv/"lib/pybind.so",
                    "xrt_version_json":xrt/"version.json","xrt_core":xlib/"xrt.so","xdna_shim":xlib/"shim.so"}
        for role,path in self.files.items():
            path.write_bytes(role.encode() if role!="xrt_version_json" else b'{"BUILD_VERSION":"2.26.89"}')
            path.chmod(0o700)
        self.path=root/"manifest.json"
        self.cfg={"release":p.sdk.RELEASE,"ort_version":VERSION,"xrt_version":"2.26.89",
                  "sdk_root":str(sdk),"xrt_root":str(xrt),"venv_root":str(venv),
                  "lib_dirs":[str(lib),str(xlib)],"path_dirs":[str(xrt/"bin"),"/usr/bin"],
                  "device_bdf":BDF,"device_node":"accel0","artifacts":{}}
        self.save()
        self.target=(BDF,"accel0","261:0",1,2,3,4)
        self.snapshot=p._Snapshot(p.sdk.manifest(self.path),self.target)

    def save(self):
        self.cfg["artifacts"]={role:{"path":str(path),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
                               for role,path in self.files.items()}
        self.path.write_text(json.dumps(self.cfg))


class TestPrivateAdmission(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture=ManifestFixture(Path(self.tmp.name))

    def test_generic_refusal_precedes_device_python_model_or_launch(self):
        f=self.fixture
        with patch.object(p.sdk,"run_bounded",return_value=NATIVE.replace(b"vitisai_available=true",b"vitisai_available=false")) as run, \
             patch.object(p.sdk,"device_snapshot") as device,patch.object(p.sdk,"python_result") as python, \
             patch.object(p.admission,"pinned_model") as model,patch.object(p,"_spawn_private") as spawn:
            with self.assertRaises(ValueError):
                p._launch_admission_only(f.path,Path("/nonexistent-pinned-model"),BDF,30)
            self.assertEqual(run.call_count,1)
            device.assert_not_called();python.assert_not_called();model.assert_not_called();spawn.assert_not_called()

    def test_exact_pins_target_and_native_before_python(self):
        f=self.fixture
        calls=[]
        def runner(argv,env,seconds):
            calls.append(argv[1]);return NATIVE if argv[1]=="--probe-trusted-library" else b"neutral-python"
        with patch.object(p.sdk,"run_bounded",side_effect=runner), \
             patch.object(p.sdk,"device_snapshot",side_effect=lambda _:calls.append("device") or f.target), \
             patch.object(p.sdk,"python_result") as py:
            got=p._prepare(f.path,BDF,deadline())
            self.assertEqual(got.digest(),f.snapshot.digest())
            self.assertEqual(calls,["--probe-trusted-library","device","-I","device"])
            py.assert_called_once()
            # Same artifact name, changed content cannot reuse snapshot.
            f.files["native_stream"].write_bytes(b"changed")
            with self.assertRaises(ValueError):p._revalidate(f.path,BDF,got,deadline())
        # Exact caller BDF is required before any native probe.
        with patch.object(p.sdk,"run_bounded") as run:
            with self.assertRaises(ValueError):p._prepare(f.path,"0000:01:00.2",deadline())
            run.assert_not_called()

    def test_no_device_or_bad_pin_stops_before_model_and_launch(self):
        f=self.fixture
        with patch.object(p.sdk,"run_bounded",return_value=NATIVE) as run, \
             patch.object(p.sdk,"device_snapshot",side_effect=FileNotFoundError("no target")), \
             patch.object(p.sdk,"python_result") as python,patch.object(p.admission,"pinned_model") as model, \
             patch.object(p,"_spawn_private") as spawn:
            with self.assertRaises(FileNotFoundError):
                p._launch_admission_only(f.path,Path("/nonexistent-model"),BDF,30)
            self.assertEqual(run.call_count,1);python.assert_not_called();model.assert_not_called();spawn.assert_not_called()
        f.files["ort_library"].write_bytes(b"bad pin")
        with patch.object(p.sdk,"run_bounded") as run,patch.object(p.sdk,"device_snapshot") as device, \
             patch.object(p.admission,"pinned_model") as model,patch.object(p,"_spawn_private") as spawn:
            with self.assertRaises(ValueError):
                p._launch_admission_only(f.path,Path("/nonexistent-model"),BDF,30)
            run.assert_not_called();device.assert_not_called();model.assert_not_called();spawn.assert_not_called()

    def test_device_change_after_probe_refuses(self):
        f=self.fixture
        with patch.object(p.sdk,"run_bounded",side_effect=[NATIVE,b"neutral"]), \
             patch.object(p.sdk,"device_snapshot",side_effect=[f.target,(*f.target[:-1],99)]), \
             patch.object(p.sdk,"python_result"):
            with self.assertRaisesRegex(ValueError,"changed"):p._prepare(f.path,BDF,deadline())

    def test_actual_generic_local_probe_refusal(self):
        # Optional actual trusted generic probe supplied by test operator.
        # No model or vendor execution, no real device access.
        probe=os.environ.get("ALLY_TEST_GENERIC_PROBE")
        runtime=os.environ.get("ALLY_TEST_GENERIC_ORT")
        if not probe or not runtime:self.skipTest("explicit local generic ORT fixture not provided")
        f=self.fixture
        shutil.copyfile(probe,f.files["native_probe"]);f.files["native_probe"].chmod(0o700)
        shutil.copyfile(runtime,f.files["ort_library"])
        f.cfg["ort_version"]=os.environ.get("ALLY_TEST_GENERIC_VERSION","1.32.0")
        f.save()
        with patch.object(p.sdk,"device_snapshot") as dev,patch.object(p.sdk,"python_result") as py, \
             patch.object(p.admission,"pinned_model") as model,patch.object(p,"_spawn_private") as launch:
            with self.assertRaises(ValueError):
                p._launch_admission_only(f.path,Path("/nonexistent-model-never-read"),BDF,30)
            dev.assert_not_called();py.assert_not_called();model.assert_not_called();launch.assert_not_called()

    def test_endpoint_generic_ready_refusal_no_model_read(self):
        f=self.fixture
        # Direct endpoint validation with real control pipe identities;
        # mock only local snapshot/import gates, simulate missing READY.
        native_r,native_w=os.pipe();response_r,response_w=os.pipe();status_r,status_w=os.pipe()
        os.close(response_w)
        try:
            with patch.object(p,"_revalidate_digest",return_value=f.snapshot), \
                 patch.object(p,"_verify_current_python"),patch.object(p,"_revalidate"), \
                 patch.dict(os.environ,f.snapshot.env(),clear=True), \
                 patch.object(p.sys,"flags",type("Flags",(),{"isolated":1})()), \
                 patch.object(p.sys,"version_info",(3,12)), \
                 patch.object(p.admission,"pinned_model") as model:
                with self.assertRaises(ValueError):
                    p._endpoint(f.path,Path("/nonexistent-model"),f.root,BDF,f.snapshot.digest(),30,deadline(),native_w,response_r,status_w)
                model.assert_not_called()
            self.assertEqual(os.read(native_r,1),b"")
            self.assertEqual(os.read(status_r,1),b"")
        finally:os.close(native_r);os.close(status_r)

    def test_actual_endpoint_refuses_non_vendor_python_before_model(self):
        # The neutral child substitutes SDK metadata only. The actual
        # endpoint still requires isolated CPython 3.12, even with an
        # otherwise valid snapshot and native READY.
        from types import SimpleNamespace
        f=self.fixture
        native_r,native_w=os.pipe();response_r,response_w=os.pipe();status_r,status_w=os.pipe()
        os.write(response_w,b"READY\n");os.close(response_w)
        try:
            wrong=SimpleNamespace(flags=SimpleNamespace(isolated=1),version_info=(3,14))
            with patch.object(p,"sys",wrong),patch.object(p,"_revalidate_digest",return_value=f.snapshot), \
                 patch.object(p,"_verify_current_python") as python, \
                 patch.dict(os.environ,f.snapshot.env(),clear=True),patch.object(p.admission,"pinned_model") as model:
                with self.assertRaisesRegex(ValueError,"Pinned isolated CPython 3.12"):
                    p._endpoint(f.path,Path("/nonexistent-model"),f.root,BDF,f.snapshot.digest(),30,deadline(),native_w,response_r,status_w)
                model.assert_not_called();python.assert_not_called()
            self.assertEqual(os.read(native_r,1),b"")
            self.assertEqual(os.read(status_r,1),b"")
        finally:os.close(native_r);os.close(status_r)

    def test_private_status_alias_refusal(self):
        native_r,native_w=os.pipe();response_r,response_w=os.pipe()
        try:
            before=os.get_inheritable(native_w)
            duplicate=os.dup(native_w)
            try:
                with self.assertRaises(ValueError):p._private_fds((native_w,response_r,duplicate))
                self.assertEqual(os.get_inheritable(native_w),before)
            finally:os.close(duplicate)
        finally:
            for fd in (native_r,native_w,response_r,response_w):os.close(fd)


    def _neutral_owner(self,native_mode="normal",supervisor_mode="normal"):
        f=self.fixture
        owner=p._Owner()
        self.addCleanup(self._cleanup_owner,owner)
        fixture=str(Path(__file__).resolve().with_name("private_admission_neutral_fixture.py"))
        until=deadline(5)
        native=[sys.executable,"-I","-B",fixture,"native",str(owner.cache),native_mode]
        supervisor=[sys.executable,"-I","-B",fixture,"supervisor",str(owner.cache),supervisor_mode,
                    f.snapshot.digest(),BDF,str(until),os.environ.get("PYTHONPATH","")]
        p._spawn_private(owner,native,supervisor,f.snapshot.env())
        return owner,until

    def _cleanup_owner(self,owner):
        owner.close_status()
        owner.retire(3)
        owner.remove_cache()

    def test_real_two_group_neutral_admission_and_final_report(self):
        owner,until=self._neutral_owner()
        with patch.object(p,"_revalidate"):
            result=p._complete_owner(owner,self.fixture.snapshot,self.fixture.path,BDF,until)
        self.assertEqual(result["compiler"]["counts"],{"all":1,"NPU":1})
        for key in ("model_inference_run","per_run_profiles_verified","hardware_verified",
                    "streaming_qualified","live_pipeline_verified","provider_device_selection_verified"):
            self.assertIs(result[key],False)
        self.assertEqual(owner.statuses,{"native":0,"supervisor":0})
        self.assertIsNone(owner.cache)

    def test_real_mixed_changed_report_or_nonzero_leader_refuses(self):
        for native_mode,supervisor_mode in (("mixed","normal"),("changed","normal"),
                                            ("native_fail","normal"),("normal","supervisor_fail"),
                                            ("normal","status_mismatch")):
            with self.subTest(native=native_mode,supervisor=supervisor_mode):
                owner,until=self._neutral_owner(native_mode,supervisor_mode)
                with patch.object(p,"_revalidate"):
                    with self.assertRaises((ValueError,RuntimeError,TimeoutError)):
                        p._complete_owner(owner,self.fixture.snapshot,self.fixture.path,BDF,until)
                self._cleanup_owner(owner)
                self.assertEqual(set(owner.statuses),{"native","supervisor"})
                self.assertIsNone(owner.cache)

    def test_supervisor_crash_retires_independent_native_group_after_leader_exit(self):
        owner,until=self._neutral_owner("descendant","crash")
        with self.assertRaises(ValueError):p._read_status(owner.status_fd,until)
        pid=int((owner.cache/"neutral-armed").read_text())
        self.assertNotEqual(pid,owner.children["native"].pid)
        self.assertEqual(os.getpgid(pid),owner.children["native"].pid)
        fd=os.pidfd_open(pid)
        try:
            self.assertFalse(select.select([fd],[],[],0)[0])
            self._cleanup_owner(owner)
            self.assertTrue(select.select([fd],[],[],2)[0])
            self.assertEqual(owner.statuses,{"native":0,"supervisor":17})
        finally:os.close(fd)

    def test_partial_second_spawn_failure_cleanup(self):
        owner=p._Owner()
        self.addCleanup(self._cleanup_owner,owner)
        fixture=str(Path(__file__).resolve().with_name("private_admission_neutral_fixture.py"))
        native=[sys.executable,"-I","-B",fixture,"native",str(owner.cache),"normal"]
        with self.assertRaises(ValueError):
            p._spawn_private(owner,native,[sys.executable,"bad\0arg"],self.fixture.snapshot.env())
        self._cleanup_owner(owner)
        self.assertEqual(set(owner.statuses),{"native"})


    def test_exact_cache_descriptor_refuses_path_replacement(self):
        owner=p._Owner()
        original=owner.cache
        held=original.with_name(original.name+"-held")
        self.assertFalse(held.exists())
        original.rename(held)
        original.mkdir(mode=0o700)
        sentinel=original/"sentinel"
        sentinel.write_text("unrelated replacement")
        try:
            with self.assertRaises(RuntimeError):owner.remove_cache()
            self.assertEqual(sentinel.read_text(),"unrelated replacement")
        finally:
            sentinel.unlink();original.rmdir();held.rename(original)
            owner.remove_cache()

    def test_cache_leaf_symlink_does_not_follow_target(self):
        owner=p._Owner()
        self.addCleanup(self._cleanup_owner,owner)
        outside=self.fixture.root/"outside"
        outside.write_text("preserve")
        (owner.cache/"link").symlink_to(outside)
        owner.remove_cache()
        self.assertEqual(outside.read_text(),"preserve")

    def test_ready_but_snapshot_changed_before_model_still_refuses(self):
        f=self.fixture
        native_r,native_w=os.pipe();response_r,response_w=os.pipe();status_r,status_w=os.pipe()
        os.write(response_w,b"READY\n");os.close(response_w)
        try:
            with patch.object(p,"_revalidate_digest",return_value=f.snapshot), \
                 patch.object(p,"_verify_current_python"),patch.object(p,"_revalidate",side_effect=ValueError("changed")), \
                 patch.dict(os.environ,f.snapshot.env(),clear=True), \
                 patch.object(p.sys,"flags",type("Flags",(),{"isolated":1})()), \
                 patch.object(p.sys,"version_info",(3,12)), \
                 patch.object(p.admission,"pinned_model") as model:
                with self.assertRaises(ValueError):
                    p._endpoint(f.path,Path("/nonexistent-model"),f.root,BDF,f.snapshot.digest(),30,deadline(),native_w,response_r,status_w)
                model.assert_not_called()
            self.assertEqual(os.read(native_r,1),b"")
            self.assertEqual(os.read(status_r,1),b"")
        finally:os.close(native_r);os.close(status_r)


if __name__=="__main__":unittest.main()
