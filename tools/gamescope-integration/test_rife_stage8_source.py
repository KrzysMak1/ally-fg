"""Exact Stage8 actual source/worker metadata regression, no model/display."""
from pathlib import Path
import tempfile
import unittest
import test_raw_sdr_source as sdr
import test_rife_stage7_source as stage7

HERE=Path(__file__).resolve().parent
PATCHES=stage7.PATCHES+("gamescope-stage8-rife-reduced-pair.patch",)

@unittest.skipUnless(stage7.comp.AVAILABLE,"requires pinned source and actual Vulkan headers")
class RifeStage8Source(stage7.RifeStage7Test):
    patch_list=PATCHES

    def adjust_mock(self,render,src):
        render=render.replace('#include "AllyFG/raw_sdr_admission.hpp"',
                              '#include "AllyFG/raw_sdr_admission.hpp"\n#include "AllyFG/rife_reduced_pair.hpp"')
        render=render.replace('allyfg::gamescope_integration::RawSdrEvidence color{};',
                              'allyfg::gamescope_integration::RawSdrEvidence color{};\n        allyfg::gamescope_integration::RifeFrameIdentity rife{};')
        # Run the same Stage7 checksum lifetime suite first, then an explicitly
        # enabled Stage8 mode exercising exact metadata/copy and supersession.
        src=src.replace("if(argc==2){",'if(argc==2&&std::string_view(argv[1])!="pair-mode"){')
        src=src.replace('source_fd=open("/dev/null",O_RDONLY);','''if(argc==2)setenv("ALLYFG_RIFE_PAIR_DIAGNOSTIC","1",1);else unsetenv("ALLYFG_RIFE_PAIR_DIAGNOSTIC");
    source_fd=open("/dev/null",O_RDONLY);''')
        src=src.replace('close(source_fd);assert(memory.empty());','''if(argc==2){
        RifeStockDownscale x;assert(x.init(code,sizeof(code),external_props));
        int fake_connector=0;
        RifeObservedKey key{42,3,7,surface,&fake_connector,1,4,4,1920,1080,120000,0,1};
        auto stamp=[&]{
            ++tag.commit_id;tex->allyFgSourceCommit=tag.commit_id;
            auto now=rife_diagnostic_now();assert(now>0);
            tag.rife=rife_capture_epoch_tracker().observe(key,tag.commit_id,now-1,now);
            assert(tag.rife);
        };
        stamp();auto ta=x.record(a,tag,layer);assert(ta&&x.submitted(*ta,51));
        a.acquire.reset();a.release.reset();x.note_completed(51);x.poll(42,3,surface);
        for(int i=0;i<100&&!x.diagnostic_pair_seed_count();++i)std::this_thread::sleep_for(2ms);
        assert(x.diagnostic_pair_seed_count()==1&&x.diagnostic_pair_count()==0);
        stamp();auto tb=x.record(b,tag,layer);assert(tb&&x.submitted(*tb,52));
        b.acquire.reset();b.release.reset();x.note_completed(52);x.poll(42,3,surface);
        for(int i=0;i<100&&!x.diagnostic_pair_count();++i)std::this_thread::sleep_for(2ms);
        assert(x.diagnostic_pair_count()==1);
        // Current source canceled after capture, before actual publication.
        stamp();std::optional<SnapshotSlots::Ticket> tc;
        for(int i=0;i<100&&!tc;++i){x.poll(42,3,surface);tc=x.record(c,tag,layer);if(!tc)std::this_thread::sleep_for(2ms);}
        assert(tc&&x.submitted(*tc,53));
        rife_capture_epoch_tracker().cancel();
        c.acquire.reset();c.release.reset();x.note_completed(53);x.poll(42,3,surface);
        for(int i=0;i<100&&x.diagnostic_count()<3;++i)std::this_thread::sleep_for(2ms);
        assert(x.diagnostic_count()==3&&x.diagnostic_pair_count()==1);
        assert(x.shutdown());
    }
    close(source_fd);assert(memory.empty());''')
        return render,src

    def extra_mock_modes(self):
        return ("pair-mode",)

    def test_exact_immutable_metadata_and_owned_pair(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);sdr.prepare(root,PATCHES)
            h=(root/"src/AllyFG/rife_reduced_pair.hpp")
            self.assertEqual(h.read_bytes(),(HERE/"rife_reduced_pair.hpp").read_bytes())
            source=(root/"src/steamcompmgr.cpp").read_text()
            self.assertIn("tracker.observe(key,commit->commitID,commit->present_time,rife_diagnostic_now(),revoke)",source)
            self.assertIn("frameInfo->allyFgBase.rife = rife_observe_selected_base(pFocus,w,lastCommit.get());",source)
            self.assertIn("rife_observe_selected_base(focus,window,window ? get_window_last_done_commit_peek(window) : nullptr)",source)
            self.assertIn("focus->IsDirty()",source)
            focus_start=source.index("void MakeFocusDirty()")
            focus_end=source.index("static inline uint64_t GetFocusSerial()",focus_start)
            focus=source[focus_start:focus_end]
            self.assertLess(focus.index("begin_focus_transition()"),focus.index("s_ulFocusSerial++;"))
            self.assertLess(focus.index("s_ulFocusSerial++;"),focus.index("end_focus_transition("))
            commit=(root/"src/commit.cpp").read_text()
            self.assertLess(commit.index("present_time = now;"),commit.index("listCommitsDone.push_back"))
            self.assertIn("clock_gettime(CLOCK_MONOTONIC, &ts)",source)
            header=(root/"src/AllyFG/stock_downscale.hpp").read_text()
            self.assertLess(header.index("states_.submitted(ticket)"),header.index("s.reduced.stock_sequence=sequence"))
            self.assertLess(header.index("pair_store_->accept(s.reduced"),header.index("states_.worker_finished(*ticket)"))
            self.assertNotIn("ally_rife_neutral_submit",header)
            main=root/"pair.cpp";main.write_text((HERE/"test_rife_reduced_pair.cpp").read_text().replace('#include "rife_reduced_pair.hpp"','#include "src/AllyFG/rife_reduced_pair.hpp"'))
            sdr.compile_run(root,main)

if __name__=="__main__":unittest.main()
