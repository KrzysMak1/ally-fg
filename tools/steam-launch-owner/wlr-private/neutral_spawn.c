/* Standalone neutral fixture only. Never executes Xwayland. */
#include "fixture.c"
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>

#ifdef NDEBUG
#error "neutral assertions required"
#endif
#define CLOSE_RANGE_CLOEXEC_FLAG 4u
enum { CHILD_ROLES=5, OK=0, STALE=1, EXEC_REFUSED=2, TIMED_OUT=3, WRONG_ARGV=4, WRONG_ENV=5 };
struct ids { uint64_t dev, ino; };
static int64_t ms(void) {
    struct timespec t;
    assert(clock_gettime(CLOCK_MONOTONIC,&t)==0);
    return (int64_t)t.tv_sec*1000+t.tv_nsec/1000000;
}
static bool number(const char *text, int *out) {
    char *end=NULL;
    errno=0;
    long n=strtol(text,&end,10);
    if(errno||!text[0]||*end||n<3||n>INT32_MAX)return false;
    char exact[16];
    snprintf(exact,sizeof(exact),"%ld",n);
    if(strcmp(exact,text))return false;
    *out=(int)n;return true;
}
static bool allowed(int fd,const int roles[CHILD_ROLES]) {
    for(int i=0;i<CHILD_ROLES;i++)if(fd==roles[i])return true;
    return false;
}
static int neutral_child(int argc,char **argv,char **envp) {
    const char *exact[]={"/usr/bin/Xwayland",":42","-rootless","-terminate","-nolisten","tcp",
                        "-listenfd",NULL,"-auth",NULL,"-displayfd",NULL,"-wm",NULL};
    if(argc!=14||!envp[0]||envp[1]||strncmp(envp[0],"WAYLAND_SOCKET=",15))return 20;
    for(int i=0;i<14;i++)if(exact[i]&&strcmp(argv[i],exact[i]))return 21;
    int roles[CHILD_ROLES];
    if(!number(argv[7],&roles[LISTEN])||strncmp(argv[9],"/proc/self/fd/",14)||
       !number(argv[9]+14,&roles[AUTH])||!number(envp[0]+15,&roles[WAYLAND])||
       !number(argv[13],&roles[WM])||!number(argv[11],&roles[NOTIFY]))return 22;
    struct ids report[CHILD_ROLES];
    for(int i=0;i<CHILD_ROLES;i++){
        struct stat st;
        if(fstat(roles[i],&st)||fcntl(roles[i],F_GETFD)!=0)return 23;
        for(int j=0;j<i;j++)if(roles[i]==roles[j])return 24;
        report[i]=(struct ids){(uint64_t)st.st_dev,(uint64_t)st.st_ino};
    }
    /* Every surviving nonstdio descriptor must be an intended role.
     * The directory used for enumeration is opened after exec. */
    DIR *dir=opendir("/proc/self/fd");
    if(!dir)return 25;
    unsigned count=0;struct dirent *entry;
    while((entry=readdir(dir))){
        if(entry->d_name[0]=='.')continue;
        int fd=-1;
        if(!number(entry->d_name,&fd)){if(strcmp(entry->d_name,"0")&&strcmp(entry->d_name,"1")&&strcmp(entry->d_name,"2"))return 26;continue;}
        if(fd==dirfd(dir))continue;
        if(++count>CHILD_ROLES||!allowed(fd,roles))return 27;
    }
    if(closedir(dir)||count!=CHILD_ROLES)return 28;
    if((!stream(roles[LISTEN],true)&&!stream(roles[LISTEN],false))||
       !auth_shape(roles[AUTH],"42")||!stream(roles[WAYLAND],false)||!stream(roles[WM],false))return 29;
    /* Fixed neutral identity receipt and display notification, no cookie
     * payload, no Wayland/X11 protocol, no user content. */
    if(write(roles[WM],report,sizeof(report))!=(ssize_t)sizeof(report))return 30;
    if(write(roles[NOTIFY],"42\n",3)!=3)return 31;
    return 0;
}
static bool read_exact(int fd,int pidfd,void *output,size_t size,int64_t end){
    unsigned char *p=output;
    while(size){
        int64_t left=end-ms();
        if(left<=0)return false;
        struct pollfd f[2]={{fd,POLLIN,0},{pidfd,POLLIN,0}};
        int ret=poll(f,2,(int)left);
        if(ret<0&&errno==EINTR)continue;
        if(ret<=0||!(f[0].revents&POLLIN))return false;
        /* If both became ready, consume bytes before treating exit as
         * terminal; a short/absent receipt still fails closed. */
        ssize_t got=read(fd,p,size);
        if(got<0&&(errno==EINTR||errno==EAGAIN))continue;
        if(got<=0)return false;
        p+=got;size-=(size_t)got;
    }
    return ms()<end;
}
static bool plan_current(const struct private_input *in,const struct private_plan *p,bool strict){
    if(!p||in->owner!=getpid()||!in->spent||in->quarantined||strcmp(p->display,":42"))return false;
    for(int i=0;i<ROLES;i++){
        struct stat a,b;
        if(fstat(in->fd[i],&a)||fstat(p->fd[i],&b)||!same(&a,&in->expected[i])||
           !same(&b,&p->held[i])||!same(&a,&b)||!plan_flags(in->fd[i],i)||!plan_flags(p->fd[i],i)||
           p->fd[i]==in->fd[i])return false;
        for(int j=0;j<i;j++)if(same(&b,&p->held[j]))return false;
    }
    if(pathname(in,p)!=strict||!auth_shape(p->fd[AUTH],"42")||
       !stream(p->fd[WAYLAND],false)||!stream(p->fd[WM],false))return false;
    int l,a,w,n,m;
    if(!number(p->listener,&l)||strncmp(p->auth,"/proc/self/fd/",14)||!number(p->auth+14,&a)||
       strncmp(p->wayland,"WAYLAND_SOCKET=",15)||!number(p->wayland+15,&w)||
       !number(p->notify,&n)||!number(p->wm,&m)||l!=p->fd[LISTEN]||a!=p->fd[AUTH]||
       w!=p->fd[WAYLAND]||n!=p->fd[NOTIFY]||m!=p->fd[WM])return false;
    const char *args[]={"/usr/bin/Xwayland",":42","-rootless","-terminate","-nolisten","tcp",
          "-listenfd",p->listener,"-auth",p->auth,"-displayfd",p->notify,"-wm",p->wm};
    for(size_t i=0;i<sizeof(args)/sizeof(*args);i++)if(!p->argv[i]||strcmp(p->argv[i],args[i]))return false;
    return !p->argv[14]&&!p->argv[15]&&p->envp[0]==p->wayland&&!p->envp[1];
}
/* Direct child, exclusive reaper, no descendants in fixed test. */
static bool reap(pid_t pid,int64_t end,int *status){
    do {
        pid_t ret=waitpid(pid,status,WNOHANG);
        if(ret==pid)return true;
        if(ret<0&&errno!=EINTR)return false;
        if(ms()>=end)return false;
        poll(NULL,0,1);
    } while(ms()<end);
    return false;
}
/* Only the fixed single-thread parent owns this direct child. SIGCHLD
 * was reset before fork, so waitpid returning zero anchors a live/unreaped
 * child; ECHILD or a completed reap never permits a numeric signal. This
 * recovery is a refusal, not a substitute for pidfd-qualified success. */
static bool stop_owned_on_pidfd_error(pid_t pid){
    int status=0;
    const int64_t end=ms()+1000;
    do {
        pid_t ret=waitpid(pid,&status,WNOHANG);
        if(ret==pid)return true;
        if(ret==0){
            if(kill(pid,SIGKILL)<0&&errno!=ESRCH)return false;
            return reap(pid,end,&status);
        }
        if(errno!=EINTR)return false;
    } while(ms()<end);
    return false;
}
static int spawn_once(const struct private_input *in,const struct private_plan *p,bool strict,
                      int notify_read,int wm_read,int self,int nullfd,int fault,bool *spent) {
    if(*spent)return STALE;
    *spent=true;
    struct stat notification,executable;
    if(!plan_current(in,p,strict)||fstat(notify_read,&notification)||
       !same(&notification,&p->held[NOTIFY])||
       fcntl(notify_read,F_GETFD)!=FD_CLOEXEC||
       (fcntl(notify_read,F_GETFL)&(O_ACCMODE|O_NONBLOCK))!=O_NONBLOCK||
       !stream(wm_read,false)||fcntl(wm_read,F_GETFD)!=FD_CLOEXEC||
       !(fcntl(wm_read,F_GETFL)&O_NONBLOCK)||fstat(self,&executable)||
       !S_ISREG(executable.st_mode)||executable.st_uid!=getuid()||
       (executable.st_mode&0022)||fcntl(self,F_GETFD)!=FD_CLOEXEC)return STALE;
    for(int i=0;i<ROLES;i++)if(notify_read==p->fd[i]||wm_read==p->fd[i]||
              self==p->fd[i]||nullfd==p->fd[i])return STALE; /* no fork */
    const int64_t deadline=ms()+1000;
    pid_t pid=fork();
    assert(pid>=0);
    if(!pid){
        /* Child-only descriptor operations. No parent FD flag changes. */
        if(dup2(nullfd,0)<0||dup2(nullfd,1)<0||dup2(nullfd,2)<0||
           syscall(SYS_close_range,3u,~0u,CLOSE_RANGE_CLOEXEC_FLAG)<0)_exit(125);
        for(int i=0;i<CHILD_ROLES;i++)if(fcntl(p->fd[i],F_SETFD,0))_exit(125);
        if(fault==TIMED_OUT){poll(NULL,0,5000);_exit(124);}
        /* Pin the running fixture itself by FD. Fault uses the disposable
         * non-executable /dev/null FD, never an externally chosen binary. */
        syscall(SYS_execveat,fault==EXEC_REFUSED?nullfd:self,"",p->argv,p->envp,AT_EMPTY_PATH);
        _exit(126);
    }
    int pidfd=(int)syscall(SYS_pidfd_open,pid,0);
    if(pidfd<0){
        assert(stop_owned_on_pidfd_error(pid));return STALE;
    }
    struct ids actual[CHILD_ROLES];
    char ready[3];
    bool got=read_exact(wm_read,pidfd,actual,sizeof(actual),deadline)&&
        read_exact(notify_read,pidfd,ready,sizeof(ready),deadline)&&!memcmp(ready,"42\n",3);
    int status=0;
    bool retired=reap(pid,deadline,&status);
    if(!retired){
        if(syscall(SYS_pidfd_send_signal,pidfd,SIGKILL,NULL,0)<0&&errno!=ESRCH){
            assert(stop_owned_on_pidfd_error(pid));
            assert(close(pidfd)==0);
            return STALE;
        }
        assert(reap(pid,ms()+1000,&status));
    }
    assert(close(pidfd)==0);
    if(!retired||ms()>=deadline)return TIMED_OUT;
    if(!got||!WIFEXITED(status)||WEXITSTATUS(status))return EXEC_REFUSED;
    for(int i=0;i<CHILD_ROLES;i++)if(actual[i].dev!=(uint64_t)p->held[i].st_dev||
        actual[i].ino!=(uint64_t)p->held[i].st_ino)return STALE;
    return OK;
}
static int placeholder(void){
    int fd=memfd_create("neutral",MFD_CLOEXEC|MFD_ALLOW_SEALING);
    assert(fd>=0&&fchmod(fd,0600)==0);
    char host[256]={0};assert(gethostname(host,sizeof(host))==0);
    unsigned char h[320]={1,0};size_t pos=2;
    const char *fields[]={host,"42","MIT-MAGIC-COOKIE-1"};
    for(int i=0;i<3;i++){size_t n=strlen(fields[i]);assert(n<=255&&pos+n+4<=sizeof(h));h[pos++]=0;h[pos++]=(unsigned char)n;memcpy(h+pos,fields[i],n);pos+=n;}
    h[pos++]=0;h[pos++]=16;
    assert(write(fd,h,pos)==(ssize_t)pos&&ftruncate(fd,(off_t)pos+16)==0&&seal_placeholder(fd)==0);
    char path[48];snprintf(path,sizeof(path),"/proc/self/fd/%d",fd);
    int rd=open(path,O_RDONLY|O_CLOEXEC);assert(rd>=0&&close(fd)==0);return rd;
}
int main(int argc,char **argv,char **envp){
    if(argc==14&&!strcmp(argv[0],"/usr/bin/Xwayland"))return neutral_child(argc,argv,envp);
    assert(argc==3);
    /* Inherited SIG_IGN (and any no-child-wait configuration) must not
     * silently auto-reap our future child and permit PID reuse. This
     * standalone parent is single-threaded and solely owns waitpid. */
    struct sigaction action={0},current={0};
    action.sa_handler=SIG_DFL;
    assert(sigemptyset(&action.sa_mask)==0&&sigaction(SIGCHLD,&action,NULL)==0&&
           sigaction(SIGCHLD,NULL,&current)==0&&current.sa_handler==SIG_DFL&&
           !(current.sa_flags&SA_NOCLDWAIT));
    bool strict=!strcmp(argv[1],"--strict");
    assert(strict||!strcmp(argv[1],"--formatter-only"));
    int fault=atoi(argv[2]);assert(fault>=0&&fault<=WRONG_ENV);
    char temp[]="/tmp/ally-x11-neutral.XXXXXX";
    assert(mkdtemp(temp));
    int dir=open(temp,O_DIRECTORY|O_CLOEXEC|O_NOFOLLOW),node=-1;
    assert(dir>=0);
    int lp[2]={-1,-1};
    if(strict){
        lp[0]=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC|SOCK_NONBLOCK,0);
        if(lp[0]<0&&errno==EPERM){close(dir);rmdir(temp);return 77;}
        assert(lp[0]>=0);
        struct sockaddr_un addr={.sun_family=AF_UNIX};
        int n=snprintf(addr.sun_path,sizeof(addr.sun_path),"/proc/self/fd/%d/title-x11.sock",dir);
        assert(n>0&&(size_t)n<sizeof(addr.sun_path));
        if(bind(lp[0],(struct sockaddr*)&addr,(socklen_t)(offsetof(struct sockaddr_un,sun_path)+n+1))<0){
            if(errno==EPERM){close(lp[0]);close(dir);rmdir(temp);return 77;}assert(false);
        }
        assert(fchmodat(dir,"title-x11.sock",0600,0)==0&&listen(lp[0],8)==0);
        node=openat(dir,"title-x11.sock",O_PATH|O_CLOEXEC|O_NOFOLLOW);
    }else{
        assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_NONBLOCK|SOCK_CLOEXEC,0,lp)==0);
        node=memfd_create("neutral-node",MFD_CLOEXEC);
    }
    assert(node>=0);
    int wl[2],wm[2],np[2];
    assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,wl)==0);
    assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,wm)==0);
    assert(fcntl(wm[1],F_SETFL,O_NONBLOCK)==0&&pipe2(np,O_CLOEXEC|O_NONBLOCK)==0);
    int auth=placeholder(),self=open("/proc/self/exe",O_PATH|O_CLOEXEC),nullfd=open("/dev/null",O_RDWR|O_CLOEXEC);
    int unrelated=open("/dev/null",O_RDONLY); /* deliberate ambient inheritable sentinel */
    assert(self>=3&&nullfd>=3&&unrelated>=3&&fcntl(unrelated,F_GETFD)==0);
    struct private_input in={.owner=getpid(),.display=42,.fd={lp[0],auth,wl[0],wm[0],np[1],dir,node}};
    for(int i=0;i<ROLES;i++)assert(fstat(in.fd[i],&in.expected[i])==0);
    struct private_plan *p=ally_private_plan_create(&in);
    if(!strict){assert(!p&&in.spent&&!in.quarantined);p=neutral_arguments(&in);}
    assert(p&&in.spent&&!in.quarantined);
    assert(!ally_private_plan_create(&in)); /* spent original input */
    int original_flags[ROLES],duplicate_flags[ROLES];
    for(int i=0;i<ROLES;i++){original_flags[i]=fcntl(in.fd[i],F_GETFL);duplicate_flags[i]=fcntl(p->fd[i],F_GETFL);}
    int replaced=-1;
    if(fault==STALE){replaced=p->fd[NOTIFY];assert(dup3(unrelated,replaced,O_CLOEXEC)==replaced);}
    if(fault==WRONG_ARGV)p->argv[2]="-other";
    if(fault==WRONG_ENV)p->envp[1]="UNRELATED=neutral";
    bool spent=false;
    int result=spawn_once(&in,p,strict,np[0],wm[1],self,nullfd,fault,&spent);
    assert(spent&&spawn_once(&in,p,strict,np[0],wm[1],self,nullfd,OK,&spent)==STALE);
    assert(result==(fault>=WRONG_ARGV?STALE:fault)&&fcntl(unrelated,F_GETFD)==0);
    for(int i=0;i<ROLES;i++){
        assert(plan_flags(in.fd[i],i)&&fcntl(in.fd[i],F_GETFL)==original_flags[i]);
        if(p->fd[i]!=replaced)assert(plan_flags(p->fd[i],i)&&fcntl(p->fd[i],F_GETFL)==duplicate_flags[i]);
    }
    assert(ally_private_plan_destroy(&p)==(fault!=STALE)&&!p);
    if(replaced>=0){assert(fcntl(replaced,F_GETFD)==FD_CLOEXEC);close(replaced);}
    close(np[1]);close(wm[0]); /* only after actual child retirement */
    char extra;
    assert(read(np[0],&extra,1)==0&&read(wm[1],&extra,1)==0);
    close(np[0]);close(wm[1]);close(wl[0]);close(wl[1]);close(lp[0]);if(lp[1]>=0)close(lp[1]);
    close(auth);close(node);close(nullfd);close(self);close(unrelated);
    if(strict)assert(unlinkat(dir,"title-x11.sock",0)==0);
    close(dir);assert(rmdir(temp)==0);
    printf("neutral child fixture: %s case=%d outcome=%d, no Xwayland launch\n",argv[1],fault,result);
    return 0;
}
