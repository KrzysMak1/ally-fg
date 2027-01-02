/* Inactive neutral AXO1 observation sender. Never an admission callback. */
#ifndef ALLY_ACCEPTED_OBSERVATION_H
#define ALLY_ACCEPTED_OBSERVATION_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <fcntl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

struct axo_identity { dev_t dev; ino_t ino; };
struct axo_sender {
    pid_t owner_pid;
    int control_fd, control_flags;
    struct axo_identity control_identity;
    uint64_t last;
    bool initialized, terminal;
};
enum axo_result { AXO_HOLD, AXO_SENT }; /* SENT is only queued observation */

static inline bool axo_same(struct axo_identity a,struct axo_identity b){
    return a.dev==b.dev&&a.ino==b.ino;
}
static inline bool axo_current(int fd,struct axo_identity expected){
    struct stat st;
    return fd>=3&&expected.ino&&fstat(fd,&st)==0&&S_ISSOCK(st.st_mode)&&
        st.st_dev==expected.dev&&st.st_ino==expected.ino;
}
static inline bool axo_option(int fd,int name,int expected){
    int value=-1;socklen_t size=sizeof(value);
    return getsockopt(fd,SOL_SOCKET,name,&value,&size)==0&&size==sizeof(value)&&value==expected;
}
static inline bool axo_connected(int fd,int type,bool unnamed){
    struct sockaddr_un local={0},peer={0};
    socklen_t local_size=sizeof(local),peer_size=sizeof(peer);
    return axo_option(fd,SO_DOMAIN,AF_UNIX)&&axo_option(fd,SO_TYPE,type)&&
        axo_option(fd,SO_ACCEPTCONN,0)&&
        getsockname(fd,(struct sockaddr*)&local,&local_size)==0&&
        getpeername(fd,(struct sockaddr*)&peer,&peer_size)==0&&
        local.sun_family==AF_UNIX&&peer.sun_family==AF_UNIX&&
        local_size>=offsetof(struct sockaddr_un,sun_path)&&local_size<=sizeof(local)&&
        peer_size>=offsetof(struct sockaddr_un,sun_path)&&peer_size<=sizeof(peer)&&
        (!unnamed||(local_size==offsetof(struct sockaddr_un,sun_path)&&
                    peer_size==offsetof(struct sockaddr_un,sun_path)));
}
static inline bool axo_control_current(const struct axo_sender *s){
    return s->owner_pid==getpid()&&axo_current(s->control_fd,s->control_identity)&&
        axo_connected(s->control_fd,SOCK_SEQPACKET,true)&&
        fcntl(s->control_fd,F_GETFD)==FD_CLOEXEC&&
        s->control_flags>=0&&(s->control_flags&O_NONBLOCK)&&
        fcntl(s->control_fd,F_GETFL)==s->control_flags;
}
/* Zero-initialized, sole trusted serialized process owner supplies its
 * independent injected endpoint identity. No environment/socket discovery.
 * Control FD stays caller-owned and is never closed or modified here. */
static inline bool axo_init(struct axo_sender *s,int control_fd,struct axo_identity expected){
    if(!s||s->initialized)return false;
    s->initialized=true;s->terminal=true;
    s->owner_pid=getpid();s->control_fd=control_fd;
    s->control_identity=expected;s->control_flags=fcntl(control_fd,F_GETFL);
    s->last=0;
    if(getuid()==0||getuid()!=geteuid()||getgid()!=getegid()||!axo_control_current(s))return false;
    s->terminal=false;return true;
}
static inline enum axo_result axo_offer(struct axo_sender *s,int accepted_fd,
                                         struct axo_identity expected){
    if(!s||!s->initialized||s->terminal||s->owner_pid!=getpid())return AXO_HOLD;
    /* Spend this attempt before inspecting or sending. A failed attempt
     * is terminal; no retry can observe a different pair with its seq. */
    s->terminal=true;
    if(s->last==UINT64_MAX)return AXO_HOLD;
    const uint64_t seq=++s->last;
    const int fdflags=fcntl(accepted_fd,F_GETFD),statusflags=fcntl(accepted_fd,F_GETFL);
    if(!axo_control_current(s)||accepted_fd==s->control_fd||
       axo_same(expected,s->control_identity)||fdflags<0||statusflags<0||
       !axo_current(accepted_fd,expected)||!axo_connected(accepted_fd,SOCK_STREAM,false))
        return AXO_HOLD;
    /* Fresh owned duplicate, never exposed in parent and never used to
     * read/write any X11 payload. SCM_RIGHTS creates receiver ownership. */
    int duplicate=fcntl(accepted_fd,F_DUPFD_CLOEXEC,3);
    if(duplicate<0)return AXO_HOLD;
    bool checked=axo_current(duplicate,expected)&&fcntl(duplicate,F_GETFD)==FD_CLOEXEC&&
        fcntl(duplicate,F_GETFL)==statusflags&&axo_current(accepted_fd,expected)&&
        fcntl(accepted_fd,F_GETFD)==fdflags&&axo_control_current(s);
    ssize_t sent=-1;
    if(checked){
        unsigned char wire[16]={'A','X','O','1',1,0,0,0};
        for(unsigned i=0;i<8;i++)wire[8+i]=(unsigned char)(seq>>(8*i));
        struct iovec iov={wire,sizeof(wire)};
        union {struct cmsghdr align;unsigned char bytes[CMSG_SPACE(sizeof(int))];} c={0};
        struct msghdr msg={.msg_iov=&iov,.msg_iovlen=1,
                           .msg_control=c.bytes,.msg_controllen=sizeof(c.bytes)};
        struct cmsghdr *h=CMSG_FIRSTHDR(&msg);
        h->cmsg_level=SOL_SOCKET;h->cmsg_type=SCM_RIGHTS;h->cmsg_len=CMSG_LEN(sizeof(int));
        memcpy(CMSG_DATA(h),&duplicate,sizeof(duplicate));
        /* One attempt only. Kernel supplies credentials if receiver has
         * pre-enabled SO_PASSCRED; never construct credential ancillary. */
        sent=sendmsg(s->control_fd,&msg,MSG_DONTWAIT|MSG_NOSIGNAL);
    }
    const bool clean=close(duplicate)==0; /* owned fresh FD, never retry close */
    if(sent!=16||!clean||!axo_control_current(s)||!axo_current(accepted_fd,expected)||
       fcntl(accepted_fd,F_GETFD)!=fdflags||fcntl(accepted_fd,F_GETFL)!=statusflags)return AXO_HOLD;
    s->terminal=false;return AXO_SENT;
}
#endif
