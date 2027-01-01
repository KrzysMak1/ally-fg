// Actual libwayland wire fixture, fake host and memfd only, no DRM or GPU.
#include "async_dmabuf_import.hpp"
#include "linux-dmabuf-server.h"
#include <wayland-server.h>
#include <cassert>
#include <cstring>
#include <sys/mman.h>
#include <sys/socket.h>
#include <thread>
using allyfg::gamescope_integration::AsyncDmabufImport;
namespace {
struct Host {
    wl_resource* params=nullptr;
    unsigned creates=0, destroys=0, buffers_destroyed=0;
    int fd=-1;
};
static void destroy_buffer(wl_client*,wl_resource* r){wl_resource_destroy(r);}
static void free_buffer(wl_resource* r){
    ++static_cast<Host*>(wl_resource_get_user_data(r))->buffers_destroyed;
}
static const struct wl_buffer_interface buffer_impl{destroy_buffer};
static void params_destroy(wl_client*,wl_resource* r){wl_resource_destroy(r);}
static void params_free(wl_resource* r){
    auto& h=*static_cast<Host*>(wl_resource_get_user_data(r));
    assert(h.params==r);h.params=nullptr;++h.destroys;
    if(h.fd>=0){close(h.fd);h.fd=-1;}
}
static void add(wl_client*,wl_resource* r,int32_t fd,uint32_t plane,uint32_t offset,uint32_t stride,
                uint32_t hi,uint32_t lo){
    auto& h=*static_cast<Host*>(wl_resource_get_user_data(r));
    assert(h.fd==-1&&fd>=0&&!plane&&!offset&&stride==16&&!hi&&!lo);
    h.fd=fd;
    char c=0;assert(pread(fd,&c,1,0)==1&&c=='X');
}
static void create(wl_client*,wl_resource* r,int32_t w,int32_t h,uint32_t fmt,uint32_t flags){
    auto& host=*static_cast<Host*>(wl_resource_get_user_data(r));
    assert(host.fd>=0&&w==4&&h==4&&fmt==AsyncDmabufImport::argb8888&&!flags);++host.creates;
}
static void create_immed(wl_client*,wl_resource*,uint32_t,int32_t,int32_t,uint32_t,uint32_t){assert(false);}
static const struct zwp_linux_buffer_params_v1_interface params_impl{params_destroy,add,create,create_immed};
static void destroy_factory(wl_client*,wl_resource* r){wl_resource_destroy(r);}
static void create_params(wl_client* c,wl_resource* factory,uint32_t id){
    auto& h=*static_cast<Host*>(wl_resource_get_user_data(factory));
    assert(!h.params);
    h.params=wl_resource_create(c,&zwp_linux_buffer_params_v1_interface,4,id);assert(h.params);
    wl_resource_set_implementation(h.params,&params_impl,&h,params_free);
}
static void no_default(wl_client*,wl_resource*,uint32_t){assert(false);}
static void no_surface(wl_client*,wl_resource*,uint32_t,wl_resource*){assert(false);}
static const struct zwp_linux_dmabuf_v1_interface factory_impl{destroy_factory,create_params,no_default,no_surface};
static void bind(wl_client* c,void* data,uint32_t,uint32_t id){
    auto* r=wl_resource_create(c,&zwp_linux_dmabuf_v1_interface,4,id);assert(r);
    wl_resource_set_implementation(r,&factory_impl,data,nullptr);
}
static void global(void* p,wl_registry* reg,uint32_t name,const char* iface,uint32_t){
    if(!std::strcmp(iface,"zwp_linux_dmabuf_v1"))
        *static_cast<zwp_linux_dmabuf_v1**>(p)=static_cast<zwp_linux_dmabuf_v1*>(wl_registry_bind(reg,name,&zwp_linux_dmabuf_v1_interface,4));
}
static void removed(void*,wl_registry*,uint32_t){}
static const wl_registry_listener globals{global,removed};
static void released(void*,wl_buffer*){assert(false);} // No attachment in this fixture.
static const wl_buffer_listener listener{released};
struct Fixture {
    Host host;
    wl_display* server=nullptr,*display=nullptr;
    wl_client* server_client=nullptr;
    wl_registry* registry=nullptr;
    zwp_linux_dmabuf_v1* factory=nullptr;
    Fixture(){
        int fds[2];assert(socketpair(AF_UNIX,SOCK_STREAM,0,fds)==0);
        server=wl_display_create();assert(server);
        assert(wl_global_create(server,&zwp_linux_dmabuf_v1_interface,4,&host,bind));
        server_client=wl_client_create(server,fds[0]);assert(server_client);
        display=wl_display_connect_to_fd(fds[1]);assert(display);
        registry=wl_display_get_registry(display);assert(registry);
        assert(wl_registry_add_listener(registry,&globals,&factory)==0);
        exchange();receive();assert(factory);
    }
    void exchange(){
        assert(wl_display_flush(display)>=0);
        assert(wl_event_loop_dispatch(wl_display_get_event_loop(server),0)>=0);
        wl_display_flush_clients(server);
    }
    void receive(){
        assert(wl_display_prepare_read(display)==0);
        assert(wl_display_read_events(display)==0);
        assert(wl_display_dispatch_pending(display)>=0);
    }
    void reply(bool success){
        assert(host.params);
        if(success){
            auto* buffer=wl_resource_create(server_client,&wl_buffer_interface,1,0);assert(buffer);
            wl_resource_set_implementation(buffer,&buffer_impl,&host,free_buffer);
            zwp_linux_buffer_params_v1_send_created(host.params,buffer);
        }else zwp_linux_buffer_params_v1_send_failed(host.params);
        wl_display_flush_clients(server);
    }
    void disconnect(){
        // Locally owned client disconnect is actual terminal, not a timeout.
        if(factory) wl_proxy_destroy(reinterpret_cast<wl_proxy*>(factory));
        if(registry) wl_proxy_destroy(reinterpret_cast<wl_proxy*>(registry));
        wl_display_disconnect(display);display=nullptr;factory=nullptr;registry=nullptr;
    }
    ~Fixture(){
        if(display){zwp_linux_dmabuf_v1_destroy(factory);wl_registry_destroy(registry);exchange();factory=nullptr;registry=nullptr;disconnect();}
        wl_display_destroy_clients(server);wl_display_destroy(server);
    }
};
static int pixel_fd(){
    int fd=memfd_create("neutral-dmabuf-wire-fixture",MFD_CLOEXEC);
    assert(fd>=0&&ftruncate(fd,64)==0&&pwrite(fd,"X",1,0)==1);return fd;
}
using State=AsyncDmabufImport::State;
using namespace std::chrono_literals;
}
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
