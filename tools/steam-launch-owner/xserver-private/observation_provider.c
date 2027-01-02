#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <stdatomic.h>
#include "observation_provider.h"

/* The hook passes NULL callback data. No process-global mutable active
 * provider state: bind it to an original C thread lifetime with TLS, and
 * claim only one initialization attempt in the process. A fork inherits
 * TLS but not the original PID. Thread/PID replacement offers no authority. */
static atomic_bool claimed=ATOMIC_VAR_INIT(false);
struct provider_state {
    pid_t owner_pid;
    bool active,cleanup_uncertain;
    struct ally_observation_config config;
    int listener_flags,creator_fd;
    struct ally_fd_identity creator_identity;
    struct axo_sender sender;
};
static _Thread_local struct provider_state provider;

static bool this_owner(void){
    return provider.owner_pid>0&&provider.owner_pid==getpid();
}
static bool same_credentials(struct ally_ucred a,struct ally_ucred b){
    return a.pid==b.pid&&a.uid==b.uid&&a.gid==b.gid;
}
static bool listener_shape(int fd){
    struct sockaddr_un addr={0};socklen_t n=sizeof(addr);
    if(fd<3||!axo_option(fd,SO_DOMAIN,AF_UNIX)||!axo_option(fd,SO_TYPE,SOCK_STREAM)||
       !axo_option(fd,SO_ACCEPTCONN,1)||getsockname(fd,(struct sockaddr*)&addr,&n)||
       addr.sun_family!=AF_UNIX||n<=offsetof(struct sockaddr_un,sun_path)+1||n>sizeof(addr)||
       addr.sun_path[0]!='/')return false;
    size_t size=n - offsetof(struct sockaddr_un,sun_path);
    return addr.sun_path[size-1]=='\0'&&strlen(addr.sun_path)==size-1;
}
static bool listener_current(void){
    const struct ally_listener_stamp *stamp=&provider.config.listener;
    return stamp->owner_epoch&&ally_current(stamp->fd,stamp->identity,true)&&listener_shape(stamp->fd)&&
        fcntl(stamp->fd,F_GETFD)==FD_CLOEXEC&&provider.listener_flags>=0&&
        (provider.listener_flags&O_NONBLOCK)&&fcntl(stamp->fd,F_GETFL)==provider.listener_flags;
}
static bool creator_current(void){
    struct ally_ucred now;
    struct ally_fd_identity identity;
    return axo_control_current(&provider.sender)&&
        ally_option(provider.config.control_fd,SO_PEERCRED,&now,sizeof(now))&&
        same_credentials(now,provider.config.original_creator)&&
        provider.creator_fd>=3&&fcntl(provider.creator_fd,F_GETFD)==FD_CLOEXEC&&
        ally_pidfs_identity(provider.creator_fd,&identity)&&ally_same(identity,provider.creator_identity)&&
        ally_peer_live(provider.creator_fd);
}
static bool stop(void){
    if(!this_owner())return false;
    provider.active=false;provider.sender.terminal=true;
    if(provider.creator_fd>=0){
        int fd=provider.creator_fd;provider.creator_fd=-1;
        struct ally_fd_identity actual;
        if(!ally_pidfs_identity(fd,&actual)||!ally_same(actual,provider.creator_identity)){
            /* Uncertain numeric FD: never close or repair a replacement. */
            provider.cleanup_uncertain=true;
        }else{
            bool flags=fcntl(fd,F_GETFD)==FD_CLOEXEC;
            if(close(fd)!=0||!flags)provider.cleanup_uncertain=true;
        }
    }
    return !provider.cleanup_uncertain;
}
static bool account_current(void){
    const struct ally_ucred creator=provider.config.original_creator;
    return creator.uid!=0&&getuid()==creator.uid&&geteuid()==creator.uid&&
        getgid()==creator.gid&&getegid()==creator.gid;
}
static bool current(void){
    if(!this_owner()||!provider.active)return false;
    if(!account_current()||!listener_current()||!creator_current()){
        (void)stop();return false;
    }
    return true;
}
static bool init_fail(void){(void)stop();return false;}
bool ally_private_observation_init(const struct ally_observation_config *config){
    if(atomic_exchange_explicit(&claimed,true,memory_order_acq_rel))return false;
    provider.owner_pid=getpid();provider.creator_fd=-1;
    if(!config||config->sender_pid!=getpid()||getuid()==0||getuid()!=geteuid()||getgid()!=getegid())return init_fail();
    provider.config=*config;
    const struct ally_ucred creator=config->original_creator;
    if(creator.pid<=0||creator.pid==getpid()||creator.uid!=getuid()||creator.gid!=getgid()||
       config->listener.fd==config->control_fd||
       (config->listener.identity.dev==config->control_identity.dev&&config->listener.identity.ino==config->control_identity.ino))return init_fail();
    provider.listener_flags=fcntl(config->listener.fd,F_GETFL);
    if(!listener_current()||!axo_init(&provider.sender,config->control_fd,config->control_identity))return init_fail();
    struct ally_ucred actual;
    if(!ally_option(config->control_fd,SO_PEERCRED,&actual,sizeof(actual))||!same_credentials(actual,creator))return init_fail();
    /* Socket-specific original creator, not an arbitrary PID lookup. The
     * actual current receiver holder is not proved by these credentials. */
    int fd=-1;socklen_t size=sizeof(fd);
    if(getsockopt(config->control_fd,SOL_SOCKET,SO_PEERPIDFD,&fd,&size)||fd<0)return init_fail();
    struct ally_fd_identity identity;
    if(size!=sizeof(fd)||fcntl(fd,F_GETFD)!=FD_CLOEXEC||!ally_pidfs_identity(fd,&identity)||!ally_peer_live(fd)){
        if(close(fd)!=0)provider.cleanup_uncertain=true; /* fresh owned descriptor */
        return init_fail();
    }
    provider.creator_fd=fd;provider.creator_identity=identity;
    provider.active=true;
    return current();
}
bool ally_private_observation_revoke(void){return stop();}

/* Exact external callback symbols declared by the actual refusal hook. */
bool ally_private_listener_snapshot(void *data,struct ally_listener_stamp *out){
    if(data||!out||!current())return false;
    *out=provider.config.listener;
    return true;
}
bool ally_private_peer_observer(void *data,const struct ally_peer_candidate *p){
    if(data||!p||!current())return false;
    const struct ally_listener_stamp listener=provider.config.listener;
    if(p->listener.fd!=listener.fd||p->listener.owner_epoch!=listener.owner_epoch||
       !ally_same(p->listener.identity,listener.identity)||p->accepted_fd==provider.config.control_fd||
       p->peer_pidfd==provider.creator_fd||p->original_peer.uid!=getuid()||p->original_peer.gid!=getgid()||
       !ally_path_match(listener.fd,p->accepted_fd)||!ally_peer_current(p)){
        (void)stop();return false;
    }
    /* One explicitly permitted owned AXO1 duplicate. No borrowed FD is
     * retained or modified. true is solely queued metadata; the upstream
     * inspection hook still closes/refuses the original Xtrans transport. */
    struct axo_identity expected={p->accepted.dev,p->accepted.ino};
    bool sent=axo_offer(&provider.sender,p->accepted_fd,expected)==AXO_SENT;
    if(!sent||!current()||!ally_peer_current(p)||!ally_path_match(listener.fd,p->accepted_fd)){
        (void)stop();return false;
    }
    return true;
}
