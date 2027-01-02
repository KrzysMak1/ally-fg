#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <signal.h>
#include <sys/socket.h>
#ifdef ALLY_TEST_MISSING_PIDFD
#undef SO_PEERPIDFD
#define SO_PEERPIDFD 99999
#endif
#include "ally_private_accept.h"
static struct ally_listener_stamp stamp;
static unsigned observed,closed;
static int replace_accepted=-1,replace_peer=-1,replaced_peer_fd=-1;
bool ally_private_listener_snapshot(void *unused,struct ally_listener_stamp *out){
    (void)unused;*out=stamp;return true;
}
bool ally_private_peer_observer(void *unused,const struct ally_peer_candidate *p){
    (void)unused;++observed;
    assert(p->listener.owner_epoch==17&&p->original_peer.pid==getpid()&&ally_peer_current(p));
    if(replace_accepted>=0)assert(dup3(replace_accepted,p->accepted_fd,O_CLOEXEC)==p->accepted_fd);
    if(replace_peer>=0){replaced_peer_fd=p->peer_pidfd;assert(dup3(replace_peer,p->peer_pidfd,O_CLOEXEC)==p->peer_pidfd);}
    return true; /* even true must never reach allocation */
}
struct neutral_trans {int fd;};
static void _XSERVTransClose(struct neutral_trans *p){++closed;assert(close(p->fd)==0);}
static void extracted_hook(int curconn,int newconn){
    struct neutral_trans trans={newconn},*new_trans_conn=&trans;
#include "hook.inc"
    assert(false); /* no fallthrough */
}
static void peer_test(void){
    int f[2];assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,f)==0);
    struct ally_peer_candidate p;
    bool ok=ally_peer_open(f[0],&p);
#ifdef ALLY_TEST_MISSING_PIDFD
    assert(!ok);
#else
    assert(ok&&p.original_peer.pid==getpid()&&ally_peer_current(&p));
    int actual=(int)syscall(SYS_pidfd_open,getpid(),0);
    struct ally_fd_identity id;
    assert(actual>=0&&ally_pidfs_identity(actual,&id)&&ally_same(id,p.pidfs));
    assert(close(actual)==0);
    /* Actual inherited peer still identifies socketpair creator, not
     * current holder; observation must never imply title ownership. */
    pid_t child=fork();assert(child>=0);
    if(child==0){close(f[0]);_exit(write(f[1],"x",1)==1?0:1);}
    char byte;assert(read(f[0],&byte,1)==1&&byte=='x');
    int status;assert(waitpid(child,&status,0)==child&&WIFEXITED(status)&&WEXITSTATUS(status)==0);
    assert(ally_peer_current(&p)&&p.original_peer.pid==getpid());
    assert(ally_peer_close(&p));
    /* Explicit trusted-callback contract violation: a separately opened
     * pidfd for the SAME task aliases the pidfs inode, even with a
     * different open-file status flag. Inode checks cannot distinguish
     * that replacement. Both descriptors below are fixture-owned. */
    assert(ally_peer_open(f[0],&p));
    int original_flags=fcntl(p.peer_pidfd,F_GETFL);
    assert(original_flags>=0);
    actual=(int)syscall(SYS_pidfd_open,getpid(),(original_flags&O_NONBLOCK)?0:O_NONBLOCK);
    assert(actual>=0&&ally_pidfs_identity(actual,&id)&&ally_same(id,p.pidfs));
    int independent_flags=fcntl(actual,F_GETFL);
    assert(independent_flags>=0&&((independent_flags^original_flags)&O_NONBLOCK));
    int same_task_replacement=p.peer_pidfd;
    assert(dup3(actual,same_task_replacement,O_CLOEXEC)==same_task_replacement);
    assert(ally_peer_close(&p)); /* limitation, NOT replacement detection */
    assert(fcntl(same_task_replacement,F_GETFD)<0&&fcntl(actual,F_GETFD)==FD_CLOEXEC);
    assert(close(actual)==0);
    assert(ally_peer_open(f[0],&p));
    int replaced=p.peer_pidfd,other=memfd_create("neutral",MFD_CLOEXEC);
    assert(other>=0&&dup3(other,replaced,O_CLOEXEC)==replaced);
    assert(!ally_peer_close(&p)&&fcntl(replaced,F_GETFD)==FD_CLOEXEC);
    assert(close(replaced)==0&&close(other)==0);
#endif
    close(f[0]);close(f[1]);
}
static int path_test(int mode){
    char directory[]="/tmp/ally-accept-neutral.XXXXXX";
    assert(mkdtemp(directory));
    int listener=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0);
    if(listener<0&&errno==EPERM){rmdir(directory);return 77;}
    assert(listener>=0);
    struct sockaddr_un addr={.sun_family=AF_UNIX};
    int n=snprintf(addr.sun_path,sizeof(addr.sun_path),"%s/title.sock",directory);
    assert(n>0&&(size_t)n<sizeof(addr.sun_path));
    if(bind(listener,(struct sockaddr*)&addr,(socklen_t)(offsetof(struct sockaddr_un,sun_path)+n+1))<0){
        if(errno==EPERM){close(listener);rmdir(directory);return 77;}assert(false);
    }
    assert(listen(listener,1)==0);
    int client=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0);
    assert(client>=0&&connect(client,(struct sockaddr*)&addr,(socklen_t)(offsetof(struct sockaddr_un,sun_path)+n+1))==0);
    int accepted=accept4(listener,NULL,NULL,SOCK_CLOEXEC);assert(accepted>=0);
    stamp=(struct ally_listener_stamp){.fd=listener,.owner_epoch=17};
    assert(ally_identity(listener,&stamp.identity,true));
    int sentinel=memfd_create("neutral",MFD_CLOEXEC);assert(sentinel>=0);
    if(mode==1)replace_accepted=sentinel;
    if(mode==2)replace_peer=sentinel;
    extracted_hook(listener,accepted);
    assert(observed==1);
    if(mode==1){
        assert(closed==0&&fcntl(accepted,F_GETFD)==FD_CLOEXEC);
        close(accepted); /* fixture owns replacement */
    }else{
        assert(closed==1&&fcntl(accepted,F_GETFD)<0);
    }
    if(mode==2){assert(replaced_peer_fd>=0&&fcntl(replaced_peer_fd,F_GETFD)==FD_CLOEXEC);close(replaced_peer_fd);}
    /* After callback damage, no further callback; newly accepted transport
     * still closed normally. No client allocation, no listener close. */
    if(mode){
        int next_client=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0);
        assert(next_client>=0&&connect(next_client,(struct sockaddr*)&addr,(socklen_t)(offsetof(struct sockaddr_un,sun_path)+n+1))==0);
        int next=accept4(listener,NULL,NULL,SOCK_CLOEXEC);assert(next>=0);
        extracted_hook(listener,next);
        assert(observed==1&&fcntl(next,F_GETFD)<0);
        close(next_client);
    }
    assert(fcntl(listener,F_GETFD)==FD_CLOEXEC);
    close(sentinel);close(client);close(listener);
    assert(unlink(addr.sun_path)==0&&rmdir(directory)==0);
    return 0;
}
int main(int argc,char **argv){
    assert(argc==2);
    if(!strcmp(argv[1],"peer")){peer_test();return 0;}
    if(!strcmp(argv[1],"alias")){
        int a[2],b[2];assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,a)==0);
        assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,b)==0);
        extracted_hook(a[0],a[0]);assert(closed==0&&!observed&&fcntl(a[0],F_GETFD)==FD_CLOEXEC);
        extracted_hook(a[0],b[0]);assert(closed==1&&!observed&&fcntl(b[0],F_GETFD)<0);
        close(a[0]);close(a[1]);close(b[1]);return 0;
    }
    if(!strcmp(argv[1],"nonpath")){
        int a[2],b[2];assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,a)==0);
        assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,b)==0);
        extracted_hook(a[0],b[0]);assert(closed==1&&!observed&&fcntl(b[0],F_GETFD)<0);
        assert(fcntl(a[0],F_GETFD)==FD_CLOEXEC&&fcntl(b[1],F_GETFD)==FD_CLOEXEC);
        close(a[0]);close(a[1]);close(b[1]);return 0;
    }
    return path_test(atoi(argv[1]));
}
