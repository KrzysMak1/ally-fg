import array
import ctypes as C
import fcntl
from dataclasses import replace
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import threading
import launch_owner
import unittest
import json
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(TOOLS/'steam-decky-plugin'))
from main import SettingsStore, PRIVATE, LOCK, DIAGNOSTIC
from owner_preferences import OwnerPreferenceReader, CurrentLaunch
from launch_owner import LaunchOwner, encode_registration
from selection_boundary import SelectionBoundary, SourceStamp
from status_publisher import OwnerDiagnosticPublisher

# Neutral fixture only: exact actual C++ policy, synthetic selected window
# flags. This DSO is never built or linked by the production build.
CPP = r'''
#include "steam_game_selection.hpp"
using namespace allyfg::gamescope_integration;
struct Port { SteamGameCapturePolicy p; uint64_t event=0; SteamLaunch l{}; uint64_t revokes=0; };
extern "C" {
Port* n_new(){return new Port{};} void n_delete(Port* o){delete o;}
uint64_t n_revoke(Port* o){++o->revokes;return o->p.disable_master(++o->event)&&o->p.invalidate(++o->event);}
uint64_t n_count(Port* o){return o->revokes;}
uint64_t n_launch(Port* o,uint64_t session,uint64_t epoch,uint32_t app){o->l={session,epoch,app};return app?o->p.set_launch(++o->event,o->l):o->p.clear_launch(++o->event);}
uint64_t n_pref(Port* o,uint32_t app,uint32_t master,uint32_t enabled,uint32_t multiplier,uint32_t model){
    ++o->event;return o->p.set_preference(o->event,o->l,{app,master!=0,enabled!=0,multiplier,model?SteamFgModel::DualPyr:SteamFgModel::Rife})?o->event:0;
}
uint64_t n_observe(Port* o,uint32_t app,uint32_t flags,uint64_t surface){
    Domain d{app,10,surface,20,30,1280,720,true};
    SteamSelectedWindow w{o->l,d,app,app,77,true,true,true,true,true,true,(flags&1)!=0,false,(flags&2)!=0,false,false,false,false,false,false};
    return o->p.observe_window(++o->event,w);
}
uint64_t n_selection(Port* o,uint64_t* out){auto s=o->p.selection();if(!s)return 0;auto x=*s;
    uint64_t v[]={x.launch.steam_session,x.launch.launch_epoch,x.launch.app_id,x.preference_revision,x.revocation,x.source_lease,x.domain.app_id,x.domain.window_seq,x.domain.surface_epoch,x.domain.geometry_epoch,x.domain.display_epoch,x.domain.width,x.domain.height,x.domain.sdr_bgra8};
    for(unsigned i=0;i<14;++i){out[i]=v[i];}return 1;
}
}
'''
class Port:
    def __init__(self,lib): self.lib=lib; self.ptr=lib.n_new(); self.reasons=[]
    def close(self): self.lib.n_delete(self.ptr)
    def revoke(self, reason): self.reasons.append(reason); return bool(self.lib.n_revoke(self.ptr))
    def bind(self,l): return bool(self.lib.n_launch(self.ptr,l.steam_session,l.launch_epoch,l.appid) if l else self.lib.n_launch(self.ptr,0,0,0))
    def apply_preference(self,s): return self.lib.n_pref(self.ptr,s.launch.appid,s.master_enabled,s.app_enabled,s.multiplier,s.model=='dualpyr')
    def observe(self, app, flags=1, surface=11): return bool(self.lib.n_observe(self.ptr,app,flags,surface))
    def selection(self):
        a=(C.c_uint64*14)()
        if not self.lib.n_selection(self.ptr,a): return None
        return SourceStamp(CurrentLaunch(*a[:3]),*a[3:])

@unittest.skipIf(os.getuid()==0,'normal user required')
class BoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(); cls.addClassCleanup(cls.tmp.cleanup)
        src=Path(cls.tmp.name)/'fixture.cpp'; so=src.with_suffix('.so'); src.write_text(CPP)
        subprocess.run(['g++','-std=c++23','-Wall','-Wextra','-Werror','-pedantic','-fPIC','-shared','-I',str(TOOLS/'gamescope-integration'),str(src),'-o',str(so)],check=True)
        cls.lib=C.CDLL(str(so)); cls.lib.n_new.restype=C.c_void_p
        for name,types in [('n_delete',()),('n_revoke',()),('n_count',()),('n_launch',(C.c_uint64,C.c_uint64,C.c_uint32)),('n_pref',(C.c_uint32,)*5),('n_observe',(C.c_uint32,C.c_uint32,C.c_uint64)),('n_selection',(C.POINTER(C.c_uint64),))]:
            f=getattr(cls.lib,name); f.argtypes=(C.c_void_p,*types); f.restype=None if name=='n_delete' else C.c_uint64
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store=SettingsStore(self.temp.name); self.reader=OwnerPreferenceReader(self.temp.name)
        self.launch=LaunchOwner(None, session=17); self.addCleanup(self.launch.close)
        self.port=Port(self.lib); self.addCleanup(self.port.close)
        self.boundary=SelectionBoundary(self.launch,self.reader,self.port); self.addCleanup(self.boundary.close)
        self.calls=0
    def child(self,app):
        p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(5)'])
        def stop():
            if p.poll() is None: p.terminate()
            p.wait(timeout=2)
        self.addCleanup(stop)
        s,r=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET); self.addCleanup(s.close)
        fd=os.pidfd_open(p.pid)
        try:s.sendmsg([encode_registration(app,p.pid)],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[fd]))])
        finally:os.close(fd)
        self.assertIsNotNone(self.launch._accept_connected(r,time.monotonic()+1))
        return p,s
    def enabled(self,app=42):
        self.store.set_game(app,True); self.store.set_master(True,None); self.child(app)
        self.assertIsNone(self.boundary.snapshot()) # invalidate/bind/apply first
        self.assertTrue(self.port.observe(app)); stamp=self.boundary.snapshot(); self.assertIsNotNone(stamp);return stamp
    def use(self):self.calls+=1;return True
    def test_exact_locked_use_and_off_on_stale(self):
        stamp=self.enabled()
        def locked():
            with self.assertRaises(BlockingIOError):self.store.set_master(False,None)
            return self.use()
        self.assertTrue(self.boundary.use(stamp,locked)); self.assertEqual(self.calls,1)
        self.store.set_master(False,None);self.store.set_master(True,None)
        self.assertFalse(self.boundary.use(stamp,self.use));self.assertEqual(self.calls,1)
        self.assertIsNone(self.port.selection())
        self.assertTrue(self.port.observe(42));new=self.boundary.snapshot();self.assertIsNotNone(new);self.assertNotEqual(stamp,new)
        self.assertFalse(self.boundary.use(stamp,self.use));self.assertTrue(self.boundary.use(new,self.use));self.assertEqual(self.calls,2)
    def test_source_spoof_overlay_and_switch(self):
        stamp=self.enabled();self.assertFalse(self.port.observe(42,flags=0));self.assertFalse(self.boundary.use(stamp,self.use));self.assertEqual(self.calls,0)
        self.assertIsNone(self.boundary.snapshot());self.assertFalse(self.port.observe(42,flags=3));self.assertIsNone(self.boundary.snapshot())
        self.assertTrue(self.port.observe(42));new=self.boundary.snapshot();self.assertIsNotNone(new)
        self.store.set_game(43,True);self.child(43)
        self.assertFalse(self.boundary.use(new,self.use));self.assertIsNone(self.port.selection())
        self.assertFalse(self.port.observe(42));self.assertIsNone(self.boundary.snapshot())
        self.assertTrue(self.port.observe(43));latest=self.boundary.snapshot();self.assertIsNotNone(latest);self.assertTrue(self.boundary.use(latest,self.use))
    def test_exit_during_callback_postcheck(self):
        self.store.set_game(42,True);self.store.set_master(True,None);p,s=self.child(42)
        self.assertIsNone(self.boundary.snapshot());self.port.observe(42);stamp=self.boundary.snapshot();self.assertIsNotNone(stamp)
        def exit_now():p.terminate();p.wait(timeout=2);return self.use()
        self.assertFalse(self.boundary.use(stamp,exit_now));self.assertEqual(self.calls,1);self.assertIsNone(self.port.selection());self.assertIsNone(self.boundary.snapshot())
    def test_locked_writer_fails_closed_and_recovers_only_fresh(self):
        stamp=self.enabled()
        fd=os.open(Path(self.temp.name)/PRIVATE/LOCK,os.O_RDONLY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertFalse(self.boundary.use(stamp,self.use));self.assertIsNone(self.port.selection())
        finally:os.close(fd)
        self.assertEqual(self.calls,0);self.assertIsNone(self.boundary.snapshot())
        self.port.observe(42);new=self.boundary.snapshot();self.assertIsNotNone(new);self.assertFalse(self.boundary.use(stamp,self.use))
        forged=replace(new);self.assertEqual(new,forged);self.assertIsNot(new,forged)
        self.assertFalse(self.boundary.use(forged,self.use));self.assertTrue(self.boundary.use(new,self.use));self.assertEqual(self.calls,1)
    def test_pending_owner_dispatch_refuses_old_source(self):
        stamp=self.enabled()
        # Neutral readiness seam, no pathname socket in the restricted runner.
        a,b=socket.socketpair();self.launch.listener=a
        try:
            b.send(b'pending');self.assertFalse(self.boundary.use(stamp,self.use));self.assertEqual(self.calls,0);self.assertIsNone(self.port.selection())
        finally:self.launch.listener=None;a.close();b.close()
        self.assertIsNone(self.boundary.snapshot());self.port.observe(42);new=self.boundary.snapshot();self.assertIsNotNone(new);self.assertTrue(self.boundary.use(new,self.use))

    def test_failed_cancel_poison_and_no_reentry(self):
        stamp=self.enabled()
        def reenter():self.assertFalse(self.boundary.use(stamp,self.use));return self.use()
        self.assertTrue(self.boundary.use(stamp,reenter));self.assertEqual(self.calls,1)
        self.port.revoke=lambda _reason:False
        self.store.set_master(False,None)
        self.assertFalse(self.boundary.use(stamp,self.use));self.assertTrue(self.boundary.poisoned)
        self.store.set_master(True,None);self.assertIsNone(self.boundary.snapshot());self.assertEqual(self.calls,1)

    @patch("main.time_namespace_identity",return_value=(17,111,0,0))
    def test_diagnostic_report_binds_exact_launch_revision_but_never_activates(self,_clock):
        stamp=self.enabled()
        publisher=OwnerDiagnosticPublisher(self.boundary)
        self.addCleanup(publisher.invalidate)
        path=Path(self.temp.name)/PRIVATE/DIAGNOSTIC
        self.assertTrue(publisher.publish(stamp,"source_selection"))
        record=json.loads(path.read_text())
        self.assertEqual((record["steam_session"],record["launch_epoch"],record["appid"]),
                         (stamp.candidate.launch.steam_session,stamp.candidate.launch.launch_epoch,42))
        self.assertEqual(record["preference_revision"],stamp.settings_revision)
        self.assertEqual(record["time_namespace"],[17,111,0,0])
        with patch("main.time_namespace_identity",return_value=(17,222,0,0)):
            self.assertIsNone(self.store.get_status(42)["owner_diagnostic"])
        status=self.store.get_status(42)
        self.assertIsNone(status["active_appid"]);self.assertEqual(status["runtime_status"],"hold")
        self.assertEqual(status["owner_diagnostic"]["scope"],"recent_owner_report_unverified_launch")
        self.assertFalse(status["owner_diagnostic"]["runtime_active"])
        lfd=os.open(Path(self.temp.name)/PRIVATE/LOCK,os.O_RDWR)
        try:
            fcntl.flock(lfd,fcntl.LOCK_SH|fcntl.LOCK_NB)
            self.assertFalse(publisher.invalidate());self.assertTrue(path.exists())
        finally:os.close(lfd)
        self.assertTrue(publisher.invalidate());self.assertFalse(path.exists())
        self.assertTrue(publisher.publish(stamp,"source_selection"))
        self.assertFalse(publisher.publish(replace(stamp),"source_selection"))
        self.assertFalse(path.exists())
        self.assertTrue(publisher.publish(stamp,"npu_admission"))
        self.child(42)
        self.assertFalse(publisher.publish(stamp,"npu_admission"))
        self.assertFalse(path.exists())
        self.assertIsNone(self.store.get_status(42)["owner_diagnostic"])
    @patch("main.time_namespace_identity",return_value=(17,111,0,0))
    def test_diagnostic_failure_not_capture_authority_and_postcheck_cleanup(self,_clock):
        stamp=self.enabled()
        publisher=OwnerDiagnosticPublisher(self.boundary)
        self.addCleanup(publisher.invalidate)
        path=Path(self.temp.name)/PRIVATE/DIAGNOSTIC
        actual=publisher._write_under_boundary
        def wrong_lock(stamp,phase):
            previous=self.reader.last_lock_identity;self.reader.last_lock_identity=(0,0)
            try:return actual(stamp,phase)
            finally:self.reader.last_lock_identity=previous
        with patch.object(publisher,"_write_under_boundary",side_effect=wrong_lock):
            self.assertFalse(publisher.publish(stamp,"source_selection"))
        self.assertFalse(path.exists());self.assertFalse(self.boundary.poisoned)
        target=Path(self.temp.name)/"other";target.write_text("unchanged")
        path.symlink_to(target)
        self.assertFalse(publisher.publish(stamp,"output_review"))
        self.assertEqual(target.read_text(),"unchanged")
        self.assertFalse(self.boundary.poisoned)
        self.assertTrue(self.boundary.use(stamp,self.use))
        path.unlink()
        actual=publisher._write_under_boundary
        def invalidate_after_write(stamp,phase):
            self.assertTrue(actual(stamp,phase))
            self.port.revoke("synthetic_focus_loss")
            return True
        with patch.object(publisher,"_write_under_boundary",side_effect=invalidate_after_write):
            self.assertFalse(publisher.publish(stamp,"presentation_review"))
        self.assertFalse(path.exists())
        self.assertIsNone(self.store.get_status(42)["owner_diagnostic"])
    @patch("main.time_namespace_identity",return_value=(17,111,0,0))
    def test_foreign_reused_identity_cannot_use_boundary_or_status(self,_clock):
        stamp=self.enabled()
        publisher=OwnerDiagnosticPublisher(self.boundary)
        self.addCleanup(publisher.invalidate)
        path=Path(self.temp.name)/PRIVATE/DIAGNOSTIC
        self.assertTrue(publisher.publish(stamp,"source_selection"))
        saved=path.read_bytes()
        observed=[]
        def foreign():
            token=self.launch._owner
            with patch.object(launch_owner,"get_ident",return_value=token.ident), \
                 patch.object(launch_owner,"get_native_id",return_value=token.native), \
                 patch.object(launch_owner,"current_thread",return_value=token.thread):
                observed.extend([self.boundary.snapshot(),self.boundary.use(stamp,self.use),
                                 self.boundary.close(),publisher.publish(stamp,"npu_admission"),
                                 publisher.invalidate()])
                try:OwnerDiagnosticPublisher(self.boundary)
                except ValueError:observed.append("publisher refused")
                try:SelectionBoundary(self.launch,self.reader,self.port)
                except ValueError:observed.append("boundary refused")
        thread=threading.Thread(target=foreign);thread.start();thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(observed,[None,False,False,False,False,"publisher refused","boundary refused"])
        with patch.object(launch_owner,"getpid",return_value=os.getpid()+1):
            self.assertIsNone(self.boundary.snapshot())
            self.assertFalse(self.boundary.use(stamp,self.use))
            self.assertFalse(self.boundary.close())
            self.assertFalse(publisher.invalidate())
        self.assertEqual(path.read_bytes(),saved)
        self.assertEqual(self.calls,0);self.assertFalse(self.boundary.closed)
        self.assertTrue(self.boundary.use(stamp,self.use));self.assertEqual(self.calls,1)
        self.assertTrue(publisher.invalidate());self.assertFalse(path.exists())
    def test_master_off_and_replaced_source(self):
        stamp=self.enabled();self.assertTrue(self.port.observe(42,surface=99));self.assertFalse(self.boundary.use(stamp,self.use));self.assertEqual(self.calls,0)
        self.assertIsNone(self.boundary.snapshot());self.port.observe(42,surface=99);new=self.boundary.snapshot();self.assertIsNotNone(new)
        self.store.set_master(False,None);self.assertFalse(self.boundary.use(new,self.use));self.assertIsNone(self.port.selection());self.assertEqual(self.calls,0)
        self.assertTrue(self.port.observe(42));self.assertIsNone(self.boundary.snapshot())

if __name__=='__main__':unittest.main()
