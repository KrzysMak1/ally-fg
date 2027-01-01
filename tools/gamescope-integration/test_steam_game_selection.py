"""Inactive Steam launch policy and exact stock provenance; no Steam/device use."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
import test_raw_sdr_source as sdr
import test_rife_stage9_source as stage9

HERE=Path(__file__).resolve().parent

class SteamGameSelection(unittest.TestCase):
    @unittest.skipUnless(shutil.which("g++"),"requires C++23")
    def test_owner_policy(self):
        with tempfile.TemporaryDirectory() as work:
            binary=Path(work)/"test"
            subprocess.run(["g++","-std=c++23","-fno-exceptions","-ffast-math","-Wall","-Wextra","-Werror","-pedantic",
                            str(HERE/"test_steam_game_selection.cpp"),"-o",str(binary)],check=True,timeout=30)
            subprocess.run([str(binary)],check=True,timeout=5)

    @unittest.skipUnless(stage9.stage8.stage7.comp.AVAILABLE,"requires exact pinned source and Vulkan headers")
    def test_actual_stock_appid_is_not_launch_authority(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);sdr.prepare(root,stage9.PATCHES)
            source=(root/"src/steamcompmgr.cpp").read_text()
            self.assertIn('#define GAME_PROP\t\t\t"STEAM_GAME"',source)
            self.assertIn('w->steamAppID = get_prop(ctx, w->xwayland().id, ctx->atoms.gameAtom, 0);',source)
            self.assertIn('new_win->appID = gamescope::Process::GetAppIdFromPid( new_win->pid );',source)
            self.assertIn('w->appID = w->xwayland().id;',source)
            self.assertIn('w->appID = appID;',source)
            process=(Path(os.environ["GAMESCOPE_SOURCE_DIR"])/"src/Utils/Process.cpp").read_text()
            self.assertIn('GetAppIdFromCgroup( cgroup_file )',process)
            self.assertIn('GetAppIdFromReaper( pid )',process)
            observe=source[source.index('rife_observe_selected_base('):source.index('static void\npaint_window(',source.index('rife_observe_selected_base('))]
            for token in ('focus != GetCurrentFocus()','window != focus->focusWindow','window->appID != app',
                          'commit->appID != app','commit->win_seq != window->seq','commit->surf != window->main_surface()',
                          'commit->is_steam','window_is_steam(window)','window->isOverlay','window->isExternalOverlay',
                          'window->isSteamStreamingClient','focus->overrideWindow','commit->bOverrideContent',
                          'commit->pAcquirePoint','commit->allyFgReleasePoint.expired()','raw_sdr_admitted(',
                          'GetFocusSerial() != focusSerial','GetBackend()->GetCurrentConnector() != connector'):
                self.assertIn(token,observe)
            dirty=source[source.index('void MakeFocusDirty()'):source.index('static inline uint64_t GetFocusSerial()')]
            self.assertLess(dirty.index('begin_focus_transition()'),dirty.index('s_ulFocusSerial++'))
            self.assertGreater(dirty.index('end_focus_transition('),dirty.index('s_ulFocusSerial++'))
            compute=(root/"src/AllyFG/stock_downscale.hpp").read_text()
            self.assertIn('static const auto target=parse_observe_app_id(std::getenv("ALLYFG_RIFE_INPUT_APPID"));',compute)
            self.assertIn('return !snapshot_target_app_id()&&!downscale_requested_app_id()&&raw_image_capability_enabled()?rife_requested_app_id():0;',compute)
            self.assertNotIn('steam_game_selection.hpp',compute)
            self.assertNotIn('SteamGameCapturePolicy',source)

if __name__=="__main__":unittest.main()
