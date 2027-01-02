#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include "post_auth_bootstrap.c"
/* Fixture-only mailbox provider. Actual source hooks/stock ordering are
 * checked independently; never a model, title, auth or server simulation. */
static bool pending,revoked,allow_init;
static struct ally_post_auth_record record={7,1,3,4,5,6,2,0x400000,1,1000,1000};
bool ally_post_auth_owner_init(int fd,uint64_t d,uint64_t i,uint64_t e){
 struct ally_fd_identity id;return allow_init&&fd==AXP_LISTENER&&e==7&&ally_identity(fd,&id,true)&&id.dev==d&&id.ino==i&&
     ally_stream(fd,true)&&fcntl(fd,F_GETFD)==FD_CLOEXEC&&(fcntl(fd,F_GETFL)&O_NONBLOCK);
}
bool ally_post_auth_owner_take(struct ally_post_auth_record *r){if(!pending)return false;*r=record;pending=false;return true;}
void ally_post_auth_owner_revoke(void){pending=false;revoked=true;}
static size_t count_fds(void){DIR *d=opendir("/proc/self/fd");assert(d);size_t n=0;while(readdir(d))++n;assert(closedir(d)==0);return n;}
static void receive(int fd,uint64_t seq,pid_t expected_pid){
 unsigned char bytes[AXP_WIRE_SIZE];struct iovec iov={bytes,sizeof(bytes)};
 union{struct cmsghdr align;unsigned char data[CMSG_SPACE(sizeof(struct ucred))+CMSG_SPACE(sizeof(int))];}c={0};
 struct msghdr msg={.msg_iov=&iov,.msg_iovlen=1,.msg_control=c.data,.msg_controllen=sizeof(c.data)};
 assert(recvmsg(fd,&msg,MSG_DONTWAIT|MSG_CMSG_CLOEXEC)==AXP_WIRE_SIZE&&!(msg.msg_flags&(MSG_TRUNC|MSG_CTRUNC)));
 assert(!memcmp(bytes,"AXP1\1\0\0\0",8)&&get(bytes+8,8)==seq&&get(bytes+16,8)==record.listener_epoch&&
        get(bytes+24,8)==record.serial&&get(bytes+32,8)==record.accepted_dev&&get(bytes+40,8)==record.accepted_ino&&
        get(bytes+48,8)==record.peer_task_dev&&get(bytes+56,8)==record.peer_task_ino&&get(bytes+64,4)==record.client_index&&
        get(bytes+68,4)==record.resource_base&&get(bytes+72,4)==record.peer_pid&&get(bytes+76,4)==record.peer_uid&&
        get(bytes+80,4)==record.peer_gid&&get(bytes+84,4)==0);
 struct cmsghdr *h=CMSG_FIRSTHDR(&msg);assert(h&&h->cmsg_level==SOL_SOCKET&&h->cmsg_type==SCM_CREDENTIALS&&h->cmsg_len==CMSG_LEN(sizeof(struct ucred))&&!CMSG_NXTHDR(&msg,h));
 struct ucred actual;memcpy(&actual,CMSG_DATA(h),sizeof(actual));assert(actual.pid==expected_pid&&actual.uid==getuid()&&actual.gid==getgid());
}
static void empty(int fd){char c;assert(recv(fd,&c,1,MSG_DONTWAIT)<0&&(errno==EAGAIN||errno==EWOULDBLOCK));}
static void drain_fixture(void){
 size_t before=count_fds();int p[2];assert(socketpair(AF_UNIX,SOCK_SEQPACKET|SOCK_NONBLOCK|SOCK_CLOEXEC,0,p)==0);
 assert(p[0]!=AXP_CONTROL&&p[1]!=AXP_CONTROL);assert(dup3(p[0],AXP_CONTROL,O_CLOEXEC)==AXP_CONTROL);close(p[0]);
 int one=1;assert(setsockopt(p[1],SOL_SOCKET,SO_PASSCRED,&one,sizeof(one))==0);
 struct ally_fd_identity id;assert(ally_identity(AXP_CONTROL,&id,true));
 control=(struct axp_control){.pid=getpid(),.active=true,.creator_fd=-1,.creator={getpid(),getuid(),getgid()}};
 assert(axo_init(&control.channel,AXP_CONTROL,(struct axo_identity){id.dev,id.ino}));
 socklen_t len=sizeof(control.creator_fd);assert(getsockopt(AXP_CONTROL,SOL_SOCKET,SO_PEERPIDFD,&control.creator_fd,&len)==0&&
    len==sizeof(control.creator_fd)&&ally_pidfs_identity(control.creator_fd,&control.creator_identity));
 ally_post_auth_drain();empty(p[1]);
 for(uint64_t seq=1;seq<=2;++seq){record.serial=seq;pending=true;ally_post_auth_drain();receive(p[1],seq,getpid());assert(!pending&&control.active);}
 size_t count=count_fds();int size=1024;assert(setsockopt(AXP_CONTROL,SOL_SOCKET,SO_SNDBUF,&size,sizeof(size))==0);
 unsigned filled=0;char dummy='d';while(filled<256&&send(AXP_CONTROL,&dummy,1,MSG_DONTWAIT|MSG_NOSIGNAL)==1)++filled;
 assert(filled>0&&filled<256&&(errno==EAGAIN||errno==EWOULDBLOCK));
 record.serial=3;pending=true;ally_post_auth_drain();assert(!control.active&&revoked&&!pending&&count_fds()==count-1);
 for(unsigned i=0;i<filled;++i){char c;assert(recv(p[1],&c,1,MSG_DONTWAIT)==1&&c=='d');}
 empty(p[1]);pending=true;ally_post_auth_drain();empty(p[1]);assert(control.last==3);
 close(AXP_CONTROL);close(p[1]);assert(count_fds()==before);
 puts("PASS: actual neutral AXP1 fixed88B/credentials-only/no-rights, 2 ordered packets, full-queue terminal drop");
}
static void wrong_bootstrap(void){
 size_t before=count_fds();int fd=memfd_create("neutral-wrong-axb1",MFD_CLOEXEC|MFD_ALLOW_SEALING);assert(fd>=3&&fd!=AXP_META);
 unsigned char b[AXP_META_SIZE]={0};memcpy(b,"AXB1\1\0\0\0",8);assert(fchmod(fd,0600)==0&&write(fd,b,sizeof(b))==(ssize_t)sizeof(b)&&fcntl(fd,F_ADD_SEALS,AXP_SEALS)==0);
 assert(dup3(fd,AXP_META,0)==AXP_META);close(fd);assert(!ally_post_auth_bootstrap(AXP_LISTENER));
 assert(!ally_post_auth_bootstrap(AXP_LISTENER));close(AXP_META);assert(count_fds()==before);
 puts("PASS: wrong AXB1 magic and repeated bootstrap refused (no real server)");
}
static int pathname_bootstrap(void){
 char dir[]="/tmp/ally-axb2.XXXXXX";assert(mkdtemp(dir));struct sockaddr_un a={.sun_family=AF_UNIX};
 assert(snprintf(a.sun_path,sizeof(a.sun_path),"%s/x",dir)>0);
 int l=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC|SOCK_NONBLOCK,0);
 if(l<0){int err=errno;rmdir(dir);if(err==EPERM||err==EACCES){puts("HOLD: neutral pathname fixture unavailable");return 77;}assert(0);}
 if(bind(l,(struct sockaddr*)&a,sizeof(a))<0){int err=errno;close(l);rmdir(dir);if(err==EPERM||err==EACCES){puts("HOLD: neutral pathname fixture unavailable");return 77;}assert(0);}
 assert(chmod(a.sun_path,0600)==0&&listen(l,4)==0);
 int p[2];assert(socketpair(AF_UNIX,SOCK_SEQPACKET|SOCK_NONBLOCK|SOCK_CLOEXEC,0,p)==0);int one=1;
 assert(setsockopt(p[0],SOL_SOCKET,SO_PASSCRED,&one,sizeof(one))==0);
 struct ally_fd_identity li,ci;assert(ally_identity(l,&li,true)&&ally_identity(p[1],&ci,true));
 unsigned char bytes[AXP_META_SIZE]={0};memcpy(bytes,"AXB2\2\0\0\0",8);
 put(bytes+8,getuid(),4);put(bytes+12,getgid(),4);put(bytes+16,getpid(),4);put(bytes+24,7,8);
 put(bytes+32,li.dev,8);put(bytes+40,li.ino,8);put(bytes+48,ci.dev,8);put(bytes+56,ci.ino,8);
 int meta=memfd_create("neutral-axb2",MFD_CLOEXEC|MFD_ALLOW_SEALING);assert(meta>=3&&fchmod(meta,0600)==0&&
     write(meta,bytes,sizeof(bytes))==(ssize_t)sizeof(bytes)&&fcntl(meta,F_ADD_SEALS,AXP_SEALS)==0);
 assert(meta<AXP_META&&l<AXP_META&&p[0]<AXP_META&&p[1]<AXP_META);
 pid_t child=fork();assert(child>=0);
 if(!child){
  close(p[0]);assert(dup3(meta,AXP_META,0)==AXP_META&&dup3(l,AXP_LISTENER,0)==AXP_LISTENER&&dup3(p[1],AXP_CONTROL,0)==AXP_CONTROL);
  close(meta);close(l);close(p[1]);allow_init=true;
  assert(ally_post_auth_bootstrap(AXP_LISTENER)&&control.active&&!ally_post_auth_bootstrap(AXP_LISTENER));
  pending=true;ally_post_auth_drain();assert(!pending&&control.active);stop();_exit(0);
 }
 close(meta);close(p[1]);struct pollfd poller={p[0],POLLIN,0};assert(poll(&poller,1,2000)>0);receive(p[0],1,child);
 int status;assert(waitpid(child,&status,0)==child&&WIFEXITED(status)&&WEXITSTATUS(status)==0);
 close(p[0]);close(l);unlink(a.sun_path);rmdir(dir);puts("PASS: actual direct-child AXB2 pathname bootstrap and credential-only AXP1 record");return 0;
}
int main(int argc,char **argv){assert(argc==2);if(!strcmp(argv[1],"neutral")){drain_fixture();wrong_bootstrap();return 0;}assert(!strcmp(argv[1],"pathname"));return pathname_bootstrap();}
