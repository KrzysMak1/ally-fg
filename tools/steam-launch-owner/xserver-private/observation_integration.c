/* Fixed neutral child only. It never opens a display, server or game. */
#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <limits.h>
#include <stdlib.h>
#include "accepted_observation.h"

static int fd_arg(const char *s){
    char *end=NULL;errno=0;long fd=strtol(s,&end,10);
    assert(*s&&end&&!*end&&!errno&&fd>=3&&fd<=INT_MAX);
    return (int)fd;
}
static struct axo_identity identity(int fd){
    struct stat s;
    assert(fstat(fd,&s)==0&&S_ISSOCK(s.st_mode));
    return (struct axo_identity){s.st_dev,s.st_ino};
}
static size_t descriptor_count(void){
    DIR *d=opendir("/proc/self/fd");assert(d);
    size_t count=0;while(readdir(d))++count;
    assert(closedir(d)==0);return count;
}
static void empty_control(int fd){
    char byte;
    assert(recv(fd,&byte,1,MSG_DONTWAIT)<0&&(errno==EAGAIN||errno==EWOULDBLOCK));
}
int main(int argc,char **argv){
    assert(argc==3);
    int ctrl=fd_arg(argv[1]),accepted=fd_arg(argv[2]);assert(ctrl!=accepted);
    /* pass_fds deliberately clears CLOEXEC for this exact exec only. */
    assert(fcntl(ctrl,F_SETFD,FD_CLOEXEC)==0);
    assert(fcntl(accepted,F_SETFD,FD_CLOEXEC)==0);
    struct axo_identity ci=identity(ctrl),ai=identity(accepted);
    struct axo_sender s={0};
    assert(axo_init(&s,ctrl,ci));
    const size_t count=descriptor_count();
    const int af=fcntl(accepted,F_GETFL),cf=fcntl(ctrl,F_GETFL);
    assert(write(STDOUT_FILENO,"R",1)==1);
    char cmd;
    while(read(STDIN_FILENO,&cmd,1)==1){
        if(cmd=='Q')return 0;
        if(cmd=='E'){
            /* Fixture-only independent re-init creates a genuine wire
             * replay. It is not a permitted sender lifecycle transition. */
            s=(struct axo_sender){0};
            assert(axo_init(&s,ctrl,ci));
        }else assert(cmd=='S');
        empty_control(ctrl);
        assert(axo_offer(&s,accepted,ai)==AXO_SENT);
        assert(descriptor_count()==count);
        assert(axo_current(accepted,ai)&&fcntl(accepted,F_GETFD)==FD_CLOEXEC);
        assert(fcntl(accepted,F_GETFL)==af&&fcntl(ctrl,F_GETFL)==cf);
        empty_control(ctrl);
        assert(write(STDOUT_FILENO,"S",1)==1);
    }
    return 0;
}
