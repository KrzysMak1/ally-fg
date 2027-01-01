#include "test_async_dmabuf_peer.hpp"
int main(){
    {
        Fixture f;AsyncDmabufImport import;
        int fd=pixel_fd();
        assert(import.begin(f.factory,{fd,4,4,0,16,64},1s));
        close(fd); // Actual wire still owns a duplicate until send.
        assert(import.state()==State::Pending&&import.retains_allocation());
        assert(!import.begin(f.factory,{fd,4,4,0,16,64},1s));
        assert(!import.take_unattached(&listener,nullptr));
        f.exchange();assert(f.host.creates==1&&f.host.fd>=0);
        f.reply(true);f.receive();
        assert(import.state()==State::Ready&&import.retains_allocation());
        auto* buffer=import.take_unattached(&listener,nullptr);assert(buffer);
        assert(import.state()==State::Transferred&&!import.retains_allocation());
        assert(!import.take_unattached(&listener,nullptr));
        wl_buffer_destroy(buffer);f.exchange();
        assert(f.host.destroys==1&&f.host.buffers_destroyed==1&&f.host.fd==-1);
    }
    {
        Fixture f;AsyncDmabufImport import;int fd=pixel_fd();
        assert(import.begin(f.factory,{fd,4,4,0,16,64},1s));close(fd);
        f.exchange();f.reply(false);f.receive();f.exchange();
        assert(import.state()==State::Failed&&!import.retains_allocation()&&f.host.destroys==1);
        assert(!import.take_unattached(&listener,nullptr));
    }
    for(bool success:{false,true}){
        Fixture f;AsyncDmabufImport import;int fd=pixel_fd();
        assert(import.begin(f.factory,{fd,4,4,0,16,64},1ms));close(fd);
        f.exchange();std::this_thread::sleep_for(10ms);import.poll();
        assert(import.state()==State::ExpiredPending&&import.retains_allocation()&&f.host.params);
        f.reply(success);f.receive();f.exchange();
        assert(import.state()==State::Expired&&!import.retains_allocation()&&f.host.destroys==1);
        assert(f.host.buffers_destroyed==unsigned(success));
    }
    {
        Fixture f;AsyncDmabufImport import;int fd=pixel_fd();
        assert(import.begin(f.factory,{fd,4,4,0,16,64},1ms));close(fd);
        f.exchange();f.reply(true);std::this_thread::sleep_for(10ms);
        // No poll before dispatch: the callback itself rejects a late reply.
        f.receive();f.exchange();assert(import.state()==State::Expired&&f.host.buffers_destroyed==1);
    }
    {
        Fixture f;AsyncDmabufImport import;int fd=pixel_fd();
        assert(import.begin(f.factory,{fd,4,4,0,16,64},1s));close(fd);
        f.exchange();import.prepare_display_disconnect();assert(import.retains_allocation());
        f.disconnect();import.after_display_disconnected();
        assert(import.state()==State::Disconnected&&!import.retains_allocation());
    }
    for(bool success:{false,true}){
        Fixture f;int fd=pixel_fd();
        {
            AsyncDmabufImport import;
            assert(import.begin(f.factory,{fd,4,4,0,16,64},1s));close(fd);
            f.exchange();assert(import.retains_allocation());
            // Defensive destruction detaches userdata, not allocation proof.
            // Test owns neutral storage via the fake host fd until drain.
        }
        f.reply(success);f.receive();f.exchange();
        assert(f.host.destroys==1&&f.host.buffers_destroyed==unsigned(success));
    }
    {
        Fixture f;AsyncDmabufImport import;int fd=pixel_fd();
        assert(import.begin(f.factory,{fd,4,4,0,16,64},250ms));close(fd);
        f.exchange();f.reply(true);f.receive();
        assert(import.state()==State::Ready&&!import.take_unattached(nullptr,nullptr));
        std::this_thread::sleep_for(300ms);
        assert(!import.take_unattached(&listener,nullptr)&&import.state()==State::Expired);
        f.exchange();assert(f.host.buffers_destroyed==1&&!import.retains_allocation());
    }
    {
        Fixture f;AsyncDmabufImport import;int fd=pixel_fd();
        assert(import.begin(f.factory,{fd,4,4,0,16,64},1s));close(fd);
        f.exchange();
        // Actual peer disconnect yields fatal client transport error.
        wl_client_destroy(f.server_client);f.server_client=nullptr;
        assert(wl_display_prepare_read(f.display)==0);
        assert(wl_display_read_events(f.display)<0);
        import.transport_failed();
        assert(import.state()==State::ConnectionError&&import.retains_allocation());
        assert(!import.take_unattached(&listener,nullptr));
        import.prepare_display_disconnect();assert(import.retains_allocation());
        f.disconnect();import.after_display_disconnected();
        assert(import.state()==State::Disconnected&&!import.retains_allocation());
    }
    for(unsigned mode=0;mode<7;++mode){
        Fixture f;AsyncDmabufImport import;int fd=pixel_fd();
        AsyncDmabufImport::Plane p{fd,4,4,0,16,64};
        if(mode==0)p.width=0;
        if(mode==1)p.stride=12;
        if(mode==2)p.offset=4;
        if(mode==3)p.allocation_bytes=65;
        if(mode==4)p.fd=-1;
        if(mode==5)p.stride=UINT32_MAX-3;
        if(mode==6)p.offset=1;
        assert(!import.begin(f.factory,p,1s));close(fd);
        assert(import.state()==State::Rejected&&!import.retains_allocation());
        f.exchange();assert(f.host.creates==0&&!f.host.params);
    }
}
