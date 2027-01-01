// Real libwayland client/server over a private socketpair, no desktop/GPU.
// A fake host controls when each actual wl_buffer.release is delivered.
#include "generated_output_pool.hpp"
#include <wayland-client.h>
#include <wayland-server.h>
#include <sys/socket.h>
#include <sys/mman.h>
#include <unistd.h>
#include <cassert>
#include <cstring>
#include <memory>
#include <vector>
using allyfg::gamescope_integration::GeneratedOutputPool;
namespace {
struct Texture{};
using Pool=GeneratedOutputPool<std::unique_ptr<Texture>>;
struct Host {wl_resource* pending=nullptr;std::vector<wl_resource*> committed;};
static void attach(wl_client*,wl_resource* surface,wl_resource* buffer,int32_t,int32_t){
    auto& host=*static_cast<Host*>(wl_resource_get_user_data(surface));
    assert(buffer&&wl_shm_buffer_get(buffer));host.pending=buffer;
}
static void commit(wl_client*,wl_resource* surface){
    auto& host=*static_cast<Host*>(wl_resource_get_user_data(surface));
    assert(host.pending);host.committed.push_back(host.pending);host.pending=nullptr;
}
static void destroy_surface(wl_client*,wl_resource* surface){wl_resource_destroy(surface);}
static const struct wl_surface_interface surface_impl=[] {
    struct wl_surface_interface i{};i.destroy=destroy_surface;i.attach=attach;i.commit=commit;return i;
}();
static void create_surface(wl_client* c,wl_resource* compositor,uint32_t id){
    auto* r=wl_resource_create(c,&wl_surface_interface,1,id);assert(r);
    wl_resource_set_implementation(r,&surface_impl,wl_resource_get_user_data(compositor),nullptr);
}
static void create_region(wl_client*,wl_resource*,uint32_t){assert(false);}
static const struct wl_compositor_interface compositor_impl{create_surface,create_region};
static void bind_compositor(wl_client* c,void* data,uint32_t,uint32_t id){
    auto* r=wl_resource_create(c,&wl_compositor_interface,1,id);assert(r);
    wl_resource_set_implementation(r,&compositor_impl,data,nullptr);
}
struct Globals {wl_compositor* compositor=nullptr;wl_shm* shm=nullptr;};
static void global(void* p,wl_registry* reg,uint32_t name,const char* iface,uint32_t){
    auto& g=*static_cast<Globals*>(p);
    if(!std::strcmp(iface,"wl_compositor"))g.compositor=static_cast<wl_compositor*>(wl_registry_bind(reg,name,&wl_compositor_interface,1));
    if(!std::strcmp(iface,"wl_shm"))g.shm=static_cast<wl_shm*>(wl_registry_bind(reg,name,&wl_shm_interface,1));
}
static void global_remove(void*,wl_registry*,uint32_t){}
static const wl_registry_listener registry_listener{global,global_remove};
static void shm_format(void*,wl_shm*,uint32_t){}
static const wl_shm_listener shm_listener{shm_format};
struct ReleaseOwner {Pool* pool;std::optional<Pool::HostAttachment> outstanding;unsigned releases=0;};
static void released(void* data,wl_buffer* buffer){
    auto& context=*static_cast<ReleaseOwner*>(data);assert(context.pool&&context.outstanding);
    // Real listener carries the one exact attachment token (not a guessed
    // generation read from current focus or presentation feedback).
    assert(context.pool->host_buffer_released(*context.outstanding,buffer,22));
    context.outstanding.reset();++context.releases;
}
static const wl_buffer_listener buffer_listener{released};
static void exchange(wl_display* client,wl_display* server){
    assert(wl_display_flush(client)>=0);assert(wl_event_loop_dispatch(wl_display_get_event_loop(server),0)>=0);
    wl_display_flush_clients(server);
}
static void read_events(wl_display* client){assert(wl_display_prepare_read(client)==0);assert(wl_display_read_events(client)==0);}
}
int main(){
    int fds[2];assert(socketpair(AF_UNIX,SOCK_STREAM,0,fds)==0);
    auto* server=wl_display_create();assert(server);
    Host host;assert(wl_global_create(server,&wl_compositor_interface,1,&host,bind_compositor));
    assert(wl_display_init_shm(server)==0);assert(wl_client_create(server,fds[0]));
    auto* display=wl_display_connect_to_fd(fds[1]);assert(display);
    Globals g;auto* registry=wl_display_get_registry(display);assert(registry);
    assert(wl_registry_add_listener(registry,&registry_listener,&g)==0);
    exchange(display,server);read_events(display);assert(wl_display_dispatch_pending(display)>=0);
    assert(g.compositor&&g.shm);assert(wl_shm_add_listener(g.shm,&shm_listener,nullptr)==0);
    auto* surface=wl_compositor_create_surface(g.compositor);assert(surface);
    int fd=memfd_create("neutral-generated-output-test",MFD_CLOEXEC);assert(fd>=0&&ftruncate(fd,128)==0);
    auto* shm_pool=wl_shm_create_pool(g.shm,fd,128);assert(shm_pool);close(fd);
    auto* a=wl_shm_pool_create_buffer(shm_pool,0,4,4,16,WL_SHM_FORMAT_ARGB8888);
    auto* b=wl_shm_pool_create_buffer(shm_pool,64,4,4,16,WL_SHM_FORMAT_ARGB8888);assert(a&&b);
    Pool pool;std::array<Pool::Registration,2> resources{{{std::make_unique<Texture>(),a,4,4},{std::make_unique<Texture>(),b,4,4}}};
    assert(pool.initialize(std::move(resources),11,22,1,[](Texture*) noexcept {return true;}));
    ReleaseOwner owner_a{&pool,{},0},owner_b{&pool,{},0};
    assert(wl_buffer_add_listener(a,&buffer_listener,&owner_a)==0&&wl_buffer_add_listener(b,&buffer_listener,&owner_b)==0);
    auto submit=[&](Pool::Pair pair,uint64_t seq){auto t=pool.reserve(pair);assert(t&&pool.begin_recording(*t));
        assert(pool.gpu_submitted(*t,11,seq)&&pool.retire_gpu_after_reset(11,seq));return *t;};
    auto send=[&](Pool::Ticket t,ReleaseOwner& owner,wl_buffer* buffer){
        assert(!owner.outstanding);owner.outstanding=pool.arm_host_attachment(t);assert(owner.outstanding&&owner.outstanding->buffer==buffer);
        wl_surface_attach(surface,buffer,0,0);wl_surface_commit(surface);assert(pool.host_committed(*owner.outstanding));
        exchange(display,server);
    };
    auto one=submit({1,1,2},1);send(one,owner_a,a);assert(host.committed.size()==1);
    // Host has read the actual attach+commit but has not released. An observed
    // GPU sequence or a different candidate is not host buffer retirement.
    auto two=submit({1,2,3},2);assert(!pool.arm_host_attachment(two)&&!pool.reserve({1,3,4}));
    auto old=*owner_a.outstanding;wl_buffer_send_release(host.committed[0]);wl_display_flush_clients(server);
    read_events(display); // Queued event is not a dispatched release yet.
    assert(pool.state(one.slot)==Pool::State::HostOutstanding&&!pool.arm_host_attachment(two));
    assert(wl_display_dispatch_pending(display)>=0);assert(owner_a.releases==1&&pool.state(one.slot)==Pool::State::Free);
    send(two,owner_b,b);assert(host.committed.size()==2);
    wl_buffer_send_release(host.committed[1]);wl_display_flush_clients(server);read_events(display);assert(wl_display_dispatch_pending(display)>=0);
    assert(owner_b.releases==1&&pool.all_retired());
    auto three=submit({1,3,4},3);send(three,owner_a,a);assert(host.committed.size()==3&&host.committed[2]==host.committed[0]);
    assert(!pool.host_buffer_released(old,a,22)&&pool.state(three.slot)==Pool::State::HostOutstanding);
    pool.stop_accepting();assert(!pool.all_retired());
    wl_buffer_send_release(host.committed[2]);wl_display_flush_clients(server);read_events(display);assert(wl_display_dispatch_pending(display)>=0);
    assert(owner_a.releases==2&&pool.all_retired());
    owner_a.pool=owner_b.pool=nullptr;
    wl_buffer_destroy(a);wl_buffer_destroy(b);wl_shm_pool_destroy(shm_pool);wl_surface_destroy(surface);
    wl_shm_destroy(g.shm);wl_compositor_destroy(g.compositor);wl_registry_destroy(registry);
    wl_display_disconnect(display);wl_display_destroy_clients(server);wl_display_destroy(server);
}
