"""Neutral fixtures. Mocked provider/device results are not hardware evidence."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import native_env as gate

VERSION="1.25.0-test"
native=("ort_version="+VERSION+"\nort_c_api_25_available=true\n"
        "run_options_profiling_api_callable=true\nregistered_provider_count=2\n"
        "vitisai_available=true\nstatus=api_surface_only\n"
        "session_created=false\nmodel_inference_run=false\nhardware_verified=false\n"
        "streaming_qualified=false\n").encode()


class Pure(unittest.TestCase):
    def test_strict_native_provider_and_version(self):
        gate.native_result(native,VERSION)
        for out in (native.replace(b"vitisai_available=true",b"vitisai_available=false"),
                    native+b"vitisai_available=true\n",native.replace(b"count=2",b"count=999"),
                    native.replace(b"api_surface_only",b"streaming_qualified"),native+b"arbitrary=value\n"):
            with self.assertRaises(ValueError):gate.native_result(out,VERSION)
        with self.assertRaises(ValueError):gate.native_result(native,"1.32.0")

    def test_environment_is_allowlist_not_ambient(self):
        roots={"sdk_root":Path("/sdk"),"xrt_root":Path("/xrt"),"venv_root":Path("/venv")}
        dirs={"lib_dirs":[Path("/a"),Path("/b")],"path_dirs":[Path("/trusted/bin")]}
        with patch.dict(os.environ,{"LD_PRELOAD":"untrusted","LD_AUDIT":"untrusted",
                                   "PYTHONPATH":"untrusted","VITISAI_DEVICE":"untrusted",
                                   "PATH":"untrusted","LD_LIBRARY_PATH":"untrusted"}):
            result=gate.environment(roots,dirs)
        self.assertEqual(result["LD_LIBRARY_PATH"],"/a:/b")
        self.assertEqual(result["PATH"],"/trusted/bin")
        self.assertEqual(result["RYZEN_AI_INSTALLATION_PATH"],"/sdk")
        self.assertEqual(result["XILINX_XRT"],"/xrt")
        self.assertEqual(result["ORT_LOAD_CONFIG_FROM_MODEL"],"0")
        for key in ("LD_PRELOAD","LD_AUDIT","PYTHONPATH","VITISAI_DEVICE"):
            self.assertNotIn(key,result)
        for path in ("relative","/a:/b","/a;/b","/x/../y","/$ORIGIN","/a\nb"):
            with self.assertRaises(ValueError):gate.absolute(path)

    def test_subprocess_bounded_stdout_stderr_deadline(self):
        env={"PATH":"/usr/bin","LANG":"C"}
        def run(code,seconds=3):
            return gate.run_bounded([sys.executable,"-I","-B","-c",code],env,seconds)
        self.assertEqual(run('print("synthetic")'),b"synthetic\n")
        for code in ('print("x"*70000)','import sys;print("x"*70000,file=sys.stderr)','raise SystemExit(1)'):
            with self.assertRaises(ValueError):run(code)
        with self.assertRaises(TimeoutError):run("import time;time.sleep(3)",.1)
        with self.assertRaises(TimeoutError):
            run("import os,time; pid=os.fork(); (time.sleep(3) if pid==0 else None)",.1)

    def test_duplicate_keys_rejected(self):
        with self.assertRaisesRegex(ValueError,"duplicate JSON key"):
            json.loads('{"private": 1, "private": 2}',object_pairs_hook=gate.unique)

    def test_actual_cloud_missing_target_refuses(self):
        # A wholly synthetic impossible BDF; no desktop or accelerator open.
        with self.assertRaises((ValueError,OSError)):
            gate.device_snapshot({"device_bdf":"ffff:ff:ff.7","device_node":"accel999"})


class Manifest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.sdk=self.root/"sdk";self.xrt=self.root/"xrt";self.venv=self.root/"venv"
        self.lib=self.sdk/"onnxruntime/lib";self.xlib=self.xrt/"lib"
        for p in (self.lib,self.xlib,self.xrt/"bin",self.venv/"bin",self.venv/"lib"):
            p.mkdir(parents=True)
        self.files={"native_probe":self.root/"api-probe","native_stream":self.root/"native-stream",
            "ort_library":self.lib/"libonnxruntime.so","python":self.venv/"bin/python",
            "python_ort_extension":self.venv/"lib/onnxruntime_pybind11_state.so",
            "xrt_version_json":self.xrt/"version.json","xrt_core":self.xlib/"xrt-core.so",
            "xdna_shim":self.xlib/"xdna-shim.so"}
        for role,p in self.files.items():
            p.write_bytes(role.encode() if role!="xrt_version_json" else b'{"BUILD_VERSION":"2.26.89"}')
            p.chmod(0o700)
        self.ort_file=self.venv/"lib/ort.py";self.numpy_file=self.venv/"lib/numpy.py"
        self.ort_file.touch();self.numpy_file.touch()
        self.cfg={"release":gate.RELEASE,"ort_version":VERSION,"xrt_version":"2.26.89",
                  "sdk_root":str(self.sdk),"xrt_root":str(self.xrt),"venv_root":str(self.venv),
                  "lib_dirs":[str(self.lib),str(self.xlib)],"path_dirs":[str(self.xrt/"bin"),"/usr/bin"],
                  "device_bdf":"0000:01:00.1","device_node":"accel0",
                  "artifacts":{role:{"path":str(p),"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
                               for role,p in self.files.items()}}
        self.manifest=self.root/"manifest.json"
        self.save()
        self.py={"implementation":"CPython","python":[3,12],"isolated":True,"prefix":str(self.venv),
                 "base_prefix":str(self.root),"ort":VERSION,"providers":[gate.EP,"CPUExecutionProvider"],
                 "ort_file":str(self.ort_file),"extension":str(self.files["python_ort_extension"]),
                 "numpy_file":str(self.numpy_file)}
        self.device=("0000:01:00.1","accel0","261:0",1,2,3,4)
        self.calls=[]
    def save(self):self.manifest.write_text(json.dumps(self.cfg))
    def runner(self,args,env):
        self.calls.append(args)
        return native if args[1]=="--probe-trusted-library" else json.dumps(self.py).encode()
    def check(self,runner=None,device=None):
        with patch.object(gate.os,"getuid",return_value=1000),patch.object(gate.os,"geteuid",return_value=1000),patch.object(gate.pwd,"getpwuid",return_value=type("Entry",(),{"pw_dir":"/home/fixture"})()):
            return gate.check(self.manifest,runner or self.runner,device or (lambda data:self.device))
    def test_snapshot_never_claims_model_or_hardware(self):
        report=self.check()
        self.assertEqual(report["status"],"local_sdk_environment_snapshot_only")
        self.assertEqual(report["device_bdf"],"0000:01:00.1")
        self.assertEqual(report["ort_version"],VERSION)
        self.assertEqual(report["xrt_metadata_version"],"2.26.89")
        self.assertTrue(report["native_api25"])
        for key in ("native_python_build_equivalence_verified","transitive_loader_dependencies_verified",
                    "xrt_actual_loaded_version_verified","provider_device_selection_verified",
                    "session_created","model_read","model_inference_run","hardware_verified","streaming_qualified"):
            self.assertIs(report[key],False)
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.calls[0],[str(self.files["native_probe"]),"--probe-trusted-library",
                                        str(self.files["ort_library"])])
        self.assertEqual(self.calls[1][:4],[str(self.files["python"]),"-I","-B","-c"])
        self.assertNotIn("InferenceSession",self.calls[1][4])
    def test_native_generic_refusal_precedes_python_and_device(self):
        def refused(args,env):
            self.calls.append(args)
            return native.replace(b"vitisai_available=true",b"vitisai_available=false")
        def never(data):self.fail("device must not be checked on generic provider failure")
        with self.assertRaises(ValueError):self.check(refused,never)
        self.assertEqual(len(self.calls),1)
    def test_wrong_python_build_version_and_extension(self):
        for key,value in (("ort","1.32.0"),("python",[3,13]),("providers",["CPUExecutionProvider"]),
                          ("providers",[gate.EP,gate.EP]),("extension",str(self.ort_file)),
                          ("numpy_file",str(self.files["native_probe"]))):
            old=self.py[key];self.py[key]=value
            with self.assertRaises(ValueError):self.check()
            self.py[key]=old
    def test_pin_change_and_wrong_xrt_version_before_probes(self):
        self.files["native_stream"].write_bytes(b"changed")
        with self.assertRaises(ValueError):self.check()
        self.assertEqual(self.calls,[])
        self.files["native_stream"].write_bytes(b"native_stream")
        self.cfg["xrt_version"]="2.25.0";self.save()
        with self.assertRaises(ValueError):self.check()
        self.assertEqual(self.calls,[])
    def test_changed_artifact_after_native_probe(self):
        def changed(args,env):
            out=self.runner(args,env)
            if args[1]=="-I":self.files["xrt_core"].write_bytes(b"changed")
            return out
        with self.assertRaises(ValueError):self.check(changed)
    def test_changed_device_identity(self):
        values=iter([self.device,(*self.device[:-1],99)])
        with self.assertRaises(ValueError):self.check(device=lambda data:next(values))
    def test_synthetic_device_identity_and_mismatch(self):
        # /dev/null is only a harmless character-node identity fixture,
        # not opened, passed to vendor code, or represented as a real NPU.
        root=self.root/"fake-host"
        actual=root/"sys/devices/pci0000:01"/"0000:01:00.1"
        pci=root/"sys/bus/pci/devices";driver=root/"sys/bus/pci/drivers/amdxdna"
        accel=root/"sys/class/accel/accel0";dev=root/"dev/accel"
        for d in (actual,pci,driver,accel,dev):d.mkdir(parents=True)
        (pci/"0000:01:00.1").symlink_to(actual,target_is_directory=True)
        (actual/"driver").symlink_to(driver,target_is_directory=True)
        (actual/"vendor").write_text("0x1022\n");(actual/"device").write_text("0x17f0\n")
        (accel/"device").symlink_to(actual,target_is_directory=True)
        info=Path("/dev/null").stat()
        (accel/"dev").write_text(f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}\n")
        (dev/"accel0").symlink_to("/dev/null")
        snap=gate.device_snapshot(self.cfg,root,access=lambda *args:True)
        self.assertEqual(snap[:2],("0000:01:00.1","accel0"))
        (accel/"dev").write_text("0:0\n")
        with self.assertRaises(ValueError):gate.device_snapshot(self.cfg,root,access=lambda *args:True)
        (accel/"dev").write_text(f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}\n")
        (accel.parent/"accel1").mkdir()
        with self.assertRaises(ValueError):gate.device_snapshot(self.cfg,root,access=lambda *args:True)
    def test_unexpected_manifest_keys_and_fifo_hold(self):
        self.cfg["model"]="/not/read.onnx";self.save()
        with self.assertRaises(ValueError):self.check()
        self.assertEqual(self.calls,[])
        del self.cfg["model"];self.save()
        self.manifest.unlink();os.mkfifo(self.manifest)
        with self.assertRaises(ValueError):self.check()
        self.assertEqual(self.calls,[])


if __name__=="__main__":unittest.main()
