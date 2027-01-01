import unittest
from dataclasses import replace
from nested_title_plan import LaunchKey, FileIdentity, NestedScopeEvidence, InnerSource, plan_title, correlate_scope, current_scope, Ingress

class PlanTests(unittest.TestCase):
    def setUp(self):
        self.key=LaunchKey(13,1,123456)
        self.plan=plan_title(self.key,'/opt/allyfg/gamescope','/run/user/1000/wayland-0','/run/user/1000/allyfg-private/title-1',('proton','run','game name.exe','--literal'),1280,720,('WAYLAND_SOCKET','STEAM_GAME_DISPLAY_1','ALLYFG_RIFE_INPUT_APPID','SteamAppId'))
    def test_exact_inert_options_and_env(self):
        p=self.plan
        self.assertEqual(p.argv,('/opt/allyfg/gamescope','--backend','wayland','--xwayland-count','1','-w','1280','-h','720','-W','1280','-H','720','--','proton','run','game name.exe','--literal'))
        self.assertFalse(p.launch_ready);self.assertFalse(p.capture_allowed)
        self.assertEqual(dict(p.set_env)['WAYLAND_DISPLAY'],'/run/user/1000/wayland-0')
        self.assertEqual(dict(p.set_env)['XDG_RUNTIME_DIR'],'/run/user/1000/allyfg-private/title-1')
        self.assertIn('WAYLAND_SOCKET',p.unset_env);self.assertIn('STEAM_GAME_DISPLAY_1',p.unset_env);self.assertIn('ALLYFG_RIFE_INPUT_APPID',p.unset_env);self.assertNotIn('SteamAppId',p.unset_env)
        self.assertNotIn('game name.exe',repr(p));self.assertNotIn('proton',repr(p))
    def test_refuse_noncanonical_paths_and_unbounded_input(self):
        args=(self.key,'/opt/allyfg/gamescope','/run/user/1000/wayland-0','/run/user/1000/allyfg-private/title-1',('proton',),1280,720,())
        for i,bad in [(0,LaunchKey(13,1,769)),(0,LaunchKey(13,1,True)),(0,LaunchKey(13,0,123)),(1,'gamescope'),(2,'wayland-0'),(3,'/run/user/1000'),(3,'/run/user/1000/../x'),(4,()),(4,('x\x00',)),(4,('x',)*129),(5,1921),(6,True),(7,('X=Y',))]:
            v=list(args);v[i]=bad
            with self.assertRaises(ValueError):plan_title(*v)
    def evidence(self):
        return NestedScopeEvidence(self.key,self.plan.digest,21,22,23,24,25,26,FileIdentity(1,2),FileIdentity(1,3),FileIdentity(1,4),FileIdentity(1,5),0,1,Ingress.PRIVATE_NAMESPACE,*(True,)*11)
    def source(self):
        return InnerSource(22,25,26,0,101,102,103,201,202,104,105,106,1280,720,True,True,True,True,True,True,False,False,False)
    def test_scope_evidence_exact_source_and_replacement(self):
        e=self.evidence();s=self.source();m=correlate_scope(self.plan,e,s)
        self.assertIsNotNone(m);self.assertFalse(m.capture_allowed);self.assertTrue(current_scope(m,self.plan,e,s))
        self.assertFalse(current_scope(m,self.plan,e,replace(s,surface_epoch=107)))
        self.assertFalse(current_scope(m,self.plan,replace(e,owner_revision=27),s))
    def test_mutated_plan_cannot_reuse_fingerprint(self):
        e=self.evidence();s=self.source();old=correlate_scope(self.plan,e,s);self.assertIsNotNone(old)
        for changed in (replace(self.plan,argv=self.plan.argv+('different',)),
                        replace(self.plan,set_env=(('WAYLAND_DISPLAY','/run/user/1000/other'),self.plan.set_env[1])),
                        replace(self.plan,unset_env=self.plan.unset_env+('ALLYFG_OTHER',)),
                        replace(self.plan,unset_env=self.plan.unset_env+('PATH',)),
                        replace(self.plan,launch=LaunchKey(13,2,123456))):
            self.assertIsNone(correlate_scope(changed,e,s));self.assertFalse(current_scope(old,changed,e,s))
        arbitrary=replace(self.plan,digest=b'x'*32);fake_e=replace(e,plan_digest=b'x'*32)
        self.assertIsNone(correlate_scope(arbitrary,fake_e,s))
        relaunch=replace(self.plan,launch=LaunchKey(13,2,123456));fake_e=replace(e,launch=relaunch.launch)
        self.assertIsNone(correlate_scope(relaunch,fake_e,s))

    def test_every_proof_required_and_no_appid_heuristic(self):
        e=self.evidence();s=self.source()
        for field in ('outer_peer_verified','host_protocols_verified','actual_wayland_backend','primary_ipc_contract_verified','nested_process_live','runtime_private','wayland_socket_private','primary_group_live','xwayland_server_live','exclusive_title_ingress_verified','all_display_clients_attributed'):
            self.assertIsNone(correlate_scope(self.plan,replace(e,**{field:False}),s),field)
        for field in ('same_server','owner_title_lineage','real_main_base','exact_current_focus','explicit_acquire_release','raw_sdr_admitted'):
            self.assertIsNone(correlate_scope(self.plan,e,replace(s,**{field:False})),field)
        for field in ('overlay_or_desktop','override_or_repeat','screenshot_or_generated'):
            self.assertIsNone(correlate_scope(self.plan,e,replace(s,**{field:True})),field)
        for altered in (replace(e,ingress=Ingress.PUBLIC_OR_UNKNOWN),replace(e,xwayland_count=2),replace(e,xwayland_index=1),replace(e,launch=LaunchKey(13,2,123456)),replace(e,plan_digest=b'\0'*32),replace(e,inner_wayland=e.outer_wayland),replace(e,nested_process=0)):
            self.assertIsNone(correlate_scope(self.plan,altered,s))
        for altered in (replace(s,nested_process=999),replace(s,server_epoch=999),replace(s,owner_revision=999),replace(s,window_seq=0),replace(s,width=1921),replace(s,source_resource=0),replace(s,commit_id=0),replace(s,ready_ns=0)):
            self.assertIsNone(correlate_scope(self.plan,e,altered))

if __name__=='__main__':unittest.main()
