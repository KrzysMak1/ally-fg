/* Neutral socketpairs only; never an X server or user socket. */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <dirent.h>
#include <stdio.h>
#include <signal.h>
#include <sys/wait.h>
#include "accepted_observation.h"

static struct axo_identity identity(int fd){
    struct stat s;
    assert(fstat(fd,&s)==0);
    return (struct axo_identity){s.st_dev,s.st_ino};
}
static void pair(int type,int out[2]){
    assert(socketpair(AF_UNIX,type|SOCK_CLOEXEC|SOCK_NONBLOCK,0,out)==0);
}
static void end(int sockets[2]){assert(close(sockets[0])==0&&close(sockets[1])==0);}
static uint64_t read_le(const unsigned char *p){
    uint64_t n=0;for(unsigned i=0;i<8;i++)n|=(uint64_t)p[i]<<(8*i);return n;
}
static int receive(int fd,uint64_t seq,bool passcred){
    unsigned char wire[16];struct iovec iov={wire,sizeof(wire)};
    union {struct cmsghdr align;unsigned char bytes[CMSG_SPACE(sizeof(int))+CMSG_SPACE(sizeof(struct ucred))];} c={0};
    struct msghdr msg={.msg_iov=&iov,.msg_iovlen=1,.msg_control=c.bytes,.msg_controllen=sizeof(c.bytes)};
    assert(recvmsg(fd,&msg,MSG_DONTWAIT|MSG_CMSG_CLOEXEC)==16);
    assert(!(msg.msg_flags&(MSG_TRUNC|MSG_CTRUNC)));
    assert(!memcmp(wire,"AXO1\1\0\0\0",8)&&read_le(wire+8)==seq);
    int received=-1,rights=0,cred=0;
    for(struct cmsghdr *h=CMSG_FIRSTHDR(&msg);h;h=CMSG_NXTHDR(&msg,h)){
        assert(h->cmsg_level==SOL_SOCKET);
        if(h->cmsg_type==SCM_RIGHTS){
            assert(++rights==1&&h->cmsg_len==CMSG_LEN(sizeof(int)));
            memcpy(&received,CMSG_DATA(h),sizeof(received));
        }else{
            assert(passcred&&h->cmsg_type==SCM_CREDENTIALS&&++cred==1&&h->cmsg_len==CMSG_LEN(sizeof(struct ucred)));
            struct ucred actual;memcpy(&actual,CMSG_DATA(h),sizeof(actual));
            assert(actual.pid==getpid()&&actual.uid==geteuid()&&actual.gid==getegid());
        }
    }
    assert(rights==1&&cred==(int)passcred&&received>=3&&fcntl(received,F_GETFD)==FD_CLOEXEC);
    return received;
}
static void empty(int fd){
    unsigned char byte;
    assert(recv(fd,&byte,1,MSG_DONTWAIT)<0&&(errno==EAGAIN||errno==EWOULDBLOCK));
}
static void success(void){
    int ctrl[2],client[2];pair(SOCK_SEQPACKET,ctrl);pair(SOCK_STREAM,client);
    struct axo_sender s={0};
    assert(axo_init(&s,ctrl[0],identity(ctrl[0])));
    int cf=fcntl(ctrl[0],F_GETFL),af=fcntl(client[0],F_GETFL),ad=fcntl(client[0],F_GETFD);
    assert(axo_offer(&s,client[0],identity(client[0]))==AXO_SENT);
    int fd=receive(ctrl[1],1,false);
    struct axo_identity original=identity(client[0]),copy=identity(fd);
    assert(original.dev==copy.dev&&original.ino==copy.ino&&fd!=client[0]);
    assert(fcntl(ctrl[0],F_GETFL)==cf&&fcntl(client[0],F_GETFL)==af&&fcntl(client[0],F_GETFD)==ad);
    /* Sender can close its original; receiver owns a separate duplicate.
     * Only this neutral test reads/writes its synthetic byte. */
    assert(close(client[0])==0&&write(client[1],"q",1)==1);
    char ch;assert(read(fd,&ch,1)==1&&ch=='q');close(fd);close(client[1]);
    pair(SOCK_STREAM,client);
    int one=1;assert(setsockopt(ctrl[1],SOL_SOCKET,SO_PASSCRED,&one,sizeof(one))==0);
    assert(axo_offer(&s,client[0],identity(client[0]))==AXO_SENT);
    fd=receive(ctrl[1],2,true);close(fd);empty(ctrl[1]);
    end(client);end(ctrl);
}
static void reject(void){
    int ctrl[2],client[2];pair(SOCK_SEQPACKET,ctrl);pair(SOCK_STREAM,client);
    struct axo_sender wrong={0};
    struct axo_identity bad=identity(ctrl[0]);++bad.ino;
    assert(!axo_init(&wrong,ctrl[0],bad));
    assert(!axo_init(&wrong,ctrl[0],identity(ctrl[0])));
    struct axo_sender wrongtype={0};
    assert(!axo_init(&wrongtype,client[0],identity(client[0])));
    struct axo_sender s={0};assert(axo_init(&s,ctrl[0],identity(ctrl[0])));
    bad=identity(client[0]);++bad.ino;
    assert(axo_offer(&s,client[0],bad)==AXO_HOLD);
    assert(axo_offer(&s,client[0],identity(client[0]))==AXO_HOLD);empty(ctrl[1]);
    assert(fcntl(client[0],F_GETFD)==FD_CLOEXEC);
    end(client);end(ctrl);
}
static void full(void){
    int ctrl[2],client[2];pair(SOCK_SEQPACKET,ctrl);pair(SOCK_STREAM,client);
    int size=1024;assert(setsockopt(ctrl[0],SOL_SOCKET,SO_SNDBUF,&size,sizeof(size))==0);
    struct axo_sender s={0};assert(axo_init(&s,ctrl[0],identity(ctrl[0])));
    unsigned filled=0;char dummy='d';
    while(filled<256&&send(ctrl[0],&dummy,1,MSG_DONTWAIT|MSG_NOSIGNAL)==1)++filled;
    assert(filled>0&&filled<256&&(errno==EAGAIN||errno==EWOULDBLOCK));
    assert(axo_offer(&s,client[0],identity(client[0]))==AXO_HOLD);
    for(unsigned i=0;i<filled;i++){char got;assert(recv(ctrl[1],&got,1,MSG_DONTWAIT)==1&&got=='d');}
    empty(ctrl[1]);
    assert(axo_offer(&s,client[0],identity(client[0]))==AXO_HOLD);empty(ctrl[1]);
    end(client);end(ctrl);
}
static void disconnected(void){
    int ctrl[2],client[2];pair(SOCK_SEQPACKET,ctrl);pair(SOCK_STREAM,client);
    struct axo_sender s={0};assert(axo_init(&s,ctrl[0],identity(ctrl[0])));
    close(ctrl[1]);
    assert(axo_offer(&s,client[0],identity(client[0]))==AXO_HOLD);
    assert(fcntl(client[0],F_GETFD)==FD_CLOEXEC);
    close(ctrl[0]);end(client);
}
static void inherited(void){
    int ctrl[2],client[2];pair(SOCK_SEQPACKET,ctrl);pair(SOCK_STREAM,client);
    struct axo_sender s={0};assert(axo_init(&s,ctrl[0],identity(ctrl[0])));
    pid_t pid=fork();assert(pid>=0);
    if(pid==0)_exit(axo_offer(&s,client[0],identity(client[0]))==AXO_HOLD?0:1);
    int status;assert(waitpid(pid,&status,0)==pid&&WIFEXITED(status)&&WEXITSTATUS(status)==0);
    empty(ctrl[1]);assert(axo_offer(&s,client[0],identity(client[0]))==AXO_SENT);
    int fd=receive(ctrl[1],1,false);close(fd);
    end(client);end(ctrl);
}
static void replaced_control(void){
    int ctrl[2],other[2],client[2];pair(SOCK_SEQPACKET,ctrl);pair(SOCK_SEQPACKET,other);pair(SOCK_STREAM,client);
    struct axo_sender s={0};assert(axo_init(&s,ctrl[0],identity(ctrl[0])));
    assert(dup3(other[0],ctrl[0],O_CLOEXEC)==ctrl[0]);
    assert(axo_offer(&s,client[0],identity(client[0]))==AXO_HOLD);
    /* Original peer now sees EOF; replacement is alive and receives no packet. */
    char b;assert(recv(ctrl[1],&b,1,MSG_DONTWAIT)==0);
    empty(other[1]);assert(fcntl(ctrl[0],F_GETFD)==FD_CLOEXEC);
    end(client);end(other);end(ctrl);
}
static void wrong_flags_and_type(void){
    int ctrl[2],client[2];pair(SOCK_SEQPACKET,ctrl);pair(SOCK_SEQPACKET,client);
    int flags=fcntl(ctrl[0],F_GETFL);
    assert(fcntl(ctrl[0],F_SETFL,flags&~O_NONBLOCK)==0);
    struct axo_sender blocking={0};assert(!axo_init(&blocking,ctrl[0],identity(ctrl[0])));
    assert(!(fcntl(ctrl[0],F_GETFL)&O_NONBLOCK));
    assert(fcntl(ctrl[0],F_SETFL,flags)==0);
    struct axo_sender wrong={0};assert(axo_init(&wrong,ctrl[0],identity(ctrl[0])));
    assert(axo_offer(&wrong,client[0],identity(client[0]))==AXO_HOLD);
    empty(ctrl[1]);end(client);end(ctrl);
}
static void exhausted(void){
    int ctrl[2],client[2];pair(SOCK_SEQPACKET,ctrl);pair(SOCK_STREAM,client);
    struct axo_sender s={0};assert(axo_init(&s,ctrl[0],identity(ctrl[0])));
    s.last=UINT64_MAX-1; /* fixture-only sequence boundary */
    assert(axo_offer(&s,client[0],identity(client[0]))==AXO_SENT);
    int fd=receive(ctrl[1],UINT64_MAX,false);close(fd);
    assert(axo_offer(&s,client[0],identity(client[0]))==AXO_HOLD);empty(ctrl[1]);
    end(client);end(ctrl);
}
static unsigned fd_count(void){
    DIR *dir=opendir("/proc/self/fd");assert(dir);unsigned n=0;
    struct dirent *entry;while((entry=readdir(dir)))if(entry->d_name[0]!='.')++n;
    assert(closedir(dir)==0);return n;
}
int main(void){
    void (*cases[])(void)={success,reject,full,disconnected,inherited,exhausted,replaced_control,wrong_flags_and_type};
    for(size_t i=0;i<sizeof(cases)/sizeof(*cases);i++){
        unsigned before=fd_count();cases[i]();assert(fd_count()==before);
    }
    puts("AXO1 neutral sender: 8 cases passed; no admission or X11 payload reads");
}
