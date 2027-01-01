#include "dedicated_import_coordinator.hpp"
#include "test_async_dmabuf_peer.hpp"
#include <cassert>
extern "C" {
const AllyOutputDispatch *ally_test_dispatch(void);
AllyOutputEvidence ally_test_evidence(void);
int ally_test_live_resources(void);
int ally_test_export_fd(void);
int ally_test_create_calls(void);
void ally_test_reset(int);
}
using namespace allyfg::gamescope_integration;
static DedicatedImportEpoch epoch(Fixture& f){return {f.factory,7,11,22,3,4,4};}
static void start(DedicatedImportCoordinator& c,Fixture& f,std::chrono::milliseconds timeout=1s){
    auto evidence=ally_test_evidence();
    assert(c.begin(*ally_test_dispatch(),evidence,epoch(f),4,4,timeout));
    assert(c.retaining_allocation()&&ally_test_live_resources()==3);
    int fd=ally_test_export_fd();assert(fd>=0&&fcntl(fd,F_GETFD)>=0);
    f.exchange();assert(f.host.creates==1);
}
static void destroyed(){
    assert(!ally_test_live_resources());
    int fd=ally_test_export_fd();if(fd>=0)assert(fcntl(fd,F_GETFD)<0);
}
int main(int argc,char** argv){
    if(argc==2&&std::strcmp(argv[1],"--abandon")==0){
        Fixture f;ally_test_reset(0);
        {
            DedicatedImportCoordinator c;start(c,f);
        }
        // Defensive abandonment keeps the exact stable listener and whole
        // allocation quarantined even when a late terminal reply arrives.
        assert(ally_test_live_resources()==3&&fcntl(ally_test_export_fd(),F_GETFD)>=0);
        f.reply(false);f.receive();f.exchange();
        assert(f.host.destroys==1&&ally_test_live_resources()==3);
        return 0;
    }
    if(argc==2&&std::strcmp(argv[1],"--unexpected-release")==0){
        Fixture f;ally_test_reset(0);DedicatedImportCoordinator c;start(c,f);
        f.reply(true);f.receive();
        auto r=c.take_registration(epoch(f));assert(r&&r->owner->initially_unattached());
        wl_buffer_send_release(f.host.buffer);wl_display_flush_clients(f.server);f.receive();
        assert(!r->owner->initially_unattached()&&r->owner->unexpected_release());
        r.reset(); // No proof to free or reuse; defensive quarantine.
        wl_buffer_send_release(f.host.buffer);wl_display_flush_clients(f.server);f.receive(); // detached userdata
        assert(ally_test_live_resources()==3&&fcntl(ally_test_export_fd(),F_GETFD)>=0);
        return 0;
    }
    if(argc==2&&std::strcmp(argv[1],"--quarantine-disconnect")==0){
        Fixture f;ally_test_reset(0);DedicatedImportCoordinator c;start(c,f);
        f.reply(true);f.receive();auto r=c.take_registration(epoch(f));assert(r);
        auto wrong=epoch(f);++wrong.connection_epoch;
        assert(!r->owner->quarantine_before_display_disconnect(wrong));
        assert(r->owner->quarantine_before_display_disconnect(epoch(f))&&!r->owner->initially_unattached());
        f.disconnect();r.reset();
        assert(ally_test_live_resources()==3&&fcntl(ally_test_export_fd(),F_GETFD)>=0);
        return 0;
    }
    assert(argc==1);
    {
        Fixture f;ally_test_reset(0);DedicatedImportCoordinator c;start(c,f);
        assert(!c.take_registration(epoch(f)));
        f.reply(true);f.receive();
        auto r=c.take_registration(epoch(f));assert(r&&r->owner&&r->host_buffer);
        const auto& a=r->owner->allocation();
        assert(a.fd==ally_test_export_fd()&&a.width==4&&a.height==4&&a.connection_epoch==11&&a.feedback_serial==22);
        assert(r->width==4&&r->height==4&&r->host_buffer==r->owner->buffer()&&r->owner->identity()==epoch(f));
        assert(c.state()==DedicatedImportCoordinator::State::Transferred&&!c.retaining_allocation());
        assert(!c.take_registration(epoch(f))&&r->owner->initially_unattached());
        auto evidence=ally_test_evidence();assert(!c.begin(*ally_test_dispatch(),evidence,epoch(f),4,4,1s));
        assert(ally_test_live_resources()==3);
        r.reset();f.exchange();destroyed();
        assert(f.host.destroys==1&&f.host.buffers_destroyed==1);
    }
    {
        Fixture f;ally_test_reset(0);DedicatedImportCoordinator c;start(c,f);
        f.reply(false);f.receive();
        assert(c.poll(epoch(f))==DedicatedImportCoordinator::State::Retired);
        assert(!c.retaining_allocation());destroyed();f.exchange();
    }
    for(bool success:{false,true}){
        Fixture f;ally_test_reset(0);DedicatedImportCoordinator c;start(c,f,1ms);
        std::this_thread::sleep_for(10ms);
        assert(c.poll(epoch(f))==DedicatedImportCoordinator::State::Draining&&c.retaining_allocation());
        assert(ally_test_live_resources()==3);
        f.reply(success);f.receive();
        assert(c.poll(epoch(f))==DedicatedImportCoordinator::State::Retired&&!c.retaining_allocation());
        destroyed();f.exchange();assert(f.host.buffers_destroyed==unsigned(success));
    }
    {
        Fixture f;ally_test_reset(0);DedicatedImportCoordinator c;start(c,f);
        auto stale=epoch(f);++stale.feedback_serial;
        assert(c.poll(stale)==DedicatedImportCoordinator::State::Draining&&c.retaining_allocation());
        f.reply(true);f.receive();assert(!c.take_registration(epoch(f)));
        assert(c.state()==DedicatedImportCoordinator::State::Retired);destroyed();f.exchange();
    }
    for(bool change_geometry:{false,true}){
        Fixture f;ally_test_reset(0);DedicatedImportCoordinator c;start(c,f);
        f.reply(true);f.receive();auto stale=epoch(f);
        if(change_geometry){++stale.output_generation;++stale.width;}else ++stale.device_epoch;
        assert(!c.take_registration(stale)&&!c.retaining_allocation());
        destroyed();f.exchange();assert(f.host.buffers_destroyed==1);
    }
    {
        Fixture f;ally_test_reset(0);DedicatedImportCoordinator c;start(c,f);
        wl_client_destroy(f.server_client);f.server_client=nullptr;
        assert(wl_display_prepare_read(f.display)==0&&wl_display_read_events(f.display)<0);
        auto original=epoch(f),wrong=original;++wrong.connection_epoch;
        assert(!c.transport_failed(wrong)&&!c.prepare_display_disconnect(wrong)&&!c.after_display_disconnected(original));
        assert(c.transport_failed(original)&&c.retaining_allocation()&&ally_test_live_resources()==3);
        assert(c.prepare_display_disconnect(original)&&c.retaining_allocation());
        f.disconnect();assert(!c.after_display_disconnected(wrong)&&c.retaining_allocation());
        assert(c.after_display_disconnected(original));
        assert(c.state()==DedicatedImportCoordinator::State::Retired&&!c.retaining_allocation());destroyed();
    }
    {
        Fixture f;ally_test_reset(6);DedicatedImportCoordinator c;auto e=ally_test_evidence();
        assert(!c.begin(*ally_test_dispatch(),e,epoch(f),4,4,1s));
        assert(c.state()==DedicatedImportCoordinator::State::Rejected&&!c.retaining_allocation());
        destroyed();f.exchange();assert(!f.host.creates);
    }
    {
        Fixture f;ally_test_reset(0);DedicatedImportCoordinator c;auto e=ally_test_evidence();
        auto stale=epoch(f);++stale.feedback_serial;
        assert(!c.begin(*ally_test_dispatch(),e,stale,4,4,1s));
        assert(!ally_test_create_calls()&&!c.retaining_allocation());destroyed();
    }
}
