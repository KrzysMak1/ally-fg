/* Compile-only accepted-client inspection. No result admits an X client. */
#ifndef ALLY_PRIVATE_ACCEPT_H
#define ALLY_PRIVATE_ACCEPT_H
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/vfs.h>
#include <unistd.h>

/* Linux x86-64 UAPI, no numeric PID fallback. */
#ifndef SO_PEERPIDFD
#define SO_PEERPIDFD 77
#endif
#define ALLY_PIDFS_MAGIC 0x50494446L

struct ally_fd_identity { dev_t dev; ino_t ino; };
struct ally_ucred { pid_t pid; uid_t uid; gid_t gid; };
struct ally_listener_stamp {
    int fd;
    struct ally_fd_identity identity;
    uint64_t owner_epoch;
};
struct ally_peer_candidate {
    struct ally_listener_stamp listener;
    int accepted_fd;
    struct ally_fd_identity accepted;
    int peer_pidfd; /* borrowed only during synchronous observation */
    bool peer_cleanup_uncertain;
    struct ally_fd_identity pidfs;
    struct ally_ucred original_peer; /* connection-time, NOT current holder */
};
enum ally_accept_outcome {
    ALLY_REFUSE, ALLY_OBSERVED_REFUSE, ALLY_QUARANTINE_REFUSE, ALLY_RETAIN_UNCERTAIN_TRANSPORT
};
typedef bool (*ally_listener_snapshot)(void *, struct ally_listener_stamp *);
typedef bool (*ally_peer_observer)(void *, const struct ally_peer_candidate *);

/* Future trusted owner must explicitly supply these; no provider is
 * linked/initialized by real Xserver. Optional source-only provider exists.
 * Synchronous, serialized, bounded, nonreentrant; no closing, changing or
 * retaining any borrowed FD. Even true cannot authorize AllocNewConnection. */
extern bool ally_private_listener_snapshot(void *, struct ally_listener_stamp *);
extern bool ally_private_peer_observer(void *, const struct ally_peer_candidate *);

static bool ally_identity(int fd, struct ally_fd_identity *out, bool socket_only) {
    struct stat s;
    if(fd<0||fstat(fd,&s)||(socket_only&&!S_ISSOCK(s.st_mode)))return false;
    *out=(struct ally_fd_identity){s.st_dev,s.st_ino};
    return s.st_ino!=0;
}
static bool ally_same(struct ally_fd_identity a,struct ally_fd_identity b) {
    return a.dev==b.dev&&a.ino==b.ino;
}
static bool ally_current(int fd,struct ally_fd_identity expected,bool socket_only) {
    struct ally_fd_identity now;
    return ally_identity(fd,&now,socket_only)&&ally_same(now,expected);
}
static bool ally_option(int fd,int name,void *out,socklen_t size) {
    socklen_t len=size;
    return getsockopt(fd,SOL_SOCKET,name,out,&len)==0&&len==size;
}
static bool ally_stream(int fd,bool listener) {
    int domain,type,accepting;
    return ally_option(fd,SO_DOMAIN,&domain,sizeof(domain))&&domain==AF_UNIX&&
        ally_option(fd,SO_TYPE,&type,sizeof(type))&&type==SOCK_STREAM&&
        ally_option(fd,SO_ACCEPTCONN,&accepting,sizeof(accepting))&&accepting==(int)listener;
}
static bool ally_path_match(int listener,int accepted) {
    struct sockaddr_un a={0},b={0},peer={0};
    socklen_t na=sizeof(a),nb=sizeof(b),np=sizeof(peer);
    if(!ally_stream(listener,true)||!ally_stream(accepted,false)||
       getsockname(listener,(struct sockaddr*)&a,&na)||getsockname(accepted,(struct sockaddr*)&b,&nb)||
       getpeername(accepted,(struct sockaddr*)&peer,&np)||a.sun_family!=AF_UNIX||
       b.sun_family!=AF_UNIX||peer.sun_family!=AF_UNIX||na!=nb||
       na<=offsetof(struct sockaddr_un,sun_path)+1||na>sizeof(a)||np>sizeof(peer)||
       !a.sun_path[0])return false; /* no unnamed/abstract listener */
    size_t n=na - offsetof(struct sockaddr_un,sun_path);
    return a.sun_path[n-1]=='\0'&&strlen(a.sun_path)==n-1&&
        !memcmp(a.sun_path,b.sun_path,n);
}
static bool ally_pidfs_identity(int fd,struct ally_fd_identity *out) {
    struct statfs fs;
    return sizeof(ino_t)>=8&&sizeof(unsigned long)>=8&&
        !fstatfs(fd,&fs)&&fs.f_type==ALLY_PIDFS_MAGIC&&ally_identity(fd,out,false);
}
static bool ally_peer_live(int pidfd) {
    struct pollfd poller={pidfd,POLLIN,0};
    return poll(&poller,1,0)==0;
}
/* Independently useful diagnostic prerequisite; actual accepted-boundary
 * additionally needs exact trusted listener stamp and address. */
static bool ally_peer_open(int accepted,struct ally_peer_candidate *p) {
    p->peer_pidfd=-1;
    p->peer_cleanup_uncertain=false;
    if(!ally_stream(accepted,false)||!ally_identity(accepted,&p->accepted,true)||
       !ally_option(accepted,SO_PEERCRED,&p->original_peer,sizeof(p->original_peer))||
       p->original_peer.pid<=0)return false;
    p->accepted_fd=accepted;
    int fd=-1;
    socklen_t len=sizeof(fd);
    if(getsockopt(accepted,SOL_SOCKET,SO_PEERPIDFD,&fd,&len)||fd<0)return false;
    /* This is a fresh kernel-owned descriptor, not a numeric PID lookup. */
    if(len!=sizeof(fd)||fcntl(fd,F_GETFD)!=FD_CLOEXEC||!ally_pidfs_identity(fd,&p->pidfs)||
       !ally_peer_live(fd)||!ally_current(accepted,p->accepted,true)){
        p->peer_cleanup_uncertain=close(fd)!=0;
        return false;
    }
    p->peer_pidfd=fd;
    return true;
}
/* Identity is the pidfs task inode, not unique FD/OFD identity. A distinct
 * pidfd opened for the same task may have the same dev+ino; replacement
 * with that descriptor is forbidden by the trusted callback contract and
 * cannot be diagnosed using these checks. */
static bool ally_peer_close(struct ally_peer_candidate *p) {
    if(p->peer_pidfd<0)return true;
    int fd=p->peer_pidfd;
    p->peer_pidfd=-1;
    struct ally_fd_identity now;
    if(!ally_pidfs_identity(fd,&now)||!ally_same(now,p->pidfs))return false;
    bool flags=fcntl(fd,F_GETFD)==FD_CLOEXEC;
    return close(fd)==0&&flags;
}
static bool ally_peer_current(const struct ally_peer_candidate *p) {
    struct ally_ucred now;
    struct ally_fd_identity id;
    return ally_current(p->accepted_fd,p->accepted,true)&&
        ally_option(p->accepted_fd,SO_PEERCRED,&now,sizeof(now))&&
        now.pid==p->original_peer.pid&&now.uid==p->original_peer.uid&&now.gid==p->original_peer.gid&&
        ally_pidfs_identity(p->peer_pidfd,&id)&&ally_same(id,p->pidfs)&&
        fcntl(p->peer_pidfd,F_GETFD)==FD_CLOEXEC&&ally_peer_live(p->peer_pidfd);
}
static inline enum ally_accept_outcome
ally_inspect_accepted(int listener,int accepted,ally_listener_snapshot snapshot,
                      ally_peer_observer observe,void *data) {
    struct ally_fd_identity original,listener_id;
    struct ally_peer_candidate p={.peer_pidfd=-1};
    if(!ally_identity(accepted,&original,true))return ALLY_RETAIN_UNCERTAIN_TRANSPORT;
    if(!ally_identity(listener,&listener_id,true))return ALLY_REFUSE;
    if(ally_same(original,listener_id))return ALLY_RETAIN_UNCERTAIN_TRANSPORT;
    if(getuid()==0||getuid()!=geteuid()||getgid()!=getegid()||!snapshot||!observe||
       !ally_path_match(listener,accepted))return ALLY_REFUSE;
    struct ally_listener_stamp expected={0};
    bool owner=snapshot(data,&expected);
    if(!ally_current(accepted,original,true))return ALLY_RETAIN_UNCERTAIN_TRANSPORT;
    if(!ally_current(listener,listener_id,true))return ALLY_QUARANTINE_REFUSE;
    if(!owner||expected.fd!=listener||!expected.owner_epoch||!ally_same(expected.identity,listener_id))
        return ALLY_REFUSE;
    if(!ally_peer_open(accepted,&p)){
        if(!ally_current(accepted,original,true))return ALLY_RETAIN_UNCERTAIN_TRANSPORT;
        return p.peer_cleanup_uncertain?ALLY_QUARANTINE_REFUSE:ALLY_REFUSE;
    }
    p.listener=expected;
    bool observed=observe(data,&p);
    struct ally_listener_stamp after={0};
    bool owner_after=snapshot(data,&after);
    bool accepted_current=ally_current(accepted,original,true);
    bool listener_current=ally_current(listener,listener_id,true);
    bool exact=owner_after&&after.fd==expected.fd&&after.owner_epoch==expected.owner_epoch&&
        ally_same(after.identity,expected.identity)&&listener_current&&accepted_current&&
        ally_path_match(listener,accepted)&&ally_peer_current(&p);
    bool clean=ally_peer_close(&p);
    if(!accepted_current)return ALLY_RETAIN_UNCERTAIN_TRANSPORT;
    if(!clean||!listener_current)return ALLY_QUARANTINE_REFUSE;
    return observed&&exact?ALLY_OBSERVED_REFUSE:ALLY_REFUSE;
}
#endif
