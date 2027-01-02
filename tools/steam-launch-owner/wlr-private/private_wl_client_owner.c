#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "private_wl_client_owner.h"
#include <errno.h>
#include <stdatomic.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <sys/vfs.h>
#include <unistd.h>
#ifndef PID_FS_MAGIC
#define PID_FS_MAGIC 0x50494446
#endif
static bool same(struct stat a,struct stat b){return a.st_dev==b.st_dev&&a.st_ino==b.st_ino;}
static atomic_uint_fast64_t next_thread=ATOMIC_VAR_INIT(1);
static _Thread_local uint64_t own_thread;
static uint64_t thread_token(void){
    if(own_thread)return own_thread;
    uint_fast64_t next=atomic_load(&next_thread);
    while(next&&next!=UINT64_MAX){
        if(atomic_compare_exchange_weak(&next_thread,&next,next+1)){own_thread=next;break;}
    }
    return own_thread;
}
static bool owner(const struct private_wl_owner *o){
    return o&&o->created&&o->owner_pid==getpid()&&o->owner_thread&&o->owner_thread==thread_token()&&
        o->owner_uid==getuid()&&o->owner_uid==geteuid()&&o->owner_gid==getgid()&&o->owner_gid==getegid();
}
static bool exact(int fd,struct stat id){struct stat s;return fd>=3&&!fstat(fd,&s)&&same(s,id);}
static bool live_pidfd(int fd){
    struct statfs fs;struct pollfd p={.fd=fd,.events=POLLIN};
    return fd>=3&&!fstatfs(fd,&fs)&&fs.f_type==PID_FS_MAGIC&&
        fcntl(fd,F_GETFD)==FD_CLOEXEC&&poll(&p,1,0)==0;
}
static bool bounded(const char *path,char out[4096]){
    int fd=open(path,O_RDONLY|O_CLOEXEC|O_NONBLOCK);
    if(fd<0)return false;
    ssize_t n=read(fd,out,4095);
    bool ok=close(fd)==0&&n>0&&n<4095;
    if(ok)out[n]='\0';
    return ok;
}
static bool process_current(pid_t child,uint64_t birth,int role,struct stat peer){
    char path[128],raw[4096];struct stat s;
    if(child<=0||!birth||role<3)return false;
    if(snprintf(path,sizeof(path),"/proc/%ld/stat",(long)child)<=0||!bounded(path,raw))return false;
    char *p=strrchr(raw,')');if(!p||p[1]!=' ')return false;p+=2;
    uint64_t ppid=0,start=0;
    for(int field=3;field<=22;++field){
        char *end=strchr(p,' ');if(!end)return false;
        if(field==4||field==22){
            *end='\0';char *tail=NULL;errno=0;unsigned long long v=strtoull(p,&tail,10);
            if(errno||p==tail||*tail)return false;
            if(field==4)ppid=v;else start=v;
            *end=' ';
        }
        p=end+1;
    }
    if(ppid!=(uint64_t)getpid()||start!=birth)return false;
    char want[128];unsigned uid=getuid(),gid=getgid();
    if(snprintf(path,sizeof(path),"/proc/%ld/status",(long)child)<=0||!bounded(path,raw))return false;
    snprintf(want,sizeof(want),"\nUid:\t%u\t%u\t%u\t%u\n",uid,uid,uid,uid);
    if(!strstr(raw,want))return false;
    snprintf(want,sizeof(want),"\nGid:\t%u\t%u\t%u\t%u\n",gid,gid,gid,gid);
    if(!strstr(raw,want))return false;
    if(snprintf(path,sizeof(path),"/proc/%ld/fd/%d",(long)child,role)<=0||
       stat(path,&s)||!S_ISSOCK(s.st_mode)||!same(s,peer))return false;
    return true;
}
static bool direct_pidfd(int fd,pid_t child){
    if(!live_pidfd(fd))return false;
    siginfo_t info={0};
    /* WNOWAIT: retain the caller-owned exact direct child, never reap. */
    if(waitid(P_PIDFD,(id_t)fd,&info,WEXITED|WNOHANG|WNOWAIT)||info.si_pid!=0)return false;
    char path[64],raw[4096],want[64];
    if(snprintf(path,sizeof(path),"/proc/self/fdinfo/%d",fd)<=0||!bounded(path,raw))return false;
    snprintf(want,sizeof(want),"\nPid:\t%ld\n",(long)child);
    return strstr(raw,want)!=NULL;
}
static void close_fresh(int fd,bool *uncertain){
    if(close(fd)!=0)*uncertain=true;
}
static void close_owned(int *fd,struct stat expected,bool *uncertain){
    int n=*fd;*fd=-1;
    if(n<0)return;
    if(!exact(n,expected)){*uncertain=true;return;}
    bool flags=fcntl(n,F_GETFD)==FD_CLOEXEC;
    if(close(n)||!flags)*uncertain=true;
}
static void destroy_client(struct wl_listener *listener,void *data){
    (void)data;struct private_wl_owner *o=wl_container_of(listener,o,destroyed);
    wl_list_remove(&o->destroyed.link);wl_list_init(&o->destroyed.link);
    o->client=NULL;o->revoked=true;
    close_owned(&o->peer_fd,o->peer_id,&o->cleanup_uncertain);
    close_owned(&o->pidfd,o->pidfd_id,&o->cleanup_uncertain);
}
bool private_wl_prepare(struct private_wl_owner *o,struct wl_display *d,uint64_t epoch){
    if(!o||o->created||!d||!epoch||getuid()==0||getuid()!=geteuid()||getgid()!=getegid())return false;
    o->created=true;o->owner_pid=getpid();o->owner_uid=getuid();o->owner_gid=getgid();o->owner_thread=thread_token();o->epoch=epoch;o->peer_fd=o->pidfd=-1;
    if(!o->owner_thread){o->revoked=true;return false;}
    int p[2];
    if(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,p)){o->revoked=true;return false;}
    if(p[0]<3||p[1]<3||fstat(p[0],&o->server_id)||fstat(p[1],&o->peer_id)){
        close_fresh(p[0],&o->cleanup_uncertain);close_fresh(p[1],&o->cleanup_uncertain);o->revoked=true;return false;
    }
    o->client=wl_client_create(d,p[0]);
    if(!o->client){close_fresh(p[0],&o->cleanup_uncertain);close_fresh(p[1],&o->cleanup_uncertain);o->revoked=true;return false;}
    o->peer_fd=p[1];o->destroyed.notify=destroy_client;
    wl_client_add_destroy_listener(o->client,&o->destroyed);
    return true;
}
int private_wl_peer(const struct private_wl_owner *o){
    return owner(o)&&!o->spent&&!o->revoked&&exact(o->peer_fd,o->peer_id)&&
        fcntl(o->peer_fd,F_GETFD)==FD_CLOEXEC?o->peer_fd:-1;
}
bool private_wl_revoke(struct private_wl_owner *o){
    if(!owner(o))return false;
    o->revoked=true;
    if(o->client){
        /* wl_client_destroy closes its internally retained numeric FD.
         * If that slot has changed, do not call it or discard the live
         * listener/state; unsafe external teardown would also close it. */
        if(o->client_quarantined||!exact(wl_client_get_fd(o->client),o->server_id)){
            o->client_quarantined=true;
            o->cleanup_uncertain=true;
        }else{
            wl_client_destroy(o->client);
        }
    }
    close_owned(&o->peer_fd,o->peer_id,&o->cleanup_uncertain);
    close_owned(&o->pidfd,o->pidfd_id,&o->cleanup_uncertain);
    return !o->cleanup_uncertain;
}
bool private_wl_bind(struct private_wl_owner *o,pid_t child,uint64_t birth,int pidfd,int role){
    if(!owner(o)||o->spent||o->revoked)return false;
    o->spent=true;
    if(!o->client||!exact(wl_client_get_fd(o->client),o->server_id)||
       !exact(o->peer_fd,o->peer_id)||fcntl(o->peer_fd,F_GETFD)!=FD_CLOEXEC||!direct_pidfd(pidfd,child)||
       !process_current(child,birth,role,o->peer_id))goto fail;
    o->pidfd=fcntl(pidfd,F_DUPFD_CLOEXEC,3);
    if(o->pidfd<0)goto fail;
    if(fstat(o->pidfd,&o->pidfd_id)){close_fresh(o->pidfd,&o->cleanup_uncertain);o->pidfd=-1;goto fail;}
    o->child_pid=child;o->birth=birth;o->role=role;
    close_owned(&o->peer_fd,o->peer_id,&o->cleanup_uncertain);
    if(o->cleanup_uncertain||!private_wl_current(o,o->epoch))goto fail;
    return true;
fail:
    (void)private_wl_revoke(o);return false;
}
struct wl_client *private_wl_current(struct private_wl_owner *o,uint64_t epoch){
    if(!owner(o)||!o->spent||o->revoked)return NULL;
    if(epoch!=o->epoch||!o->client||!exact(wl_client_get_fd(o->client),o->server_id)||
       !exact(o->pidfd,o->pidfd_id)||!direct_pidfd(o->pidfd,o->child_pid)||
       !process_current(o->child_pid,o->birth,o->role,o->peer_id)||
       !direct_pidfd(o->pidfd,o->child_pid)){
        (void)private_wl_revoke(o);return NULL;
    }
    return o->client;
}
