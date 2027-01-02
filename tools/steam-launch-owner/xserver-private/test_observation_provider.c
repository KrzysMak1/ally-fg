#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <dirent.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <string.h>
#include <stddef.h>
#include <fcntl.h>
#include <unistd.h>

/* The restricted cloud disallows pathname creation. Only in neutral shape
 * mode, the fixture substitutes listener shape/local address; actual
 * connected socket, accepted peer pidfd, creator identity and AXO1 wire
 * remain real. Strict mode never applies those substitutions. */
static int fake_listener=-1,fake_accepted=-1;
static int fixture_getsockopt(int fd,int level,int name,void *out,socklen_t *size){
    if(fd==fake_listener&&level==SOL_SOCKET&&name==SO_ACCEPTCONN&&*size==sizeof(int)){
        *(int*)out=1;return 0;
    }
    return getsockopt(fd,level,name,out,size);
}
static int fixture_getsockname(int fd,struct sockaddr *out,socklen_t *size){
    if(fd==fake_listener||fd==fake_accepted){
        struct sockaddr_un addr={.sun_family=AF_UNIX,.sun_path="/private/neutral-title.sock"};
        socklen_t len=(socklen_t)(offsetof(struct sockaddr_un,sun_path)+strlen(addr.sun_path)+1);
        assert(*size>=len);memcpy(out,&addr,len);*size=len;return 0;
    }
    return getsockname(fd,out,size);
}
#define getsockopt fixture_getsockopt
#define getsockname fixture_getsockname
#include "observation_provider.c"
#undef getsockopt
#undef getsockname

static unsigned closed;
struct neutral_trans {int fd;};
static void _XSERVTransClose(struct neutral_trans *p){++closed;assert(close(p->fd)==0);}
static void extracted_hook(int curconn,int newconn){
    struct neutral_trans trans={newconn},*new_trans_conn=&trans;
#include "hook.inc"
    assert(false);
}
static size_t open_fds(void){
    DIR *d=opendir("/proc/self/fd");assert(d);size_t n=0;
    while(readdir(d))++n;
    assert(closedir(d)==0);return n;
}
static void *foreign(void *opaque){
    struct ally_listener_stamp stamp;
    assert(!ally_private_listener_snapshot(NULL,&stamp));
    assert(!ally_private_observation_revoke());
    assert(!ally_private_observation_init(opaque));
    return NULL;
}
static struct ally_observation_config config_for(int listener,int control){
    struct stat s;
    struct ally_observation_config config={.sender_pid=getpid(),.listener={.fd=listener,.owner_epoch=17},.control_fd=control};
    assert(ally_identity(listener,&config.listener.identity,true));
    assert(fstat(control,&s)==0);config.control_identity=(struct axo_identity){s.st_dev,s.st_ino};
    config.original_creator=(struct ally_ucred){getpid(),getuid(),getgid()};
    return config;
}
static void child_case(int listener,int accepted,int control,const char *mode,const struct ally_observation_config *parent_config){
    struct ally_listener_stamp observed;
    assert(!ally_private_listener_snapshot(NULL,&observed));
    /* Independent stamps came from the parent creator before fork. The
     * neutral trusted child explicitly binds its own PID; no real exec. */
    struct ally_observation_config config=*parent_config;
    config.sender_pid=getpid();
    struct ally_observation_config valid=config;
    size_t before=open_fds();
    const int lf=fcntl(listener,F_GETFL),cf=fcntl(control,F_GETFL);
    bool bad=!strcmp(mode,"listener")||!strcmp(mode,"creator")||!strcmp(mode,"sender")||!strcmp(mode,"control");
    if(!strcmp(mode,"listener"))config.listener.identity.ino++;
    if(!strcmp(mode,"creator"))config.original_creator.pid++;
    if(!strcmp(mode,"sender"))config.sender_pid++;
    if(!strcmp(mode,"control"))config.control_identity.ino++;
    assert(ally_private_observation_init(&config)==!bad);
    assert(!ally_private_observation_init(&valid)); /* one-shot process claim */
    if(bad){
        assert(provider.sender.terminal);
        assert(!ally_private_listener_snapshot(NULL,&observed));
        assert(open_fds()==before);
    }else{
        assert(open_fds()==before+1); /* exclusively owned creator pidfd */
        assert(ally_private_listener_snapshot(NULL,&observed)&&observed.fd==listener&&observed.owner_epoch==17);
    }
    if(!strcmp(mode,"foreign")){
        pthread_t thread;assert(pthread_create(&thread,NULL,foreign,&valid)==0&&pthread_join(thread,NULL)==0);
        pid_t forked=fork();assert(forked>=0);
        if(!forked){foreign(&valid);_exit(0);}
        int status;assert(waitpid(forked,&status,0)==forked&&WIFEXITED(status)&&WEXITSTATUS(status)==0);
        assert(ally_private_listener_snapshot(NULL,&observed));
    }
    if(!strcmp(mode,"revoke")){
        assert(ally_private_observation_revoke()&&!ally_private_listener_snapshot(NULL,&observed));
        assert(open_fds()==before);
    }
    if(!strcmp(mode,"sendfail")){
        /* Caller-owned neutral transport fault, not provider modification. */
        assert(shutdown(control,SHUT_WR)==0);
    }
    if(!strcmp(mode,"flags"))assert(fcntl(listener,F_SETFL,lf&~O_NONBLOCK)==0);
    if(!strcmp(mode,"creatorflags"))assert(fcntl(provider.creator_fd,F_SETFD,0)==0);
    int replacement=-1;
    if(!strcmp(mode,"creatorfd")){
        /* Deliberate trusted-contract violation: prove a changed numeric
         * creator FD isn't closed as if it were the original pidfd. */
        int other=open("/dev/null",O_RDONLY|O_CLOEXEC);assert(other>=0);
        replacement=provider.creator_fd;
        assert(dup3(other,replacement,O_CLOEXEC)==replacement&&close(other)==0);
    }
    extracted_hook(listener,accepted);
    assert(closed==1&&fcntl(accepted,F_GETFD)<0); /* always refuse original */
    bool expected=!bad&&strcmp(mode,"revoke")&&strcmp(mode,"sendfail")&&strcmp(mode,"flags")&&strcmp(mode,"creatorfd")&&strcmp(mode,"creatorflags");
    assert(ally_private_listener_snapshot(NULL,&observed)==expected);
    if(!strcmp(mode,"sendfail")){
        assert(!ally_private_listener_snapshot(NULL,&observed));
        /* A fresh, distinct neutral accepted attempt still refuses without
         * reopening sequence/sender state after the failed send. */
        int next[2];assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,next)==0);
        fake_accepted=next[0];extracted_hook(listener,next[0]);
        assert(closed==2&&fcntl(next[0],F_GETFD)<0&&close(next[1])==0);
    }
    if(replacement>=0){
        assert(!ally_private_observation_revoke()&&fcntl(replacement,F_GETFD)==FD_CLOEXEC);
        assert(close(replacement)==0); /* fixture owns replacement */
    }else if(!strcmp(mode,"creatorflags"))assert(!ally_private_observation_revoke());
    else assert(ally_private_observation_revoke());
    assert(!ally_private_listener_snapshot(NULL,&observed));
    if(!strcmp(mode,"flags")){
        assert(fcntl(listener,F_GETFL)==(lf&~O_NONBLOCK)); /* no provider repair */
        assert(fcntl(listener,F_SETFL,lf)==0); /* restore only fixture flag */
    }
    assert(open_fds()==before-1); /* original accepted closed, creator fd retired */
    assert(fcntl(listener,F_GETFL)==lf&&fcntl(control,F_GETFL)==cf&&
           fcntl(listener,F_GETFD)==FD_CLOEXEC&&fcntl(control,F_GETFD)==FD_CLOEXEC);
    assert(close(listener)==0&&close(control)==0);
}
static void receive_one(int fd,pid_t sender,int peer,bool expected){
    struct pollfd poller={fd,POLLIN|POLLHUP,0};assert(poll(&poller,1,2000)>0);
    unsigned char wire[16];
    union {struct cmsghdr align;unsigned char bytes[CMSG_SPACE(sizeof(int))+CMSG_SPACE(sizeof(struct ucred))];} c={0};
    struct iovec iov={wire,sizeof(wire)};
    struct msghdr msg={.msg_iov=&iov,.msg_iovlen=1,.msg_control=c.bytes,.msg_controllen=sizeof(c.bytes)};
    ssize_t n=recvmsg(fd,&msg,MSG_CMSG_CLOEXEC);
    if(!expected){assert(n==0);return;}
    const unsigned char expected_wire[16]={'A','X','O','1',1,0,0,0,1};
    assert(n==16&&!(msg.msg_flags&(MSG_TRUNC|MSG_CTRUNC))&&!memcmp(wire,expected_wire,16));
    int right=-1;unsigned rights=0,credentials=0;
    for(struct cmsghdr *h=CMSG_FIRSTHDR(&msg);h;h=CMSG_NXTHDR(&msg,h)){
        assert(h->cmsg_level==SOL_SOCKET);
        if(h->cmsg_type==SCM_RIGHTS){assert(h->cmsg_len==CMSG_LEN(sizeof(int)));memcpy(&right,CMSG_DATA(h),sizeof(right));++rights;}
        else if(h->cmsg_type==SCM_CREDENTIALS){
            struct ucred actual;assert(h->cmsg_len==CMSG_LEN(sizeof(actual)));memcpy(&actual,CMSG_DATA(h),sizeof(actual));
            assert(actual.pid==sender&&actual.uid==getuid()&&actual.gid==getgid());++credentials;
        }else assert(false);
    }
    assert(right>=3&&rights==1&&credentials==1&&fcntl(right,F_GETFD)==FD_CLOEXEC);
    /* Original accepted Xtrans FD has been closed. Receiver-owned duplicate
     * remains independently live; only fixture peer verifies pending byte. */
    char byte;assert(read(right,&byte,1)==1&&byte=='X');assert(close(right)==0);
    assert(recv(peer,&byte,1,0)==0);
    assert(recv(fd,&byte,1,0)==0); /* no second packet or acknowledgement */
}
int main(int argc,char **argv){
    assert(argc==3);bool strict=!strcmp(argv[1],"strict");const char *mode=argv[2];
    size_t before=open_fds();int lp[2]={-1,-1},accepted[2],ctrl[2];
    char directory[]="/tmp/ally-provider-neutral.XXXXXX";char socket_path[sizeof(((struct sockaddr_un*)0)->sun_path)]={0};
    if(strict){
        assert(mkdtemp(directory));lp[0]=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC|SOCK_NONBLOCK,0);
        if(lp[0]<0&&errno==EPERM){rmdir(directory);return 77;}
        assert(lp[0]>=0);
        struct sockaddr_un address={.sun_family=AF_UNIX};
        int n=snprintf(address.sun_path,sizeof(address.sun_path),"%s/title.sock",directory);assert(n>0&&(size_t)n<sizeof(address.sun_path));
        strcpy(socket_path,address.sun_path);
        if(bind(lp[0],(struct sockaddr*)&address,(socklen_t)(offsetof(struct sockaddr_un,sun_path)+n+1))<0){
            if(errno==EPERM){close(lp[0]);rmdir(directory);return 77;}assert(false);
        }
        assert(listen(lp[0],1)==0);
        accepted[1]=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0);
        assert(accepted[1]>=0&&connect(accepted[1],(struct sockaddr*)&address,(socklen_t)(offsetof(struct sockaddr_un,sun_path)+n+1))==0);
        accepted[0]=accept4(lp[0],NULL,NULL,SOCK_CLOEXEC);assert(accepted[0]>=0);
    }else{
        assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_NONBLOCK|SOCK_CLOEXEC,0,lp)==0);
        assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,accepted)==0);
        fake_listener=lp[0];fake_accepted=accepted[0];
    }
    assert(socketpair(AF_UNIX,SOCK_SEQPACKET|SOCK_CLOEXEC,0,ctrl)==0);
    int enabled=1;assert(setsockopt(ctrl[0],SOL_SOCKET,SO_PASSCRED,&enabled,sizeof(enabled))==0);
    assert(fcntl(ctrl[1],F_SETFL,O_NONBLOCK)==0);
    assert(write(accepted[1],"X",1)==1);
    const struct ally_observation_config config=config_for(lp[0],ctrl[1]);
    pid_t pid=fork();assert(pid>=0);
    if(!pid){
        close(ctrl[0]);close(accepted[1]);if(lp[1]>=0)close(lp[1]);
        child_case(lp[0],accepted[0],ctrl[1],mode,&config);_exit(0);
    }
    assert(close(ctrl[1])==0&&close(accepted[0])==0&&close(lp[0])==0);
    if(lp[1]>=0)assert(close(lp[1])==0);
    bool expected=!strcmp(mode,"normal")||!strcmp(mode,"foreign");
    receive_one(ctrl[0],pid,accepted[1],expected);
    int status;assert(waitpid(pid,&status,0)==pid&&WIFEXITED(status)&&WEXITSTATUS(status)==0);
    assert(close(ctrl[0])==0&&close(accepted[1])==0);
    if(strict){assert(unlink(socket_path)==0&&rmdir(directory)==0);}
    assert(open_fds()==before);return 0;
}
