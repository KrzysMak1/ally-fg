/* Private neutral self-exec Wayland child; no compositor globals, Xserver or game. */
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <linux/close_range.h>
#include <unistd.h>
#include <wayland-client.h>
#include "private_wl_client_owner.h"
#define ROLE 205
#define READY 206
#define COMMAND 207
static void done(void *data,struct wl_callback *callback,uint32_t serial){
    (void)serial;*(bool*)data=true;wl_callback_destroy(callback);
}
static const struct wl_callback_listener sync_listener={.done=done};
static int child(void){
    struct wl_display*d=wl_display_connect_to_fd(ROLE);assert(d);
    bool synced=false;struct wl_callback *c=wl_display_sync(d);assert(c&&!wl_callback_add_listener(c,&sync_listener,&synced));
    assert(wl_display_flush(d)>=0&&write(READY,"R",1)==1);
    while(!synced)if(wl_display_dispatch(d)<0){wl_display_disconnect(d);return 0;}
    assert(write(READY,"B",1)==1);
    char cmd;assert(read(COMMAND,&cmd,1)==1&&cmd=='Q');
    wl_display_disconnect(d);return 0;
}
static uint64_t birth(pid_t pid){
    char path[64],buf[4096];snprintf(path,sizeof(path),"/proc/%ld/stat",(long)pid);
    FILE*f=fopen(path,"r");assert(f&&fgets(buf,sizeof(buf),f));assert(!fclose(f));
    char*p=strrchr(buf,')');assert(p&&p[1]==' ');p+=2;
    for(int field=3;field<22;++field){p=strchr(p,' ');assert(p);++p;}
    return strtoull(p,NULL,10);
}
static void marker(int fd,char expected){
    struct pollfd p={.fd=fd,.events=POLLIN};assert(poll(&p,1,2000)==1);
    char c;assert(read(fd,&c,1)==1&&c==expected);
}
static void reap(pid_t pid,int pidfd){
    struct pollfd p={.fd=pidfd,.events=POLLIN};assert(poll(&p,1,2000)==1);
    int status;assert(waitpid(pid,&status,0)==pid&&WIFEXITED(status)&&WEXITSTATUS(status)==0);
}
static void *foreign_thread(void *data){
    struct private_wl_owner *o=data;assert(!private_wl_current(o,17));assert(!private_wl_revoke(o));return NULL;
}
static void quarantine_reused_server(struct private_wl_owner *o,bool bound,pid_t pid,uint64_t start,int pidfd){
    /* Contract violation fixture: retain the original server endpoint in
     * an independently owned alias, then substitute a real pipe at the
     * numeric slot libwayland internally remembers. */
    struct wl_client *original=o->client;assert(original);
    int slot=wl_client_get_fd(original),alias=fcntl(slot,F_DUPFD_CLOEXEC,3);
    int pipefd[2];assert(alias>=3&&!pipe2(pipefd,O_CLOEXEC));
    assert(!close(slot)&&dup3(pipefd[0],slot,O_CLOEXEC)==slot);
    if(bound)assert(!private_wl_current(o,17));
    else assert(!private_wl_bind(o,pid,start,pidfd,ROLE));
    assert(o->client==original&&o->client_quarantined&&o->cleanup_uncertain&&o->revoked);
    assert(!private_wl_revoke(o)&&o->client==original&&fcntl(slot,F_GETFD)==FD_CLOEXEC);
    assert(write(pipefd[1],"P",1)==1);char c;assert(read(slot,&c,1)==1&&c=='P');
    /* Only the external test owner knows it owns both aliases. Restore
     * the exact original connection explicitly for safe fixture cleanup;
     * quarantined helper still refuses to destroy, even after restoration. */
    assert(dup3(alias,slot,O_CLOEXEC)==slot);
    assert(!private_wl_revoke(o)&&o->client==original);
    wl_client_destroy(original);assert(!o->client&&o->cleanup_uncertain);
    close(alias);close(pipefd[0]);close(pipefd[1]);
}
static void run(int mode){
    struct wl_display *s=wl_display_create();assert(s);struct private_wl_owner o={0};
    assert(private_wl_prepare(&o,s,17));int peer=private_wl_peer(&o);assert(peer>=3);
    int retained=mode==3?fcntl(peer,F_DUPFD_CLOEXEC,3):-1;
    if(mode==3)assert(retained>=3); /* deliberate extra holder in neutral negative */
    pid_t creator=0;uid_t uid;gid_t gid;
    wl_client_get_credentials(o.client,&creator,&uid,&gid);
    assert(creator==getpid()&&uid==getuid()&&gid==getgid());
    int ready[2],cmd[2];assert(!pipe2(ready,O_CLOEXEC)&&!pipe2(cmd,O_CLOEXEC));
    pid_t pid=fork();assert(pid>=0);
    if(!pid){
        assert(peer<ROLE&&ready[1]<ROLE&&cmd[0]<ROLE);
        assert(!syscall(SYS_close_range,3u,~0u,CLOSE_RANGE_CLOEXEC));
        assert(dup3(peer,ROLE,0)==ROLE&&dup3(ready[1],READY,0)==READY&&dup3(cmd[0],COMMAND,0)==COMMAND);
        char *const argv[]={"neutral-wl-child","child",NULL};char *const env[]={NULL};
        execve("/proc/self/exe",argv,env);_exit(125);
    }
    close(ready[1]);close(cmd[0]);int pidfd=(int)syscall(SYS_pidfd_open,pid,0);assert(pidfd>=3);
    marker(ready[0],'R');uint64_t start=birth(pid);
    if(mode==7){
        quarantine_reused_server(&o,false,pid,start,pidfd);
    }else if(mode==1||mode==4||mode==5){
        int wrong=mode==4?(int)syscall(SYS_pidfd_open,getpid(),0):pidfd;
        assert(wrong>=3);
        assert(!private_wl_bind(&o,pid,start+(mode==5),wrong,ROLE+(mode==1)));
        assert(fcntl(wrong,F_GETFD)==FD_CLOEXEC);
        if(mode==4)close(wrong);
        assert(!private_wl_bind(&o,pid,start,pidfd,ROLE)&&!private_wl_current(&o,17));
    }else{
        assert(private_wl_bind(&o,pid,start,pidfd,ROLE));
        assert(private_wl_peer(&o)<0&&private_wl_current(&o,17)==o.client);
        pthread_t thread;assert(!pthread_create(&thread,NULL,foreign_thread,&o));
        assert(!pthread_join(thread,NULL)&&private_wl_current(&o,17)==o.client);
        wl_client_get_credentials(o.client,&creator,&uid,&gid);assert(creator==getpid()&&creator!=pid);
        assert(!wl_event_loop_dispatch(wl_display_get_event_loop(s),0));wl_display_flush_clients(s);
        marker(ready[0],'B');
        if(mode==2){assert(!private_wl_current(&o,18)&&!private_wl_current(&o,17));}
        if(mode==6)quarantine_reused_server(&o,true,pid,start,pidfd);
        assert(write(cmd[1],"Q",1)==1);
    }
    close(cmd[1]);close(ready[0]);
    /* Before reap, pidfd exit invalidates even if a deliberate extra
     * parent duplicate keeps the Wayland transport from EOF. */
    struct pollfd p={.fd=pidfd,.events=POLLIN};assert(poll(&p,1,2000)==1);
    if(mode==0){
        assert(!wl_event_loop_dispatch(wl_display_get_event_loop(s),0));
        assert(!o.client); /* actual wl_client destruction listener */
    }
    assert(!private_wl_current(&o,17));
    assert(private_wl_revoke(&o)==(mode!=6&&mode!=7));
    assert(fcntl(pidfd,F_GETFD)==FD_CLOEXEC);reap(pid,pidfd);close(pidfd);
    if(retained>=0)close(retained);
    wl_display_destroy(s);
}
int main(int argc,char **argv){
    if(argc==2&&!strcmp(argv[1],"child"))return child();
    assert(argc==1);for(int mode=0;mode<8;++mode)run(mode);return 0;
}
