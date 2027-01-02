/* Inactive same-TU adapter AFTER the exact patched PLAN_ONLY server.c.
 * No stock startup, fork, exec, WM selection or compositor global. */
#ifndef ALLY_WLR_PRIVATE_PLAN_ONLY
#error "include only after the standalone private plan translation unit"
#endif
#include "private_wl_client_owner.h"
#include <stdatomic.h>
#include <stdint.h>
#include <time.h>
#include <poll.h>
#include <errno.h>

struct direct_plan {
    struct private_wl_owner wl;
    struct private_input input;
    struct private_plan *plan;
    struct wl_display *display;
    struct stat notification;
    uint64_t thread;
    pid_t pid;
    bool started, offered, bound, ready, terminal, uncertain;
#ifdef ALLY_DIRECT_PLAN_NEUTRAL_FIXTURE
    bool formatter_only; /* absent in the strict source adapter */
#endif
};

static atomic_uint_fast64_t direct_next_thread=ATOMIC_VAR_INIT(1);
static _Thread_local uint64_t direct_thread;
static uint64_t direct_token(void) {
    if(direct_thread)return direct_thread;
    uint_fast64_t n=atomic_load(&direct_next_thread);
    while(n&&n!=UINT64_MAX) {
        if(atomic_compare_exchange_weak(&direct_next_thread,&n,n+1)){direct_thread=n;break;}
    }
    return direct_thread;
}
static bool direct_owner(const struct direct_plan *p) {
    return p&&p->started&&p->pid==getpid()&&p->thread&&p->thread==direct_token();
}
static bool direct_revoke(struct direct_plan *p) {
    if(!direct_owner(p))return false;
    p->terminal=true;p->ready=false;
    if(p->plan&&!ally_private_plan_destroy(&p->plan))p->uncertain=true;
    if(p->wl.created&&!private_wl_revoke(&p->wl))p->uncertain=true;
    return !p->uncertain;
}
/* Caller passes exact six borrowed owner roles; only WAYLAND must be absent.
 * Never mutate or close the caller's original input. */
static bool direct_prepare_input(struct direct_plan *p,const struct private_input *in,
                                 struct wl_display *display,uint64_t epoch) {
    if(!p||p->started||!in||!display||!epoch||in->owner!=getpid()||
       in->spent||in->quarantined||in->display!=42||in->fd[WAYLAND]!=-1||
       in->expected[WAYLAND].st_dev||in->expected[WAYLAND].st_ino)return false;
    p->started=true;p->pid=getpid();p->thread=direct_token();p->display=display;
    if(!p->thread||!private_wl_prepare(&p->wl,display,epoch))goto fail;
    p->input=*in;p->input.fd[WAYLAND]=private_wl_peer(&p->wl);
    if(p->input.fd[WAYLAND]<3||fstat(p->input.fd[WAYLAND],&p->input.expected[WAYLAND]))goto fail;
    p->notification=p->input.expected[NOTIFY];
    return true;
fail:
    (void)direct_revoke(p);return false;
}
static bool direct_prepare(struct direct_plan *p,const struct private_input *in,
                           struct wl_display *display,uint64_t epoch) {
    if(!direct_prepare_input(p,in,display,epoch))return false;
    p->plan=ally_private_plan_create(&p->input);
    if(!p->plan){
        p->uncertain=p->input.quarantined;
        (void)direct_revoke(p);return false;
    }
    return true;
}
/* Revalidate immutable identity/flags and exact generated arguments. The
 * caller is trusted, serialized, and never modifies a returned plan view. */
static bool direct_plan_current(struct direct_plan *p) {
    if(!direct_owner(p)||p->terminal||!p->plan||!p->input.spent||p->input.quarantined||
       private_wl_peer(&p->wl)!=p->input.fd[WAYLAND])return false;
    struct private_plan *plan=p->plan;
#ifdef ALLY_DIRECT_PLAN_NEUTRAL_FIXTURE
    if(!p->formatter_only&&!pathname(&p->input,plan))return false;
#else
    if(!pathname(&p->input,plan))return false;
#endif
    for(int i=0;i<ROLES;++i) {
        struct stat source,held;
        if(fstat(p->input.fd[i],&source)||fstat(plan->fd[i],&held)||
           !same(&source,&p->input.expected[i])||!same(&held,&plan->held[i])||
           !same(&source,&held)||!plan_flags(p->input.fd[i],i)||!plan_flags(plan->fd[i],i)||
           p->input.fd[i]==plan->fd[i])return false;
    }
    struct private_plan expected={0};
    memcpy(expected.fd,plan->fd,sizeof(expected.fd));
    memcpy(expected.held,plan->held,sizeof(expected.held));
    if(!fill_arguments(&expected,42))return false;
    for(int i=0;i<14;++i)if(!plan->argv[i]||strcmp(plan->argv[i],expected.argv[i]))return false;
    return !plan->argv[14]&&!plan->argv[15]&&plan->envp[0]==plan->wayland&&
        !strcmp(plan->envp[0],expected.envp[0])&&!plan->envp[1];
}
/* One-shot borrowed view expires on bind or revoke. The separate trusted
 * direct launcher owns the process/pidfd and original six input FDs. */
static const struct private_plan *direct_offer(struct direct_plan *p) {
    if(!direct_owner(p)||p->offered||p->terminal)return NULL;
    p->offered=true;
    if(!direct_plan_current(p)){(void)direct_revoke(p);return NULL;}
    return p->plan;
}
static bool direct_bind(struct direct_plan *p,pid_t child,uint64_t birth,int pidfd) {
    if(!direct_owner(p)||!p->offered||p->bound||p->terminal)return false;
    if(!direct_plan_current(p))goto fail;
    int role=p->plan->fd[WAYLAND];
    if(!ally_private_plan_destroy(&p->plan)){p->uncertain=true;goto fail;}
    if(!private_wl_bind(&p->wl,child,birth,pidfd,role))goto fail;
    p->bound=true;return true;
fail:
    (void)direct_revoke(p);return false;
}
static int64_t direct_ms(void) {
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)||t.tv_sec<0||t.tv_sec>INT64_MAX/1000-1)return -1;
    return (int64_t)t.tv_sec*1000+t.tv_nsec/1000000;
}
static bool direct_reader(int fd,const struct stat *expected) {
    struct stat actual;int flags=fcntl(fd,F_GETFL);
    return fd>=3&&!fstat(fd,&actual)&&S_ISFIFO(actual.st_mode)&&same(&actual,expected)&&
        fcntl(fd,F_GETFD)==FD_CLOEXEC&&flags>=0&&(flags&(O_ACCMODE|O_NONBLOCK))==O_NONBLOCK;
}
/* Display receipt only. Dedicated display and bounded nonblocking event
 * handlers required. Original NOTIFY writer must already be retired by its
 * owner; no EOF can be manufactured by this helper. No WM_S0 or title grant. */
static bool direct_readiness(struct direct_plan *p,int receiver,int64_t deadline) {
    if(!direct_owner(p)||!p->bound||p->ready||p->terminal)return false;
    int64_t now=direct_ms();size_t used=0;char bytes[4];
    if(now<0||deadline<=now||deadline-now>5000||!direct_reader(receiver,&p->notification))goto fail;
    for(;;) {
        now=direct_ms();
        if(now<0||now>=deadline||!direct_reader(receiver,&p->notification)||
           !private_wl_current(&p->wl,p->wl.epoch))goto fail;
        if(wl_event_loop_dispatch(wl_display_get_event_loop(p->display),0))goto fail;
        wl_display_flush_clients(p->display);
        if(!private_wl_current(&p->wl,p->wl.epoch)||!direct_reader(receiver,&p->notification))goto fail;
        ssize_t n=read(receiver,bytes+used,sizeof(bytes)-used);
        if(n==0) {
            if(used!=3||memcmp(bytes,"42\n",3)||direct_ms()<0||direct_ms()>=deadline||
               !private_wl_current(&p->wl,p->wl.epoch))goto fail;
            p->ready=true;return true;
        }
        if(n>0){used+=(size_t)n;if(used==sizeof(bytes))goto fail;continue;}
        if(errno!=EINTR&&errno!=EAGAIN&&errno!=EWOULDBLOCK)goto fail;
        struct pollfd f[2]={{receiver,POLLIN,0},{wl_event_loop_get_fd(wl_display_get_event_loop(p->display)),POLLIN,0}};
        now=direct_ms();if(now<0||now>=deadline)goto fail;
        int64_t left=deadline-now;
        if(poll(f,2,(int)(left<10?left:10))<0&&errno!=EINTR)goto fail;
    }
fail:
    (void)direct_revoke(p);return false;
}
