import unittest
from dataclasses import replace
from nested_title_plan import LaunchKey, FileIdentity, plan_title, correlate_scope
from sdl_x11_title_plan import (Route, SdlEvidence, plan_sdl_x11_title,
                               missing_proofs)

class SdlPlanTests(unittest.TestCase):
    def setUp(self):
        self.key=LaunchKey(13,1,123456)
        self.args=(Route.SDL_X11_EXPLICIT_HOLD,self.key,'/opt/allyfg/gamescope',
                   ':5','/run/user/1000/outer.Xauthority',
                   '/run/user/1000/allyfg/title-1',('proton','game name.exe'),
                   1280,720,('WAYLAND_DISPLAY','WAYLAND_SOCKET','SDL_HINT_OTHER',
                             'STEAM_GAME_DISPLAY_2','ALLYFG_OLD','SteamAppId'))
        self.plan=plan_sdl_x11_title(*self.args)

    def test_exact_projection_and_no_authority(self):
        p=self.plan
        self.assertEqual(p.argv,('/opt/allyfg/gamescope','--backend','sdl',
                                '--xwayland-count','1','-w','1280','-h','720',
                                '-W','1280','-H','720','--','proton','game name.exe'))
        self.assertEqual(dict(p.set_env),{'DISPLAY':':5','XAUTHORITY':'/run/user/1000/outer.Xauthority',
                                          'XDG_RUNTIME_DIR':'/run/user/1000/allyfg/title-1',
                                          'SDL_VIDEODRIVER':'x11'})
        for name in ('WAYLAND_DISPLAY','WAYLAND_SOCKET','GAMESCOPE_WAYLAND_DISPLAY',
                     'SDL_HINT_OTHER','STEAM_GAME_DISPLAY_2','ALLYFG_OLD'):
            self.assertIn(name,p.unset_env)
        self.assertFalse(set(dict(p.set_env)) & set(p.unset_env))
        self.assertNotIn('SteamAppId',p.unset_env)
        self.assertFalse(p.launch_ready); self.assertFalse(p.capture_allowed)
        self.assertNotIn('game name.exe',repr(p))

    def test_bad_arguments(self):
        for i,bad in ((0,'SDL_X11_EXPLICIT_HOLD'),(1,LaunchKey(1,0,123)),
                      (2,'gamescope'),(3,'host:5'),(3,':05'),(3,':5.1'),
                      (3,':65536'),(3,':5\n'),(4,'relative'),
                      (4,'/run/user/1000/allyfg/title-1/auth'),(5,'/tmp/../foo'),
                      (6,()),(6,('x\0',)),(7,True),(8,1081),(9,('X=Y',))):
            args=list(self.args);args[i]=bad
            with self.assertRaises(ValueError):plan_sdl_x11_title(*args)

    def evidence(self):
        return SdlEvidence(self.key,self.plan.digest,'sdl','x11',
                           FileIdentity(1,2),FileIdentity(1,3),FileIdentity(1,4),
                           FileIdentity(1,5),FileIdentity(1,6),17,18,19,20,21,22,
                           *(True,)*11)

    def test_all_evidence_diagnostic_only(self):
        p=self.plan;e=self.evidence()
        self.assertEqual(missing_proofs(p,e),())
        self.assertFalse(p.launch_ready);self.assertFalse(p.capture_allowed)
        for name in ('actual_backend_verified','outer_peer_auth_verified','outer_surface_verified',
                     'private_runtime_verified','exclusive_inner_ingress_verified',
                     'launch_group_live_verified','inner_source_verified',
                     'child_env_separated_verified','title_ipc_verified',
                     'input_overlay_verified','presentation_pacing_verified'):
            self.assertIn(name,missing_proofs(p,replace(e,**{name:False})))
            self.assertIn(name,missing_proofs(p,replace(e,**{name:1})))
        for bad in (replace(e,backend='wayland'),replace(e,video_driver='wayland'),
                    replace(e,launch=LaunchKey(13,2,123456)),replace(e,plan_digest=b'x'*32),
                    replace(e,outer_authority=e.outer_listener),replace(e,outer_window=0)):
            self.assertTrue(missing_proofs(p,bad))

    def test_replay_and_wayland_distinct(self):
        p=self.plan;e=self.evidence()
        for bad in (replace(p,argv=p.argv+('changed',)),
                    replace(p,set_env=p.set_env[:-1]+(('SDL_VIDEODRIVER','wayland'),)),
                    replace(p,unset_env=p.unset_env+('PATH',)),replace(p,digest=b'x'*32),
                    replace(p,launch=LaunchKey(13,2,123456))):
            self.assertTrue(missing_proofs(bad,e))
        w=plan_title(self.key,'/opt/allyfg/gamescope','/run/user/1000/wl',
                     '/run/user/1000/allyfg/title-1',('proton',),1280,720)
        self.assertTrue(missing_proofs(w,e))
        self.assertIsNone(correlate_scope(p,None,None))
        self.assertEqual(w.argv[2],'wayland')
if __name__=='__main__':unittest.main()
