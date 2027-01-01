#include "steam_game_selection.hpp"
#include <cassert>
using namespace allyfg::gamescope_integration;
int main(){
    SteamGameCapturePolicy p;uint64_t e=0;
    SteamLaunch a{11,1,1234},b{11,2,5678},same{11,3,5678};
    Domain da{1234,100,10,20,30,1920,1080,true},db{5678,101,11,21,31,1280,720,true};
    auto window=[](SteamLaunch launch,Domain d){return SteamSelectedWindow{launch,d,launch.app_id,launch.app_id,77,true,true,true,true,true,true,true,false,false,false,false,false,false,false,false};};
    auto prefs=[](SteamLaunch l,bool master=true,bool game=true,uint32_t multiplier=2,SteamFgModel model=SteamFgModel::Rife){return SteamGamePreference{l.app_id,master,game,multiplier,model};};
    assert(!p.selection());assert(!p.observe_window(++e,window(a,da)));assert(!p.selection());
    assert(p.set_launch(++e,a));assert(!p.selection());assert(p.observe_window(++e,window(a,da)));assert(!p.selection());
    assert(p.set_preference(++e,a,prefs(a)));auto sa=*p.selection();assert(sa.launch==a&&sa.domain==da&&sa.revocation&&sa.preference_revision);
    RealCommit real{da,5,1000,true,true,false,true};assert(p.admit_real(sa,real));auto bad=real;bad.domain.window_seq++;assert(!p.admit_real(sa,bad));bad=real;bad.abandoned=true;assert(!p.admit_real(sa,bad));
    assert(p.observe_window(++e,window(a,da)));assert(p.current(sa)); // duplicate same owner observation
    assert(p.invalidate(++e));assert(!p.current(sa)&&!p.selection());assert(p.observe_window(++e,window(a,da)));auto again=*p.selection();assert(again.revocation!=sa.revocation&&!p.current(sa));
    auto overlay=window(a,da);overlay.is_overlay=true;assert(!p.observe_window(++e,overlay));assert(!p.current(again)&&!p.selection());
    assert(p.observe_window(++e,window(a,da)));again=*p.selection();auto spoof=window(a,da);spoof.launch_ownership_verified=false;assert(!p.observe_window(++e,spoof)&&!p.current(again));
    assert(p.observe_window(++e,window(a,da)));again=*p.selection();auto mismatch=window(a,da);mismatch.commit_app_id=5678;assert(!p.observe_window(++e,mismatch)&&!p.current(again));
    assert(p.observe_window(++e,window(a,da)));again=*p.selection();assert(p.set_preference(++e,a,prefs(a,false)));assert(!p.selection()&&!p.current(again));
    assert(p.set_preference(++e,a,prefs(a)));again=*p.selection();assert(p.set_preference(++e,a,prefs(a,true,false)));assert(!p.selection()&&!p.current(again));
    assert(p.set_preference(++e,a,prefs(a,true,true,3)));assert(!p.selection());assert(p.set_preference(++e,a,prefs(a,true,true,2,SteamFgModel::DualPyr)));assert(!p.selection());
    assert(p.set_preference(++e,a,prefs(a)));auto killed=*p.selection();assert(p.disable_master(++e));assert(!p.current(killed)&&!p.selection());assert(p.observe_window(++e,window(a,da))&&!p.selection());
    assert(p.set_preference(++e,a,prefs(a)));auto before=*p.selection();
    for(int axis=0;axis<4;++axis){if(axis==0)++da.window_seq;if(axis==1)++da.surface_epoch;if(axis==2)++da.geometry_epoch;if(axis==3)++da.display_epoch;assert(p.observe_window(++e,window(a,da)));assert(!p.current(before));before=*p.selection();}
    // Runtime selection is exact launch/candidate only, never inferred from focus.
    assert(p.set_launch(++e,b));assert(!p.selection()&&!p.current(before));assert(!p.observe_window(++e,window(a,da)));assert(!p.set_preference(++e,a,prefs(a)));
    assert(p.set_preference(++e,b,prefs(b)));assert(!p.selection());assert(p.observe_window(++e,window(b,db)));auto sb=*p.selection();
    assert(!p.observe_window(e-1,window(a,da)));assert(p.current(sb)); // stale event must not overwrite live current
    assert(p.set_launch(++e,same));assert(!p.selection()&&!p.current(sb));assert(!p.observe_window(++e,window(b,db)));assert(p.set_preference(++e,same,prefs(same)));assert(p.observe_window(++e,window(same,db)));auto sc=*p.selection();
    assert(!p.set_launch(++e,b));assert(!p.selection()&&!p.current(sc)); // replay older launch cannot arm
    assert(!p.set_launch(++e,SteamLaunch{11,4,769}));assert(!p.selection()); // Steam shell never game
    assert(p.set_launch(++e,SteamLaunch{11,5,5678}));assert(p.clear_launch(++e));assert(!p.selection());
    SteamGameCapturePolicy q;assert(q.set_launch(1,a));assert(q.set_preference(2,a,prefs(a)));auto base=window(a,da);
    for(int field=0;field<15;++field){auto w=base;switch(field){case 0:w.steam_mode=false;break;case 1:w.live_base=false;break;case 2:w.exact_current_focus=false;break;case 3:w.exact_main_surface=false;break;case 4:w.single_unambiguous_layer=false;break;case 5:w.has_explicit_acquire_release=false;break;case 6:w.launch_ownership_verified=false;break;case 7:w.is_steam=true;break;case 8:w.is_overlay=true;break;case 9:w.is_external_overlay=true;break;case 10:w.is_streaming_client=true;break;case 11:w.is_desktop=true;break;case 12:w.is_override=true;break;case 13:w.is_cached_or_repeat=true;break;case 14:w.is_screenshot_or_generated=true;break;}
        assert(!q.observe_window(uint64_t(3+field),w)&&!q.selection());}
    base.source_lease=0;assert(!q.observe_window(18,base)&&!q.selection());
    assert(q.observe_window(19,window(a,da)));auto qs=*q.selection();auto wrong=qs;++wrong.source_lease;assert(!q.current(wrong));wrong=qs;++wrong.preference_revision;assert(!q.current(wrong));wrong=qs;++wrong.launch.launch_epoch;assert(!q.current(wrong));
    auto replaced=window(a,da);++replaced.source_lease;assert(q.observe_window(20,replaced)&&!q.current(qs));auto live=*q.selection();
    assert(!q.observe_window(UINT64_MAX,replaced)&&!q.current(live)&&!q.selection());assert(!q.observe_window(21,replaced));

}
