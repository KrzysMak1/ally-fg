#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <stdatomic.h>
#include <sys/mman.h>
#include "observation_bootstrap.h"
#ifndef SO_PASSPIDFD
#define SO_PASSPIDFD 76
#endif
#define AXB_SIZE 64
#define AXB_SEALS (F_SEAL_SEAL|F_SEAL_WRITE|F_SEAL_GROW|F_SEAL_SHRINK)
static void put(unsigned char *p,uint64_t v,unsigned n){for(unsigned i=0;i<n;++i)p[i]=(unsigned char)(v>>(8*i));}
static uint64_t get(const unsigned char *p,unsigned n){uint64_t v=0;for(unsigned i=0;i<n;++i)v|=(uint64_t)p[i]<<(8*i);return v;}
static bool normal(void){return getuid()!=0&&getuid()==geteuid()&&getgid()==getegid();}
static bool meta_current(int fd){
    struct stat s;
    int seals=fcntl(fd,F_GET_SEALS);
    return fstat(fd,&s)==0&&S_ISREG(s.st_mode)&&s.st_uid==getuid()&&s.st_nlink==0&&
        (s.st_mode&07777)==0600&&s.st_size==AXB_SIZE&&seals==AXB_SEALS;
}
bool axb_prepare(const struct ally_listener_stamp *listener,struct axb_parent *out){
    if(!listener||!out||out->metadata!=-1||out->receiver!=-1||out->sender!=-1||!normal()||!listener->owner_epoch||
       !ally_current(listener->fd,listener->identity,true)||fcntl(listener->fd,F_GETFD)!=FD_CLOEXEC)return false;
    int flags=fcntl(listener->fd,F_GETFL);
    if(flags<0||!(flags&O_NONBLOCK))return false;
    int p[2]={-1,-1},m=-1;struct stat s;int one=1,zero=0;
    if(socketpair(AF_UNIX,SOCK_SEQPACKET|SOCK_NONBLOCK|SOCK_CLOEXEC,0,p)||
       setsockopt(p[0],SOL_SOCKET,SO_PASSCRED,&one,sizeof(one))||
       setsockopt(p[0],SOL_SOCKET,SO_PASSPIDFD,&zero,sizeof(zero))||fstat(p[1],&s))goto fail;
    unsigned char b[AXB_SIZE]={'A','X','B','1',1,0,0,0};
    put(b+8,getuid(),4);put(b+12,getgid(),4);put(b+16,getpid(),4);
    put(b+24,listener->owner_epoch,8);put(b+32,listener->identity.dev,8);put(b+40,listener->identity.ino,8);
    put(b+48,s.st_dev,8);put(b+56,s.st_ino,8);
    m=memfd_create("ally-observation-bootstrap",MFD_CLOEXEC|MFD_ALLOW_SEALING);
    if(m<0||fchmod(m,0600)||write(m,b,sizeof(b))!=(ssize_t)sizeof(b)||fcntl(m,F_ADD_SEALS,AXB_SEALS)||
       !meta_current(m)||!ally_current(listener->fd,listener->identity,true))goto fail;
    *out=(struct axb_parent){m,p[0],p[1]};return true;
fail:
    if(m>=0)close(m);
    if(p[0]>=0)close(p[0]);
    if(p[1]>=0)close(p[1]);
    return false;
}
static atomic_bool consumed=ATOMIC_VAR_INIT(false);
bool axb_child_init(int reopened_listener){
    if(atomic_exchange(&consumed,true))return false;
    if(!normal()||reopened_listener!=AXB_LISTENER||!meta_current(AXB_META))return false;
    unsigned char b[AXB_SIZE];
    if(pread(AXB_META,b,sizeof(b),0)!=(ssize_t)sizeof(b)||memcmp(b,"AXB1\1\0\0\0",8)||get(b+20,4)||
       get(b+8,4)!=getuid()||get(b+12,4)!=getgid()||get(b+16,4)!=(uint64_t)getppid()||!get(b+24,8))return false;
    struct ally_observation_config c={.sender_pid=getpid(),.listener={AXB_LISTENER,{get(b+32,8),get(b+40,8)},get(b+24,8)},
        .control_fd=AXB_CONTROL,.control_identity={get(b+48,8),get(b+56,8)},
        .original_creator={(pid_t)get(b+16,4),(uid_t)get(b+8,4),(gid_t)get(b+12,4)}};
    struct ally_ucred actual;
    if(!ally_current(AXB_LISTENER,c.listener.identity,true)||!axo_current(AXB_CONTROL,c.control_identity)||
       !ally_option(AXB_CONTROL,SO_PEERCRED,&actual,sizeof(actual))||actual.pid!=c.original_creator.pid||
       actual.uid!=c.original_creator.uid||actual.gid!=c.original_creator.gid||
       fcntl(AXB_META,F_GETFD)!=0||fcntl(AXB_LISTENER,F_GETFD)!=0||fcntl(AXB_CONTROL,F_GETFD)!=0)return false;
    /* Child-only descriptor flags, not OFD status flags. Caller retires
     * the child on any failure, never retries a partially initialized set. */
    if(fcntl(AXB_META,F_SETFD,FD_CLOEXEC)||fcntl(AXB_LISTENER,F_SETFD,FD_CLOEXEC)||fcntl(AXB_CONTROL,F_SETFD,FD_CLOEXEC)||
       getppid()!=c.original_creator.pid||!meta_current(AXB_META))return false;
    return ally_private_observation_init(&c);
}
