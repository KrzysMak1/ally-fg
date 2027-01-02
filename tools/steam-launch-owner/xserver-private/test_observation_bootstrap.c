#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <dirent.h>
#include <stdlib.h>
#include <stdio.h>
#include <sys/wait.h>
#include <sys/syscall.h>
#include <linux/close_range.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <stddef.h>
#include <fcntl.h>
#include <unistd.h>
#include <string.h>
/* Test-only cloud shape substitution for the fixed listener slot. */
static int mock_shape;
static int mock_getsockopt(int fd,int level,int kind,void *out,socklen_t *n){
    if(mock_shape&&fd==201&&level==SOL_SOCKET&&kind==SO_ACCEPTCONN&&*n==sizeof(int)){*(int*)out=1;return 0;}
    return getsockopt(fd,level,kind,out,n);
}
static int mock_getsockname(int fd,struct sockaddr *out,socklen_t *n){
    if(mock_shape&&fd==201){struct sockaddr_un a={.sun_family=AF_UNIX,.sun_path="/private/neutral.sock"};
        socklen_t len=(socklen_t)(offsetof(struct sockaddr_un,sun_path)+strlen(a.sun_path)+1);
        assert(*n>=len);memcpy(out,&a,len);*n=len;return 0;}
    return getsockname(fd,out,n);
}
#define getsockopt mock_getsockopt
#define getsockname mock_getsockname
#include "observation_provider.c"
#include "observation_bootstrap.c"
#undef getsockopt
#undef getsockname
static int child(const char *mode,const char *fault,char **env){
    assert(!*env&&fcntl(203,F_GETFD)<0&&errno==EBADF);
    DIR *dir=opendir("/proc/self/fd");assert(dir);struct dirent *entry;
    while((entry=readdir(dir))){char *end;long fd=strtol(entry->d_name,&end,10);if(*end)continue;
        assert(fd<3||(fd>=200&&fd<=202)||fd==dirfd(dir));}
    assert(closedir(dir)==0);
    mock_shape=!strcmp(mode,"neutral");
    bool expected=!strcmp(fault,"ok");
    assert(axb_child_init(!strcmp(fault,"reopen")?202:201)==expected);
    assert(!axb_child_init(201));
    struct ally_listener_stamp stamp;
    assert(ally_private_listener_snapshot(NULL,&stamp)==expected);
    if(expected){assert(stamp.fd==201&&stamp.owner_epoch==17);assert(ally_private_observation_revoke());
        assert(fcntl(200,F_GETFD)==FD_CLOEXEC&&fcntl(201,F_GETFD)==FD_CLOEXEC&&fcntl(202,F_GETFD)==FD_CLOEXEC);}
    return 0;
}
int main(int argc,char **argv,char **env){
    if(argc==4&&!strcmp(argv[1],"child"))return child(argv[2],argv[3],env);
    assert(argc==3);int p[2]={-1,-1};char dir[]="/tmp/axb-test.XXXXXX";struct sockaddr_un a={.sun_family=AF_UNIX};
    bool strict=!strcmp(argv[1],"strict");
    if(strict){assert(mkdtemp(dir));p[0]=socket(AF_UNIX,SOCK_STREAM|SOCK_NONBLOCK|SOCK_CLOEXEC,0);
        if(p[0]<0&&errno==EPERM){rmdir(dir);return 77;}assert(p[0]>=0);
        int n=snprintf(a.sun_path,sizeof(a.sun_path),"%s/s",dir);assert(n>0);
        if(bind(p[0],(struct sockaddr*)&a,(socklen_t)(offsetof(struct sockaddr_un,sun_path)+n+1))<0){if(errno==EPERM){close(p[0]);rmdir(dir);return 77;}assert(0);}
        assert(listen(p[0],1)==0);
    }else assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_NONBLOCK|SOCK_CLOEXEC,0,p)==0);
    struct ally_listener_stamp listener={.fd=p[0],.owner_epoch=17};assert(ally_identity(p[0],&listener.identity,true));
    struct axb_parent b={-1,-1,-1};assert(axb_prepare(&listener,&b));assert(!axb_prepare(&listener,&b));
    if(!strcmp(argv[2],"unsealed")||!strcmp(argv[2],"badsealed")){
        close(b.metadata);b.metadata=memfd_create("bad",MFD_CLOEXEC|MFD_ALLOW_SEALING);
        assert(b.metadata>=0&&fchmod(b.metadata,0600)==0&&ftruncate(b.metadata,64)==0);
        if(!strcmp(argv[2],"badsealed"))assert(fcntl(b.metadata,F_ADD_SEALS,AXB_SEALS)==0);
    }
    int sentinel=open("/dev/null",O_RDONLY);assert(sentinel>=0&&dup2(sentinel,203)==203);if(sentinel!=203)close(sentinel);
    int fds[]={b.metadata,p[0],b.sender};for(unsigned i=0;i<3;++i)assert(fds[i]<200||fds[i]>203);
    pid_t pid=fork();assert(pid>=0);
    if(!pid){assert(syscall(SYS_close_range,3u,~0u,CLOSE_RANGE_CLOEXEC)==0);
        for(int i=0;i<3;++i)assert(dup3(fds[i],200+i,0)==200+i);
        if(!strcmp(argv[2],"wrongfd"))assert(dup3(b.receiver,202,0)==202);
        char *const args[]={"neutral-bootstrap","child",argv[1],argv[2],NULL};char *const empty[]={NULL};
        execve("/proc/self/exe",args,empty);_exit(125);}
    int status;assert(waitpid(pid,&status,0)==pid&&WIFEXITED(status)&&WEXITSTATUS(status)==0);
    for(int i=0;i<3;++i)assert(fcntl(fds[i],F_GETFD)==FD_CLOEXEC);
    close(b.metadata);close(b.receiver);close(b.sender);close(203);close(p[0]);if(p[1]>=0)close(p[1]);
    if(strict){assert(unlink(a.sun_path)==0&&rmdir(dir)==0);}return 0;
}
