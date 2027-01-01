"""Neutral admission supervisor tests; no native vendor execution or model."""
import ctypes
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import time
import unittest
from unittest.mock import Mock, patch, call

import native_rife_admit as n


class TestNativeRifeAdmission(unittest.TestCase):
    def child(self):
        child=Mock()
        child.wait.return_value=0
        child.stdout.fileno.return_value=7
        return child

    def test_refusal_precedes_model_read(self):
        child=self.child()
        with patch.object(n,"marker",side_effect=ValueError("provider absent")), \
             patch.object(n,"pinned_model") as model, patch.object(n,"write_all") as write:
            with self.assertRaises(ValueError):
                n.supervise(child,Path("/neutral/cache"),Path("/do-not-read"),30)
            model.assert_not_called()
            write.assert_not_called()

    def test_report_required_before_stop(self):
        child=self.child()
        with patch.object(n,"marker"), patch.object(n,"pinned_model",return_value=b"synthetic"), \
             patch.object(n,"write_all") as write, patch.object(n,"report_summary",side_effect=ValueError("mixed")):
            with self.assertRaises(ValueError):
                n.supervise(child,Path("/neutral/cache"),Path("mock"),30)
            self.assertEqual(len(write.call_args_list),2)
            child.stdin.close.assert_not_called()

    def test_success_protocol_before_cleanup(self):
        child=self.child()
        root=Path("/neutral/cache")
        report=dict(report_sha256="0"*64,counts={"all":1,"NPU":1})
        with patch.object(n,"marker") as marker, patch.object(n,"pinned_model",return_value=b"synthetic"), \
             patch.object(n,"write_all") as write, patch.object(n,"report_summary",return_value=report) as evidence, \
             patch.object(n,"expect_eof") as eof, patch.object(n,"wait_leader_unreaped") as wait:
            result=n.supervise(child,root,Path("mock"),42)
        self.assertEqual(result,report)
        self.assertEqual(marker.call_args_list,[call(child.stdout,b"READY\n",30),
                         call(child.stdout,b"ADMITTED\n",42),call(child.stdout,b"DONE\n",30)])
        self.assertEqual(write.call_args_list[-1],call(child.stdin,b"stop\n",15))
        evidence.assert_called_once_with(root)
        eof.assert_called_once_with(child.stdout,5)
        wait.assert_called_once_with(child,30)
        child.poll.assert_not_called()
        child.wait.assert_not_called()

    def test_run_success_and_changed_report_rejected(self):
        valid={"report_sha256":"0"*64,"counts":{"all":1,"NPU":1}}
        for after in (valid,{"report_sha256":"1"*64,"counts":{"all":1,"NPU":1}}):
            child=self.child()
            tmp=Mock()
            tmp.__enter__=Mock(return_value="/neutral/cache")
            tmp.__exit__=Mock(return_value=False)
            with self.subTest(after=after),patch.object(n.tempfile,"TemporaryDirectory",return_value=tmp), \
                 patch.object(n.subprocess,"Popen",return_value=child), \
                 patch.object(n,"supervise",return_value=valid), \
                 patch.object(n,"terminate_owned_group",return_value=0) as terminate, \
                 patch.object(n,"report_summary",return_value=after):
                if after==valid:
                    result=n.run(Path("/trusted/native"),Path("/trusted/runtime"),Path("mock"),10)
                    self.assertFalse(result["hardware_verified"])
                    self.assertFalse(result["model_inference_run"])
                    self.assertFalse(result["streaming_qualified"])
                    self.assertFalse(result["live_pipeline_verified"])
                else:
                    with self.assertRaises(ValueError):
                        n.run(Path("/trusted/native"),Path("/trusted/runtime"),Path("mock"),10)
                terminate.assert_called_once_with(child)
                child.poll.assert_not_called()

    def test_unreaped_ownership_required_before_signal(self):
        child=self.child()
        order=[]
        with patch.object(n.os,"waitid",side_effect=lambda *a: order.append("observe")), \
             patch.object(n.os,"killpg",side_effect=lambda pid,sig: order.append(sig)), \
             patch.object(child,"wait",side_effect=lambda **k: order.append("reap") or 0):
            self.assertEqual(n.terminate_owned_group(child),0)
        self.assertEqual(order,["observe",signal.SIGTERM,signal.SIGKILL,"reap"])
        with patch.object(n.os,"waitid",side_effect=ChildProcessError),patch.object(n.os,"killpg") as kill:
            with self.assertRaises(RuntimeError):
                n.terminate_owned_group(child)
            kill.assert_not_called()

    def test_report_gate_neutral(self):
        root=Path("/neutral/cache")
        cases=[
            ([("all",1),("NPU",1)],True),
            ([("all",1),("CPU",1),("NPU",0)],False),
            ([("all",1),("NPU",1),("VITIS_EP_CPU",1)],False),
            ([("all",0),("NPU",0)],False),
            ([("all",1),("all",1),("NPU",1)],False),
        ]
        for pairs,success in cases:
            public=json.dumps({"deviceStat":[{"name":k,"nodeNum":v} for k,v in pairs]}).encode()
            with self.subTest(pairs=pairs),patch.object(n,"read_cache_report",return_value=public):
                if success:
                    self.assertEqual(n.report_summary(root)["counts"],{"all":1,"NPU":1})
                else:
                    with self.assertRaises(RuntimeError):
                        n.report_summary(root)

    def test_model_wrong_digest(self):
        with patch.object(n,"bounded_read",return_value=b"not the pinned graph"):
            with self.assertRaises(ValueError):
                n.pinned_model(Path("mock"))

    def test_incremental_cache_entry_bound(self):
        yielded=[]
        def endless():
            for i in range(100):
                yielded.append(i)
                entry=Mock()
                entry.name=f"f{i}"
                entry.stat.return_value=Mock(st_mode=stat.S_IFREG)
                yield entry
        scanner=Mock()
        scanner.__enter__=Mock(return_value=endless())
        scanner.__exit__=Mock(return_value=False)
        with patch.object(n.os,"open",return_value=123),patch.object(n.os,"close"), \
             patch.object(n.os,"scandir",return_value=scanner),patch.object(n,"MAX_CACHE_ENTRIES",2):
            with self.assertRaises(ValueError):
                n.read_cache_report(Path("/neutral/cache"))
        self.assertEqual(yielded,[0,1,2])

    def test_regular_report_open_via_directory_fd_and_reject_special(self):
        for mode,success in [(stat.S_IFREG,True),(stat.S_IFLNK,False),(stat.S_IFIFO,False),(stat.S_IFSOCK,False)]:
            entry=Mock()
            entry.name=n.REPORT
            entry.stat.return_value=Mock(st_mode=mode)
            scanner=Mock()
            scanner.__enter__=Mock(return_value=iter([entry]))
            scanner.__exit__=Mock(return_value=False)
            with self.subTest(mode=mode),patch.object(n.os,"open",return_value=123),patch.object(n.os,"close"), \
                 patch.object(n.os,"scandir",return_value=scanner),patch.object(n,"bounded_read",return_value=b"neutral") as read:
                if success:
                    self.assertEqual(n.read_cache_report(Path("/neutral/cache")),b"neutral")
                    read.assert_called_once_with(n.REPORT,16 << 20,dir_fd=123)
                else:
                    with self.assertRaises(ValueError):
                        n.read_cache_report(Path("/neutral/cache"))
                    read.assert_not_called()


class TestOwnedProcessGroup(unittest.TestCase):
    @unittest.skipUnless(sys.platform=="linux" and hasattr(os,"waitid"),"Linux ownership test")
    def test_exited_leader_descendant_holding_stdout_is_killed(self):
        # Make this disposable test parent a subreaper solely so we can
        # waitpid the orphan's exact PID and prove SIGKILL/reaping, rather
        # than relying on the container PID1's zombie cleanup timing.
        libc=ctypes.CDLL(None,use_errno=True)
        old=ctypes.c_int()
        PR_GET_CHILD_SUBREAPER=37
        PR_SET_CHILD_SUBREAPER=36
        if libc.prctl(PR_GET_CHILD_SUBREAPER,ctypes.byref(old),0,0,0)!=0:
            self.skipTest("subreaper query unavailable")
        if libc.prctl(PR_SET_CHILD_SUBREAPER,1,0,0,0)!=0:
            self.skipTest("subreaper setup unavailable")
        child=None
        descendant=None
        cleaned=False
        try:
            # Descendant inherits stdout, sleeps only (no external effects).
            # Leader prints exact owned child PID then exits immediately.
            code="import os,time,signal; signal.signal(signal.SIGTERM,signal.SIG_IGN); p=os.fork(); (time.sleep(30),os._exit(0)) if p==0 else (print(p,flush=True),os._exit(0))"
            child=subprocess.Popen([sys.executable,"-B","-c",code],stdout=subprocess.PIPE,
                                   start_new_session=True,bufsize=0)
            if not n.select.select([child.stdout],[],[],3)[0]:
                self.fail("mock leader did not report descendant")
            descendant=int(child.stdout.readline(32).strip())
            n.wait_leader_unreaped(child,3)
            # Original failure: poll() would reap leader here and skip
            # killpg, while its descendant still owns this output pipe.
            with self.assertRaises(TimeoutError):
                n.expect_eof(child.stdout,0.1)
            self.assertEqual(n.terminate_owned_group(child),0)
            cleaned=True
            deadline=time.monotonic()+3
            while True:
                pid,status=os.waitpid(descendant,os.WNOHANG)
                if pid:
                    self.assertEqual(pid,descendant)
                    self.assertTrue(os.WIFSIGNALED(status))
                    self.assertEqual(os.WTERMSIG(status),signal.SIGKILL)
                    break
                if time.monotonic()>=deadline:
                    self.fail("owned descendant did not terminate")
                time.sleep(0.01)
            with self.assertRaises(ProcessLookupError):
                os.kill(descendant,0)
            descendant=None
        finally:
            if child is not None:
                if not cleaned:
                    # Only this exact unreaped leader's own group.
                    n.terminate_owned_group(child)
                child.stdout.close()
            if descendant is not None:
                try:
                    os.waitpid(descendant,os.WNOHANG)
                except ChildProcessError:
                    pass
            libc.prctl(PR_SET_CHILD_SUBREAPER,old.value,0,0,0)


if __name__=="__main__":
    unittest.main()
