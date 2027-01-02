/* Private neutral xwayland-shell-v1 wire, no Xserver or actual window. */
#define _GNU_SOURCE
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <errno.h>
#include <poll.h>
#include <sys/socket.h>
#include <wayland-client.h>
#include <wayland-server.h>
#include "xwayland-shell-client.h"
#include "xwayland-shell-server.h"

struct Surface {
    struct Host *host;
    struct wl_resource *surface, *role;
    uint64_t pending, committed;
    bool assigned, live;
};
struct Host {
    struct wl_client *trusted;
    struct wl_global *shell;
    struct Surface slots[4];
    unsigned count;
    uint64_t last_serial;
};
static void destroy(struct wl_client *c,struct wl_resource *r){(void)c;wl_resource_destroy(r);}
static void surface_gone(struct wl_resource *r){
    struct Surface *s=wl_resource_get_user_data(r);
    assert(s->surface==r);s->surface=NULL;s->live=false;s->pending=0;s->committed=0;
}
static void role_gone(struct wl_resource *r){
    struct Surface *s=wl_resource_get_user_data(r);
    assert(s->role==r);s->role=NULL;s->pending=0; /* committed association survives role destruction */
}
static void commit(struct wl_client *c,struct wl_resource *r){
    (void)c;struct Surface *s=wl_resource_get_user_data(r);
    assert(s->live&&s->surface==r);
    if(s->pending){assert(!s->committed);s->committed=s->pending;s->pending=0;}
}
static const struct wl_surface_interface surface_impl={.destroy=destroy,.commit=commit};
static void surface(struct wl_client *c,struct wl_resource *r,uint32_t id){
    struct Host *h=wl_resource_get_user_data(r);assert(h->count<4);
    struct Surface *s=&h->slots[h->count++];s->host=h;s->live=true;
    s->surface=wl_resource_create(c,&wl_surface_interface,1,id);assert(s->surface);
    wl_resource_set_implementation(s->surface,&surface_impl,s,surface_gone);
}
static const struct wl_compositor_interface comp_impl={.create_surface=surface};
static void bind_comp(struct wl_client *c,void *data,uint32_t ver,uint32_t id){
    assert(ver==1);struct wl_resource *r=wl_resource_create(c,&wl_compositor_interface,1,id);assert(r);
    wl_resource_set_implementation(r,&comp_impl,data,NULL);
}
static void set_serial(struct wl_client *c,struct wl_resource *r,uint32_t lo,uint32_t hi){
    struct Surface *s=wl_resource_get_user_data(r);uint64_t serial=((uint64_t)hi<<32)|lo;
    assert(c==s->host->trusted);
    if(!s->live||s->pending||s->committed){
        wl_resource_post_error(r,XWAYLAND_SURFACE_V1_ERROR_ALREADY_ASSOCIATED,"neutral association already set");return;
    }
    if(!serial||serial<=s->host->last_serial){
        wl_resource_post_error(r,XWAYLAND_SURFACE_V1_ERROR_INVALID_SERIAL,"neutral serial invalid");return;
    }
    s->host->last_serial=serial;s->pending=serial;
}
static const struct xwayland_surface_v1_interface role_impl={.set_serial=set_serial,.destroy=destroy};
static void get_role(struct wl_client *c,struct wl_resource *r,uint32_t id,struct wl_resource *surf){
    struct Host *h=wl_resource_get_user_data(r);
    assert(c==h->trusted);
    if(!wl_resource_instance_of(surf,&wl_surface_interface,&surface_impl)||wl_resource_get_client(surf)!=c){
        wl_resource_post_error(r,XWAYLAND_SHELL_V1_ERROR_ROLE,"neutral invalid surface");return;
    }
    struct Surface *s=wl_resource_get_user_data(surf);
    if(!s->live||s->assigned){
        wl_resource_post_error(r,XWAYLAND_SHELL_V1_ERROR_ROLE,"neutral role already assigned");return;
    }
    s->assigned=true;s->role=wl_resource_create(c,&xwayland_surface_v1_interface,1,id);assert(s->role);
    wl_resource_set_implementation(s->role,&role_impl,s,role_gone);
}
static const struct xwayland_shell_v1_interface shell_impl={.destroy=destroy,.get_xwayland_surface=get_role};
static void bind_shell(struct wl_client *c,void *data,uint32_t ver,uint32_t id){
    struct Host *h=data;assert(ver==1);
    struct wl_resource *r=wl_resource_create(c,&xwayland_shell_v1_interface,1,id);assert(r);
    if(c!=h->trusted){wl_resource_post_error(r,WL_DISPLAY_ERROR_INVALID_OBJECT,"neutral private shell");return;}
    wl_resource_set_implementation(r,&shell_impl,h,NULL);
}
static bool filter(const struct wl_client *client,const struct wl_global *global,void *data){
    struct Host *h=data;return global!=h->shell||client==h->trusted;
}
struct Client {struct wl_compositor *comp;struct xwayland_shell_v1 *shell;uint32_t shell_name;};
static void global(void *d,struct wl_registry *r,uint32_t id,const char *name,uint32_t ver){
    struct Client *c=d;assert(ver>=1);
    if(!strcmp(name,"wl_compositor"))c->comp=wl_registry_bind(r,id,&wl_compositor_interface,1);
    if(!strcmp(name,"xwayland_shell_v1")){c->shell_name=id;c->shell=wl_registry_bind(r,id,&xwayland_shell_v1_interface,1);}
}
static void removed(void*d,struct wl_registry*r,uint32_t id){(void)d;(void)r;(void)id;assert(0);}
static const struct wl_registry_listener reg_listener={.global=global,.global_remove=removed};
static void send_requests(struct wl_display*c,struct wl_display*s){
    assert(wl_display_flush(c)>=0);assert(wl_event_loop_dispatch(wl_display_get_event_loop(s),0)>=0);wl_display_flush_clients(s);
}
static int receive(struct wl_display*c){
    assert(!wl_display_prepare_read(c));
    struct pollfd p={.fd=wl_display_get_fd(c),.events=POLLIN};assert(poll(&p,1,1000)==1);
    if(wl_display_read_events(c)<0)return -1;
    return wl_display_dispatch_pending(c);
}
static void expect_error(struct wl_display*c,const struct wl_interface *expected,uint32_t code){
    assert(receive(c)<0&&wl_display_get_error(c)==EPROTO);
    const struct wl_interface *interface=NULL;uint32_t object=0;
    assert(wl_display_get_protocol_error(c,&interface,&object)==code&&interface==expected&&object!=0);
}
static struct wl_display *connect_peer(struct wl_display*s,struct wl_client **owner){
    int fd[2];assert(!socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,fd));
    *owner=wl_client_create(s,fd[0]);assert(*owner);
    struct wl_display*c=wl_display_connect_to_fd(fd[1]);assert(c);return c;
}
static void run(unsigned mode){
    struct wl_display*s=wl_display_create();assert(s);struct Host h={0};struct Client a={0},b={0};
    struct wl_display*c=connect_peer(s,&h.trusted);
    struct wl_client *foreign=NULL;struct wl_display*f=connect_peer(s,&foreign);assert(foreign!=h.trusted);
    assert(wl_global_create(s,&wl_compositor_interface,1,&h,bind_comp));
    h.shell=wl_global_create(s,&xwayland_shell_v1_interface,1,&h,bind_shell);assert(h.shell);
    wl_display_set_global_filter(s,filter,&h);
    struct wl_registry *ra=wl_display_get_registry(c),*rb=wl_display_get_registry(f);
    assert(!wl_registry_add_listener(ra,&reg_listener,&a)&&!wl_registry_add_listener(rb,&reg_listener,&b));
    send_requests(c,s);assert(receive(c)>=0);send_requests(f,s);assert(receive(f)>=0);
    assert(a.comp&&a.shell&&a.shell_name&&b.comp&&!b.shell&&!b.shell_name);
    send_requests(c,s);send_requests(f,s);
    if(mode==4){
        /* Exact hidden global name deliberately passed to foreign peer;
         * libwayland global filter or bind permission must reject it. */
        struct xwayland_shell_v1 *bad=wl_registry_bind(rb,a.shell_name,&xwayland_shell_v1_interface,1);assert(bad);
        send_requests(f,s);expect_error(f,&wl_registry_interface,WL_DISPLAY_ERROR_INVALID_OBJECT);wl_proxy_destroy((struct wl_proxy*)bad);
    }else{
        struct wl_surface *one=wl_compositor_create_surface(a.comp),*two=wl_compositor_create_surface(a.comp);
        struct xwayland_surface_v1 *r1=xwayland_shell_v1_get_xwayland_surface(a.shell,one);
        struct xwayland_surface_v1 *r2=xwayland_shell_v1_get_xwayland_surface(a.shell,two);
        if(mode==1){xwayland_surface_v1_set_serial(r1,0,0);send_requests(c,s);expect_error(c,&xwayland_surface_v1_interface,XWAYLAND_SURFACE_V1_ERROR_INVALID_SERIAL);}
        else if(mode==2){xwayland_surface_v1_set_serial(r1,7,1);xwayland_surface_v1_set_serial(r2,7,1);send_requests(c,s);expect_error(c,&xwayland_surface_v1_interface,XWAYLAND_SURFACE_V1_ERROR_INVALID_SERIAL);}
        else if(mode==3){struct xwayland_surface_v1 *bad=xwayland_shell_v1_get_xwayland_surface(a.shell,one);assert(bad);
            send_requests(c,s);expect_error(c,&xwayland_shell_v1_interface,XWAYLAND_SHELL_V1_ERROR_ROLE);wl_proxy_destroy((struct wl_proxy*)bad);}
        else{
            xwayland_surface_v1_set_serial(r1,7,1);xwayland_surface_v1_set_serial(r2,8,1);
            send_requests(c,s);assert(h.count==2&&!h.slots[0].committed&&!h.slots[1].committed);
            wl_surface_commit(two);send_requests(c,s);assert(h.slots[1].committed==UINT64_C(0x100000008)&&!h.slots[0].committed);
            wl_surface_commit(one);send_requests(c,s);assert(h.slots[0].committed==UINT64_C(0x100000007));
            xwayland_surface_v1_destroy(r1);r1=NULL;send_requests(c,s);
            assert(h.slots[0].committed==UINT64_C(0x100000007)&&h.slots[0].live);
            wl_surface_destroy(one);one=NULL;send_requests(c,s);assert(!h.slots[0].live&&!h.slots[0].committed);
            struct wl_surface *next=wl_compositor_create_surface(a.comp);
            struct xwayland_surface_v1 *r3=xwayland_shell_v1_get_xwayland_surface(a.shell,next);
            xwayland_surface_v1_set_serial(r3,7,1);send_requests(c,s);expect_error(c,&xwayland_surface_v1_interface,XWAYLAND_SURFACE_V1_ERROR_INVALID_SERIAL);
            wl_proxy_destroy((struct wl_proxy*)r3);wl_proxy_destroy((struct wl_proxy*)next);
        }
        if(r1)wl_proxy_destroy((struct wl_proxy*)r1);
        wl_proxy_destroy((struct wl_proxy*)r2);
        if(one)wl_proxy_destroy((struct wl_proxy*)one);
        wl_proxy_destroy((struct wl_proxy*)two);
    }
    wl_proxy_destroy((struct wl_proxy*)ra);wl_proxy_destroy((struct wl_proxy*)rb);
    wl_proxy_destroy((struct wl_proxy*)a.comp);wl_proxy_destroy((struct wl_proxy*)a.shell);wl_proxy_destroy((struct wl_proxy*)b.comp);
    wl_display_disconnect(c);wl_display_disconnect(f);wl_display_destroy_clients(s);wl_display_destroy(s);
}
int main(void){for(unsigned m=0;m<5;++m)run(m);return 0;}
