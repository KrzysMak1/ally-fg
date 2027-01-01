#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <wayland-client.h>
#include <wayland-server.h>
#include "fifo-client.h"
#include "fifo-server.h"
#include "commit-timing-client.h"
#include "commit-timing-server.h"
#include "presentation-time-client.h"
#include "presentation-time-server.h"

struct Commit { struct wl_resource *buffer,*feedback; uint64_t ns; int set,wait; };
struct Host { struct wl_resource *surface; struct Commit pending,commits[2]; unsigned count; };
static void destroy(struct wl_client *c,struct wl_resource *r){(void)c;wl_resource_destroy(r);}
static void attach(struct wl_client *c,struct wl_resource *r,struct wl_resource *b,int32_t x,int32_t y){
    (void)c;assert(!x&&!y&&b);struct Host *h=wl_resource_get_user_data(r);assert(!h->pending.buffer);h->pending.buffer=b;
}
static void commit(struct wl_client *c,struct wl_resource *r){
    (void)c;struct Host *h=wl_resource_get_user_data(r);assert(h->count<2&&h->pending.buffer&&h->pending.feedback&&h->pending.ns);
    h->commits[h->count++]=h->pending;memset(&h->pending,0,sizeof(h->pending));
}
static const struct wl_surface_interface surface_impl={.destroy=destroy,.attach=attach,.commit=commit};
static void surface(struct wl_client *c,struct wl_resource *r,uint32_t id){
    struct Host *h=wl_resource_get_user_data(r);assert(!h->surface);h->surface=wl_resource_create(c,&wl_surface_interface,1,id);assert(h->surface);
    wl_resource_set_implementation(h->surface,&surface_impl,h,NULL);
}
static const struct wl_compositor_interface comp_impl={.create_surface=surface};
static void set_barrier(struct wl_client *c,struct wl_resource *r){(void)c;struct Host *h=wl_resource_get_user_data(r);assert(!h->pending.set);h->pending.set=1;}
static void wait_barrier(struct wl_client *c,struct wl_resource *r){(void)c;struct Host *h=wl_resource_get_user_data(r);assert(!h->pending.wait);h->pending.wait=1;}
static const struct wp_fifo_v1_interface fifo_impl={.set_barrier=set_barrier,.wait_barrier=wait_barrier,.destroy=destroy};
static void get_fifo(struct wl_client *c,struct wl_resource *r,uint32_t id,struct wl_resource *s){
    struct Host *h=wl_resource_get_user_data(r);assert(s==h->surface);struct wl_resource *f=wl_resource_create(c,&wp_fifo_v1_interface,1,id);assert(f);wl_resource_set_implementation(f,&fifo_impl,h,NULL);
}
static const struct wp_fifo_manager_v1_interface fifo_manager_impl={.destroy=destroy,.get_fifo=get_fifo};
static void timestamp(struct wl_client *c,struct wl_resource *r,uint32_t hi,uint32_t lo,uint32_t ns){
    (void)c;struct Host *h=wl_resource_get_user_data(r);assert(!h->pending.ns&&!hi&&ns<1000000000);h->pending.ns=(uint64_t)lo*1000000000+ns;
}
static const struct wp_commit_timer_v1_interface timer_impl={.set_timestamp=timestamp,.destroy=destroy};
static void get_timer(struct wl_client *c,struct wl_resource *r,uint32_t id,struct wl_resource *s){
    struct Host *h=wl_resource_get_user_data(r);assert(s==h->surface);struct wl_resource *f=wl_resource_create(c,&wp_commit_timer_v1_interface,1,id);assert(f);wl_resource_set_implementation(f,&timer_impl,h,NULL);
}
static const struct wp_commit_timing_manager_v1_interface timer_manager_impl={.destroy=destroy,.get_timer=get_timer};
static void feedback(struct wl_client *c,struct wl_resource *r,struct wl_resource *s,uint32_t id){
    struct Host *h=wl_resource_get_user_data(r);assert(s==h->surface&&!h->pending.feedback);h->pending.feedback=wl_resource_create(c,&wp_presentation_feedback_interface,1,id);assert(h->pending.feedback);
}
static const struct wp_presentation_interface pres_impl={.destroy=destroy,.feedback=feedback};
#define BIND(name,iface,impl) static void name(struct wl_client *c,void *data,uint32_t ver,uint32_t id){assert(ver==1);struct wl_resource *r=wl_resource_create(c,&iface,1,id);assert(r);wl_resource_set_implementation(r,&impl,data,NULL);}
BIND(bind_comp,wl_compositor_interface,comp_impl)
BIND(bind_fifo,wp_fifo_manager_v1_interface,fifo_manager_impl)
BIND(bind_timer,wp_commit_timing_manager_v1_interface,timer_manager_impl)
static void bind_pres(struct wl_client *c,void *data,uint32_t ver,uint32_t id){assert(ver==1);struct wl_resource *r=wl_resource_create(c,&wp_presentation_interface,1,id);assert(r);wl_resource_set_implementation(r,&pres_impl,data,NULL);wp_presentation_send_clock_id(r,CLOCK_MONOTONIC);}
struct Client {struct wl_compositor *comp;struct wl_shm *shm;struct wp_fifo_manager_v1 *fifo;struct wp_commit_timing_manager_v1 *timer;struct wp_presentation *pres;int clock_seen;};
static void clock_id(void *d,struct wp_presentation *p,uint32_t id){struct Client *c=d;assert(p==c->pres&&id==CLOCK_MONOTONIC);c->clock_seen++;}
static const struct wp_presentation_listener pres_listener={.clock_id=clock_id};
static void format(void*d,struct wl_shm*s,uint32_t f){(void)d;(void)s;(void)f;}
static const struct wl_shm_listener shm_listener={.format=format};
static void global(void *d,struct wl_registry *r,uint32_t id,const char *name,uint32_t ver){
    struct Client *c=d;assert(ver>=1);
    if(!strcmp(name,"wl_compositor"))c->comp=wl_registry_bind(r,id,&wl_compositor_interface,1);
    if(!strcmp(name,"wl_shm")){c->shm=wl_registry_bind(r,id,&wl_shm_interface,1);assert(!wl_shm_add_listener(c->shm,&shm_listener,c));}
    if(!strcmp(name,"wp_fifo_manager_v1"))c->fifo=wl_registry_bind(r,id,&wp_fifo_manager_v1_interface,1);
    if(!strcmp(name,"wp_commit_timing_manager_v1"))c->timer=wl_registry_bind(r,id,&wp_commit_timing_manager_v1_interface,1);
    if(!strcmp(name,"wp_presentation")){c->pres=wl_registry_bind(r,id,&wp_presentation_interface,1);assert(!wp_presentation_add_listener(c->pres,&pres_listener,c));}
}
static void removed(void*d,struct wl_registry*r,uint32_t id){(void)d;(void)r;(void)id;assert(0);}
static const struct wl_registry_listener reg_listener={.global=global,.global_remove=removed};
struct Result {struct wp_presentation_feedback *proxy;struct wl_buffer *buffer;unsigned terminal,release;uint64_t ns,seq;};
static void sync_output(void*d,struct wp_presentation_feedback*f,struct wl_output*o){(void)d;(void)f;(void)o;assert(0);}
static void presented(void*d,struct wp_presentation_feedback*f,uint32_t hi,uint32_t lo,uint32_t ns,uint32_t refresh,uint32_t seqhi,uint32_t seqlo,uint32_t flags){
    (void)refresh;(void)flags;struct Result*r=d;assert(f==r->proxy&&!r->terminal&&!hi&&!seqhi);r->terminal=1;r->ns=(uint64_t)lo*1000000000+ns;r->seq=seqlo;wp_presentation_feedback_destroy(f);r->proxy=NULL;
}
static void discarded(void*d,struct wp_presentation_feedback*f){struct Result*r=d;assert(f==r->proxy&&!r->terminal);r->terminal=2;wp_presentation_feedback_destroy(f);r->proxy=NULL;}
static const struct wp_presentation_feedback_listener feedback_listener={.sync_output=sync_output,.presented=presented,.discarded=discarded};
static void release(void*d,struct wl_buffer*b){struct Result*r=d;assert(b==r->buffer&&!r->release);r->release=1;}
static const struct wl_buffer_listener buffer_listener={.release=release};
static void send_requests(struct wl_display*c,struct wl_display*s){assert(wl_display_flush(c)>=0);assert(wl_event_loop_dispatch(wl_display_get_event_loop(s),0)>=0);wl_display_flush_clients(s);}
static void receive(struct wl_display*c){assert(!wl_display_prepare_read(c));assert(!wl_display_read_events(c));assert(wl_display_dispatch_pending(c)>=0);}
static void run(int discard_m){
    int fd[2];assert(!socketpair(AF_UNIX,SOCK_STREAM,0,fd));struct wl_display *s=wl_display_create(),*c=wl_display_connect_to_fd(fd[1]);assert(s&&c);
    struct Host host={0};struct Client client={0};assert(wl_client_create(s,fd[0]));assert(!wl_display_init_shm(s));
    assert(wl_global_create(s,&wl_compositor_interface,1,&host,bind_comp));assert(wl_global_create(s,&wp_fifo_manager_v1_interface,1,&host,bind_fifo));assert(wl_global_create(s,&wp_commit_timing_manager_v1_interface,1,&host,bind_timer));assert(wl_global_create(s,&wp_presentation_interface,1,&host,bind_pres));
    struct wl_registry *reg=wl_display_get_registry(c);assert(!wl_registry_add_listener(reg,&reg_listener,&client));send_requests(c,s);receive(c);
    assert(client.comp&&client.shm&&client.fifo&&client.timer&&client.pres);send_requests(c,s);receive(c);assert(client.clock_seen==1);
    struct wl_surface *surf=wl_compositor_create_surface(client.comp);struct wp_fifo_v1 *fifo=wp_fifo_manager_v1_get_fifo(client.fifo,surf);struct wp_commit_timer_v1 *timer=wp_commit_timing_manager_v1_get_timer(client.timer,surf);
    int mem=memfd_create("neutral-wire",MFD_CLOEXEC);assert(mem>=0&&!ftruncate(mem,8));struct wl_shm_pool *pool=wl_shm_create_pool(client.shm,mem,8);close(mem);
    struct Result res[2]={0};for(unsigned i=0;i<2;++i){res[i].buffer=wl_shm_pool_create_buffer(pool,i*4,1,1,4,WL_SHM_FORMAT_ARGB8888);assert(res[i].buffer&&!wl_buffer_add_listener(res[i].buffer,&buffer_listener,&res[i]));}
    wl_shm_pool_destroy(pool);
    for(unsigned i=0;i<2;++i){assert(!res[i].terminal);wl_surface_attach(surf,res[i].buffer,0,0);res[i].proxy=wp_presentation_feedback(client.pres,surf);assert(res[i].proxy&&!wp_presentation_feedback_add_listener(res[i].proxy,&feedback_listener,&res[i]));wp_commit_timer_v1_set_timestamp(timer,0,1,(i+1)*100);if(i==0)wp_fifo_v1_set_barrier(fifo);else wp_fifo_v1_wait_barrier(fifo);wl_surface_commit(surf);}
    send_requests(c,s);assert(host.count==2&&host.commits[0].buffer!=host.commits[1].buffer&&host.commits[0].feedback!=host.commits[1].feedback);assert(host.commits[0].set&&!host.commits[0].wait&&!host.commits[1].set&&host.commits[1].wait);assert(host.commits[0].ns==1000000100&&host.commits[1].ns==1000000200);assert(!res[0].terminal&&!res[1].terminal);
    // Fake host may discard M despite FIFO+timer; success events are observations, not reservation.
    if(discard_m)wp_presentation_feedback_send_discarded(host.commits[0].feedback);else wp_presentation_feedback_send_presented(host.commits[0].feedback,0,1,150,100,0,10,WP_PRESENTATION_FEEDBACK_KIND_VSYNC);
    wl_resource_destroy(host.commits[0].feedback);wl_display_flush_clients(s);receive(c);assert(res[0].terminal==(discard_m?2u:1u)&&!res[1].terminal&&!res[0].release);
    wp_presentation_feedback_send_presented(host.commits[1].feedback,0,1,250,100,0,11,WP_PRESENTATION_FEEDBACK_KIND_VSYNC);wl_resource_destroy(host.commits[1].feedback);wl_display_flush_clients(s);receive(c);assert(res[1].terminal==1&&res[1].ns==1000000250&&res[1].seq==11&&!res[1].release);if(!discard_m)assert(res[0].ns==1000000150&&res[0].seq==10);
    for(unsigned i=0;i<2;++i){wl_buffer_send_release(host.commits[i].buffer);}
    wl_display_flush_clients(s);receive(c);for(unsigned i=0;i<2;++i){assert(res[i].release);wl_buffer_destroy(res[i].buffer);}
    wp_commit_timer_v1_destroy(timer);wp_fifo_v1_destroy(fifo);wl_surface_destroy(surf);wp_commit_timing_manager_v1_destroy(client.timer);wp_fifo_manager_v1_destroy(client.fifo);wp_presentation_destroy(client.pres);wl_shm_destroy(client.shm);wl_compositor_destroy(client.comp);wl_registry_destroy(reg);send_requests(c,s);wl_display_disconnect(c);wl_display_destroy_clients(s);wl_display_destroy(s);
}
int main(void){run(0);run(1);return 0;}
