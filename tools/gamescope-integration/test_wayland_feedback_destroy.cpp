// No host desktop/compositor: real libwayland client/server over socketpair.
#include "present_identity.hpp"
#include <wayland-client.h>
#include <wayland-server.h>
#include "presentation-time-client.h"
#include "presentation-time-server.h"
#include <sys/socket.h>
#include <cassert>
#include <cstring>
#include <vector>
using allyfg::gamescope_integration::FeedbackOwners;
struct Server { std::vector<wl_resource*> feedback; };
struct Client {
    wl_compositor* compositor=nullptr;
    wp_presentation* presentation=nullptr;
    FeedbackOwners<struct wp_presentation_feedback> owners;
    int done=0;
};
static void create_surface(wl_client* c, wl_resource*, uint32_t id){
    assert(wl_resource_create(c,&wl_surface_interface,1,id));
}
static void create_region(wl_client*,wl_resource*,uint32_t){assert(false);}
static const struct wl_compositor_interface compositor_impl{create_surface,create_region};
static void bind_compositor(wl_client* c,void*,uint32_t,uint32_t id){
    auto* r=wl_resource_create(c,&wl_compositor_interface,1,id);assert(r);
    wl_resource_set_implementation(r,&compositor_impl,nullptr,nullptr);
}
static void destroy_presentation(wl_client*,wl_resource* r){wl_resource_destroy(r);}
static void feedback(wl_client* c,wl_resource* r,wl_resource*,uint32_t id){
    auto* f=wl_resource_create(c,&wp_presentation_feedback_interface,1,id);assert(f);
    static_cast<Server*>(wl_resource_get_user_data(r))->feedback.push_back(f);
}
static const struct wp_presentation_interface presentation_impl{destroy_presentation,feedback};
static void bind_presentation(wl_client* c,void* data,uint32_t,uint32_t id){
    auto* r=wl_resource_create(c,&wp_presentation_interface,1,id);assert(r);
    wl_resource_set_implementation(r,&presentation_impl,data,nullptr);
    wp_presentation_send_clock_id(r,1);
}
static void registry_global(void* d,wl_registry* reg,uint32_t name,const char* iface,uint32_t){
    auto& client=*static_cast<Client*>(d);
    if(!std::strcmp(iface,"wl_compositor"))client.compositor=static_cast<wl_compositor*>(wl_registry_bind(reg,name,&wl_compositor_interface,1));
    if(!std::strcmp(iface,"wp_presentation"))client.presentation=static_cast<wp_presentation*>(wl_registry_bind(reg,name,&wp_presentation_interface,1));
}
static void registry_remove(void*,wl_registry*,uint32_t){}
static const wl_registry_listener registry_listener{registry_global,registry_remove};
static void clock_id(void*,wp_presentation*,uint32_t clock){assert(clock==1);}
static const wp_presentation_listener clock_listener{clock_id};
static void sync_output(void*,struct wp_presentation_feedback*,wl_output*){}
static void done(void* d,struct wp_presentation_feedback* f){
    auto& client=*static_cast<Client*>(d);assert(client.owners.remove(f));++client.done;
    wp_presentation_feedback_destroy(f);
}
static void presented(void* d,struct wp_presentation_feedback* f,uint32_t,uint32_t,uint32_t,uint32_t,uint32_t,uint32_t,uint32_t){done(d,f);}
static const wp_presentation_feedback_listener listener{sync_output,presented,done};
static void exchange(wl_display* client,wl_display* server){
    assert(wl_display_flush(client)>=0);
    assert(wl_event_loop_dispatch(wl_display_get_event_loop(server),0)>=0);
    wl_display_flush_clients(server);
}
static void read_events(wl_display* client){assert(wl_display_prepare_read(client)==0);assert(wl_display_read_events(client)==0);}
int main(){
    int fds[2];assert(socketpair(AF_UNIX,SOCK_STREAM,0,fds)==0);
    auto* server=wl_display_create();assert(server);
    Server state;
    assert(wl_global_create(server,&wl_compositor_interface,1,nullptr,bind_compositor));
    assert(wl_global_create(server,&wp_presentation_interface,1,&state,bind_presentation));
    assert(wl_client_create(server,fds[0]));
    auto* display=wl_display_connect_to_fd(fds[1]);assert(display);
    Client client;
    auto* registry=wl_display_get_registry(display);assert(registry);
    assert(wl_registry_add_listener(registry,&registry_listener,&client)==0);
    exchange(display,server);read_events(display);assert(wl_display_dispatch_pending(display)>=0);
    assert(client.compositor&&client.presentation);
    assert(wp_presentation_add_listener(client.presentation,&clock_listener,&client)==0);
    auto* surface=wl_compositor_create_surface(client.compositor);assert(surface);
    auto start=[&]{auto* f=wp_presentation_feedback(client.presentation,surface);assert(f);assert(client.owners.add(f));assert(wp_presentation_feedback_add_listener(f,&listener,&client)==0);return f;};
    auto* first=start();start();
    exchange(display,server);assert(state.feedback.size()==2);
    wp_presentation_feedback_send_discarded(state.feedback[0]);wl_resource_destroy(state.feedback[0]);
    wp_presentation_feedback_send_presented(state.feedback[1],0,1,2,3,4,5,0);wl_resource_destroy(state.feedback[1]);
    wl_display_flush_clients(server);read_events(display); // Both terminal events queued.
    assert(client.owners.remove(first));wp_presentation_feedback_destroy(first);
    assert(wl_display_dispatch_pending(display)>=0);assert(client.done==1);
    start();start();exchange(display,server);assert(state.feedback.size()==4);
    // Teardown before server generates terminal events: no callback to dead owner.
    client.owners.destroy_all([](auto* f){wp_presentation_feedback_destroy(f);});
    wp_presentation_feedback_send_discarded(state.feedback[2]);wl_resource_destroy(state.feedback[2]);
    wp_presentation_feedback_send_presented(state.feedback[3],0,1,2,3,4,5,0);wl_resource_destroy(state.feedback[3]);
    wl_display_flush_clients(server);read_events(display);
    assert(wl_display_dispatch_pending(display)>=0);assert(client.done==1);
    wl_display_disconnect(display);wl_display_destroy_clients(server);wl_display_destroy(server);
}
