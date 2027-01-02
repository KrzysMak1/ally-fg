"""Neutral actual local cache/direct-child ownership; no model or hardware."""
import hashlib,json,os,subprocess,sys,tempfile,unittest,threading
from pathlib import Path
from unittest.mock import patch
import fresh_native_report as f
import midpoint
from test_private_native_admission import ManifestFixture,BDF,deadline


class ReportTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.fixture=ManifestFixture(Path(temp.name));self.owner=f.launch._Owner()
        self.addCleanup(self.cleanup)
        self.model=Path(temp.name)/"model.onnx";self.model.write_bytes(b"neutral fixture model bytes")
        pinned=hashlib.sha256(self.model.read_bytes()).hexdigest()
        self.enterContext(patch.object(f.admission,"PINNED",pinned));self.enterContext(patch.object(midpoint,"MODEL",pinned))
        self.enterContext(patch.object(f.sdk,"device_snapshot",return_value=self.fixture.target))
        self.enterContext(patch.object(f.xdna,"device_identity",return_value=dict(bdf=BDF,vendor="0x1022",device="0x17f0",driver="amdxdna")))
        tool=Path(self.fixture.cfg["xrt_root"])/"bin/xrt-smi";tool.write_bytes(b"neutral counter");tool.chmod(0o700)
        self.tool=f.stream._tool(tool,hashlib.sha256(tool.read_bytes()).hexdigest(),"format",self.fixture.snapshot)
        self.raw=b'{"deviceStat":[{"name":"all","nodeNum":1},{"name":"NPU","nodeNum":1}]}'

    def cleanup(self):
        self.owner.retire();self.owner.remove_cache()

    def prepare(self):
        return f._FreshReportVerifier(self.owner,self.fixture.path,self.model,BDF,self.fixture.snapshot,self.tool,deadline(),2)

    def spawn(self,verify):
        for name in ("native","supervisor"):
            self.owner.children[name]=subprocess.Popen([sys.executable,"-c","import time;time.sleep(20)"],start_new_session=True)
        verify.arm()

    def report(self,raw=None):
        (self.owner.cache/"rife_vaiml.json").write_bytes(f.admission.vaiml_bytes(2))
        (self.owner.cache/f.admission.REPORT).write_bytes(self.raw if raw is None else raw)

    def test_fresh_owned_report_exact_digest_once(self):
        verify=self.prepare();self.spawn(verify);self.report()
        self.assertEqual(verify(),hashlib.sha256(self.raw).digest())
        with self.assertRaises(ValueError):verify()
        with self.assertRaises(ValueError):verify.arm()

    def test_cache_nonempty_precedes_arm(self):
        self.report()
        with self.assertRaises(ValueError):self.prepare()

    def test_model_substitution_refused(self):
        verify=self.prepare();self.spawn(verify);self.report();self.model.write_bytes(b"changed")
        with self.assertRaises(ValueError):verify()
        with self.assertRaises(ValueError):verify()

    def test_same_bytes_model_replacement_refused(self):
        verify=self.prepare();self.spawn(verify);self.report()
        data=self.model.read_bytes();old=self.model.with_suffix(".old");self.model.rename(old);self.model.write_bytes(data);old.unlink()
        with self.assertRaises(ValueError):verify()

    def test_actual_one_child_alias_refused_and_arm_consumed(self):
        verify=self.prepare()
        child=subprocess.Popen([sys.executable,"-c","import time;time.sleep(20)"],start_new_session=True)
        self.owner.children["native"]=child
        self.owner.children["supervisor"]=child
        try:
            with self.assertRaisesRegex(ValueError,"Distinct owned groups required"):verify.arm()
        finally:
            self.owner.children.pop("supervisor")
        self.owner.children["supervisor"]=subprocess.Popen([sys.executable,"-c","import time;time.sleep(20)"],start_new_session=True)
        with self.assertRaisesRegex(ValueError,"arm consumed"):verify.arm()
        with self.assertRaisesRegex(ValueError,"not armed"):verify()

    def test_actual_owned_group_replacement_refused(self):
        verify=self.prepare();self.spawn(verify);self.report()
        original=self.owner.children["supervisor"]
        replacement=subprocess.Popen([sys.executable,"-c","import time;time.sleep(20)"],start_new_session=True)
        try:
            self.owner.children["supervisor"]=replacement
            with self.assertRaisesRegex(ValueError,"groups changed"):verify()
        finally:
            self.owner.children["supervisor"]=original;replacement.terminate();replacement.wait(timeout=2)

    def test_profile_substitution_refused(self):
        verify=self.prepare();self.spawn(verify);self.report()
        (self.owner.cache/"rife_vaiml.json").write_bytes(f.admission.vaiml_bytes(3))
        with self.assertRaises(ValueError):verify()

    def test_cpu_placement_report_refused(self):
        verify=self.prepare();self.spawn(verify);self.report(b'{"deviceStat":[{"name":"all","nodeNum":2},{"name":"NPU","nodeNum":1},{"name":"CPU","nodeNum":1}]}')
        with self.assertRaises(RuntimeError):verify()

    def test_hardlinked_report_refused(self):
        verify=self.prepare();self.spawn(verify)
        outside=self.fixture.root/"old.json";outside.write_bytes(self.raw)
        os.link(outside,self.owner.cache/f.admission.REPORT)
        (self.owner.cache/"rife_vaiml.json").write_bytes(f.admission.vaiml_bytes(2))
        with self.assertRaises(ValueError):verify()

    def test_same_bytes_replaced_report_identity_refused(self):
        verify=self.prepare();self.spawn(verify);self.report()
        original=f.admission.report_summary;calls=0
        def replace_after(*args,**kwargs):
            nonlocal calls
            report=original(*args,**kwargs);calls+=1
            if calls==1:
                path=self.owner.cache/f.admission.REPORT
                old=path.with_suffix(".old");path.rename(old);path.write_bytes(self.raw);old.unlink()
            return report
        with patch.object(f.admission,"report_summary",side_effect=replace_after):
            with self.assertRaisesRegex(ValueError,"evidence changed"):verify()

    def test_duplicate_report_refused(self):
        verify=self.prepare();self.spawn(verify);self.report()
        sub=self.owner.cache/"duplicate";sub.mkdir();(sub/f.admission.REPORT).write_bytes(self.raw)
        with self.assertRaises(ValueError):verify()

    def test_cache_path_replacement_refused(self):
        verify=self.prepare();self.spawn(verify);self.report()
        original=self.owner.cache;backup=original.with_name(original.name+"-old");original.rename(backup);original.mkdir(mode=0o700)
        try:
            with self.assertRaises(ValueError):verify()
        finally:original.rmdir();backup.rename(original)

    def test_expired_and_foreign_thread_refused(self):
        verify=self.prepare();self.spawn(verify);self.report();errors=[]
        def foreign():
            try:verify()
            except Exception as e:errors.append(type(e))
        thread=threading.Thread(target=foreign);thread.start();thread.join()
        self.assertEqual(errors,[ValueError])
        verify.deadline=1
        with self.assertRaises(TimeoutError):verify()
        with self.assertRaises(ValueError):verify()

if __name__=="__main__":unittest.main()
