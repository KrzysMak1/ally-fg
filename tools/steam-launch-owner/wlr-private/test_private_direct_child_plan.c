/* Separate neutral self-exec only, no Xwayland. Reuse exact tested plan
 * fixture's fixed-role helpers (not its executable entry point). */
#define main prior_neutral_main
#include "neutral_spawn.c"
#undef main
#ifndef ALLY_DIRECT_STRICT_BUILD
#define ALLY_DIRECT_PLAN_NEUTRAL_FIXTURE
#endif
#include "private_direct_child_plan.inc"
#include <wayland-client.h>

static void sync_done(void *data,struct wl_callback *callback,uint32_t serial) {
    (void)serial;*(bool *)data=true;wl_callback_destroy(callback);
}
static const struct wl_callback_listener sync_cb={.done=sync_done};
static uint64_t start_ticks(pid_t pid) {
    char path[64],buf[4096];snprintf(path,sizeof(path),"/proc/%ld/stat",(long)pid);
    FILE *f=fopen(path,"r");assert(f&&fgets(buf,sizeof(buf),f));assert(!fclose(f));
    char *p=strrchr(buf,')');assert(p&&p[1]==' ');p+=2;
    for(int field=3;field<22;++field){p=strchr(p,' ');assert(p);++p;}
    return strtoull(p,NULL,10);
}
static int bridge_child(int argc,char **argv,char **envp) {
    int roles[CHILD_ROLES];
    const char *exact[]={"/usr/bin/Xwayland",":42","-rootless","-terminate","-nolisten","tcp",
                         "-listenfd",NULL,"-auth",NULL,"-displayfd",NULL,"-wm",NULL};
    assert(argc==14&&envp[0]&&!envp[1]&&!strncmp(envp[0],"WAYLAND_SOCKET=",15));
    for(int i=0;i<14;++i)if(exact[i])assert(!strcmp(argv[i],exact[i]));
    assert(number(argv[7],&roles[LISTEN])&&!strncmp(argv[9],"/proc/self/fd/",14)&&
           number(argv[9]+14,&roles[AUTH])&&number(envp[0]+15,&roles[WAYLAND])&&
           number(argv[13],&roles[WM])&&number(argv[11],&roles[NOTIFY]));
    for(int i=0;i<CHILD_ROLES;++i){
        assert(fcntl(roles[i],F_GETFD)==0);
        for(int j=0;j<i;++j)assert(roles[i]!=roles[j]);
    }
    DIR *dir=opendir("/proc/self/fd");assert(dir);unsigned count=0;struct dirent *entry;
    while((entry=readdir(dir))){
        if(entry->d_name[0]=='.')continue;
        int fd=-1;
        if(!number(entry->d_name,&fd)){assert(!strcmp(entry->d_name,"0")||!strcmp(entry->d_name,"1")||!strcmp(entry->d_name,"2"));continue;}
        if(fd==dirfd(dir))continue;
        assert(allowed(fd,roles));++count;
    }
    assert(!closedir(dir)&&count==CHILD_ROLES);
    int w=roles[WAYLAND],m=roles[WM],n=roles[NOTIFY];
    struct wl_display *d=wl_display_connect_to_fd(w);assert(d);
    bool synced=false;struct wl_callback *c=wl_display_sync(d);
    assert(c&&!wl_callback_add_listener(c,&sync_cb,&synced));
    assert(wl_display_flush(d)>=0&&write(m,"R",1)==1);
    while(!synced)if(wl_display_dispatch(d)<0){wl_display_disconnect(d);return 0;}
    /* The synthetic mode arrives over private WM socket after exact
     * independent parent binds this child, not from altered launch argv. */
    char mode;assert(read(m,&mode,1)==1);
    if(mode=='G')assert(write(n,"4",1)==1&&write(n,"2\n",2)==2);
    if(mode=='E')assert(write(n,"42\nX",4)==4);
    if(mode=='S')assert(write(n,"42",2)==2);
    if(mode!='T')assert(close(n)==0);
    char q;ssize_t got=read(m,&q,1);assert(got==0||(got==1&&q=='Q'));
    wl_display_disconnect(d);return 0;
}
static void run_bridge(bool strict,int fault) {
    struct sigaction action={0};action.sa_handler=SIG_DFL;
    assert(!sigemptyset(&action.sa_mask)&&!sigaction(SIGCHLD,&action,NULL));
    char temp[]="/tmp/ally-direct-plan.XXXXXX";assert(mkdtemp(temp));
    int dir=open(temp,O_DIRECTORY|O_CLOEXEC|O_NOFOLLOW),node=-1;
    int lp[2]={-1,-1};assert(dir>=3);
    if(strict) {
        lp[0]=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC|SOCK_NONBLOCK,0);
        if(lp[0]<0&&errno==EPERM){close(dir);rmdir(temp);exit(77);}assert(lp[0]>=3);
        struct sockaddr_un a={.sun_family=AF_UNIX};
        int k=snprintf(a.sun_path,sizeof(a.sun_path),"/proc/self/fd/%d/title-x11.sock",dir);
        assert(k>0&&(size_t)k<sizeof(a.sun_path));
        if(bind(lp[0],(struct sockaddr*)&a,(socklen_t)(offsetof(struct sockaddr_un,sun_path)+k+1))) {
            if(errno==EPERM){close(lp[0]);close(dir);rmdir(temp);exit(77);}assert(false);
        }
        assert(!fchmodat(dir,"title-x11.sock",0600,0)&&!listen(lp[0],8));
        node=openat(dir,"title-x11.sock",O_PATH|O_CLOEXEC|O_NOFOLLOW);
    }else{
        assert(!socketpair(AF_UNIX,SOCK_STREAM|SOCK_NONBLOCK|SOCK_CLOEXEC,0,lp));
        node=memfd_create("neutral-node",MFD_CLOEXEC);
    }
    int wm[2],np[2];assert(node>=3&&!socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,wm)&&
                              !pipe2(np,O_CLOEXEC|O_NONBLOCK));
    int auth=placeholder(),self=open("/proc/self/exe",O_PATH|O_CLOEXEC);
    int nullfd=open("/dev/null",O_RDWR|O_CLOEXEC);
    assert(self>=3&&nullfd>=3);
    struct private_input input={.owner=getpid(),.display=42,.fd={lp[0],auth,-1,wm[0],np[1],dir,node}};
    for(int i=0;i<ROLES;++i)if(i!=WAYLAND)assert(!fstat(input.fd[i],&input.expected[i]));
    struct wl_display *display=wl_display_create();assert(display);
    struct direct_plan p={0};
    if(strict)assert(direct_prepare(&p,&input,display,17));
    else {
#ifdef ALLY_DIRECT_STRICT_BUILD
        assert(false);
#else
        struct direct_plan rejected={0};
        assert(!direct_prepare(&rejected,&input,display,17)&&rejected.terminal&&!rejected.wl.client);
        assert(direct_prepare_input(&p,&input,display,17));
        /* Explicitly prove real preparation fails on synthetic unnamed
         * listener, then test only same identity/argv/FD bridge machinery. */
        assert(!ally_private_plan_create(&p.input)&&p.input.spent&&!p.input.quarantined);
        p.plan=neutral_arguments(&p.input);p.formatter_only=true;assert(p.plan);
#endif
    }
    assert(input.fd[WAYLAND]==-1&&!input.spent&&!input.quarantined);
    const struct private_plan *plan=direct_offer(&p);assert(plan&&!direct_offer(&p));
    int unrelated=open("/dev/null",O_RDONLY);assert(unrelated>=3&&fcntl(unrelated,F_GETFD)==0);
    pid_t pid=fork();assert(pid>=0);
    if(!pid){
        if(dup2(nullfd,0)<0||dup2(nullfd,1)<0||dup2(nullfd,2)<0||
           syscall(SYS_close_range,3u,~0u,CLOSE_RANGE_CLOEXEC_FLAG)<0)_exit(125);
        for(int i=0;i<CHILD_ROLES;++i)if(fcntl(plan->fd[i],F_SETFD,0))_exit(125);
        syscall(SYS_execveat,self,"",plan->argv,plan->envp,AT_EMPTY_PATH);_exit(126);
    }
    int pidfd=(int)syscall(SYS_pidfd_open,pid,0);
    if(pidfd<0){assert(stop_owned_on_pidfd_error(pid));assert(direct_revoke(&p));assert(false);}
    char marker;assert(read_exact(wm[1],pidfd,&marker,1,ms()+1000)&&marker=='R');
    uint64_t birth=start_ticks(pid);assert(birth);
    bool bound=direct_bind(&p,pid,birth+(fault==4),pidfd);
    assert(bound==(fault!=4)&&!p.plan&&!direct_offer(&p));
    close(wm[0]); /* separate owned original child role, no bridge closure */
    if(fault!=5)close(np[1]); /* retained alias negative: no EOF, even after 42\n */
    if(bound){
        assert(!direct_bind(&p,pid,birth,pidfd));
        char mode=fault==1?'E':fault==2?'S':fault==3?'T':'G';
        assert(write(wm[1],&mode,1)==1);
        bool ready=direct_readiness(&p,np[0],ms()+500);
        assert(ready==(fault==0));
        if(ready)assert(p.ready&&private_wl_current(&p.wl,17)&&!direct_readiness(&p,np[0],ms()+500));
        else assert(p.terminal&&!p.ready&&!p.wl.client);
        assert(write(wm[1],"Q",1)==1);
    }
    close(wm[1]);if(fault==5)close(np[1]);
    int status=0;
    if(!reap(pid,ms()+1000,&status)){
        assert(!syscall(SYS_pidfd_send_signal,pidfd,SIGKILL,NULL,0)||errno==ESRCH);
        assert(reap(pid,ms()+1000,&status));assert(false);
    }
    assert(WIFEXITED(status)&&WEXITSTATUS(status)==0);
    assert(direct_revoke(&p)&&p.terminal&&!p.wl.client&&!p.plan&&fcntl(pidfd,F_GETFD)==FD_CLOEXEC);
    assert(fcntl(unrelated,F_GETFD)==0);close(unrelated);
    close(pidfd);close(np[0]);close(lp[0]);if(lp[1]>=0)close(lp[1]);
    close(auth);close(node);close(self);close(nullfd);
    if(strict){assert(!unlinkat(dir,"title-x11.sock",0));}
    close(dir);assert(!rmdir(temp));
    wl_display_destroy(display);
    printf("private direct plan %s case=%d receipt-only, no Xwayland launch\n",strict?"strict":"formatter-only",fault);
}
int main(int argc,char **argv,char **envp) {
    if(argc==14&&!strcmp(argv[0],"/usr/bin/Xwayland"))return bridge_child(argc,argv,envp);
    assert(argc==3&&(!strcmp(argv[1],"--strict")||!strcmp(argv[1],"--formatter-only")));
    int fault=atoi(argv[2]);assert(fault>=0&&fault<=5);
    run_bridge(!strcmp(argv[1],"--strict"),fault);return 0;
}
