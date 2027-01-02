#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include "ally_post_auth_policy.h"
static size_t count_fds(void){DIR *d=opendir("/proc/self/fd");assert(d);size_t n=0;while(readdir(d))++n;assert(closedir(d)==0);return n;}
static void pair(int p[2]){assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,p)==0);}
static void neutral(void){
 int p[2];pair(p);size_t n=count_fds();struct ally_peer_candidate peer={.peer_pidfd=-1};
 assert(ally_peer_open(p[0],&peer)&&ally_peer_current(&peer));assert(ally_peer_close(&peer));assert(count_fds()==n);
 assert(write(p[1],"x",1)==1);char c;assert(read(p[0],&c,1)==1&&c=='x');
 struct ally_post_auth_stamp stamp={.serial=1,.eligible=true};struct ally_post_auth_record record;
 ally_post_auth_capture(p[0],p[1],&stamp);assert(!stamp.eligible&&!stamp.serial);
 struct ally_fd_identity id;assert(ally_identity(p[0],&id,true));
 assert(!ally_post_auth_init(p[0],id.dev,id.ino,1));assert(!ally_post_auth_take(&record));
 stamp=(struct ally_post_auth_stamp){.serial=1,.eligible=true};
 ally_post_auth_sample(&stamp,p[0],2,0x400000,true);assert(!stamp.eligible&&!ally_post_auth_take(&record));
 ally_post_auth_close_stamp(&stamp);assert(!stamp.serial);assert(count_fds()==n);
 /* Unit-only seed: an observed invalid listener must clear a pending record. */
 ally_post_auth=(struct ally_post_auth_state){.pid=getpid(),.active=true,.pending=true,.listener={p[0],id,1},.listener_flags=fcntl(p[0],F_GETFL)};
 assert(!ally_post_auth_take(&record)&&!ally_post_auth.active&&!ally_post_auth.pending);
 assert(!ally_post_auth_take(&record));
 close(p[0]);close(p[1]);puts("PASS: actual neutral original peer metadata/pidfd lifetime; nonlistener and uninitialized gates refuse");
}
static int connect_one(int l,const struct sockaddr_un *a,int *client){
 *client=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0);assert(*client>=0);assert(connect(*client,(const struct sockaddr*)a,sizeof(*a))==0);
 int accepted=accept4(l,NULL,NULL,SOCK_CLOEXEC|SOCK_NONBLOCK);assert(accepted>=0);return accepted;
}
static void close_pair(struct ally_post_auth_stamp *stamp,int accepted,int client){ally_post_auth_close_stamp(stamp);assert(!stamp->serial);close(accepted);close(client);}
static int pathname(void){
 char dir[]="/tmp/ally-postauth.XXXXXX";assert(mkdtemp(dir));struct sockaddr_un a={.sun_family=AF_UNIX};
 assert(snprintf(a.sun_path,sizeof(a.sun_path),"%s/x",dir)>0);
 int l=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC|SOCK_NONBLOCK,0);
 if(l<0){int err=errno;rmdir(dir);if(err==EPERM||err==EACCES){puts("HOLD: neutral pathname fixture unavailable");return 77;}assert(0);}
 if(bind(l,(struct sockaddr*)&a,sizeof(a))<0){int err=errno;close(l);rmdir(dir);if(err==EPERM||err==EACCES){puts("HOLD: neutral pathname fixture unavailable");return 77;}assert(0);}
 assert(chmod(a.sun_path,0600)==0&&listen(l,4)==0);
 struct ally_fd_identity lid;assert(ally_identity(l,&lid,true)&&ally_post_auth_init(l,lid.dev,lid.ino,7));
 assert(!ally_post_auth_init(l,lid.dev,lid.ino,8));
 int c,fd=connect_one(l,&a,&c);struct ally_post_auth_stamp stamp;struct ally_post_auth_record r;
 ally_post_auth_capture(l,fd,&stamp);assert(stamp.eligible&&stamp.serial==1);
 ally_post_auth_sample(&stamp,fd,2,0x400000,false);assert(!stamp.eligible&&!ally_post_auth_take(&r));
 ally_post_auth_sample(&stamp,fd,2,0x400000,true);assert(!ally_post_auth_take(&r));close_pair(&stamp,fd,c);
 fd=connect_one(l,&a,&c);ally_post_auth_capture(l,fd,&stamp);assert(stamp.eligible&&stamp.serial==2);
 size_t n=count_fds();ally_post_auth_sample(&stamp,fd,2,0x400000,true);assert(count_fds()==n&&ally_post_auth.pending);
 /* Full mailbox drops the later observation; no queue or retry. */
 int c2,fd2=connect_one(l,&a,&c2);struct ally_post_auth_stamp stamp2;ally_post_auth_capture(l,fd2,&stamp2);
 ally_post_auth_sample(&stamp2,fd2,3,0x600000,true);assert(!stamp2.eligible);
 assert(ally_post_auth_take(&r)&&r.serial==2&&r.listener_epoch==7&&r.client_index==2&&r.resource_base==0x400000&&
        r.peer_pid==(uint32_t)getpid()&&r.peer_uid==getuid()&&r.accepted_ino==stamp.accepted_ino);
 assert(!ally_post_auth_take(&r));ally_post_auth_sample(&stamp2,fd2,3,0x600000,true);assert(!ally_post_auth_take(&r));
 /* No accepted socket payload or flags changed. */
 assert(write(c,"z",1)==1);char ch;assert(read(fd,&ch,1)==1&&ch=='z');
 close_pair(&stamp2,fd2,c2);close_pair(&stamp,fd,c);
 fd=connect_one(l,&a,&c);ally_post_auth_capture(l,fd,&stamp);ally_post_auth_sample(&stamp,fd,2,0x400000,true);
 assert(ally_post_auth.pending);close_pair(&stamp,fd,c);assert(!ally_post_auth_take(&r));
 fd=connect_one(l,&a,&c);ally_post_auth_capture(l,fd,&stamp);assert(stamp.eligible);int p[2];pair(p);
 assert(dup2(p[0],fd)==fd);ally_post_auth_sample(&stamp,fd,2,0x400000,true);assert(!ally_post_auth_take(&r));
 close_pair(&stamp,fd,c);close(p[0]);close(p[1]);
 fd=connect_one(l,&a,&c);ally_post_auth_capture(l,fd,&stamp);ally_post_auth_sample(&stamp,fd,2,0x400000,true);
 assert(ally_post_auth.pending);int flags=fcntl(l,F_GETFL);assert(fcntl(l,F_SETFL,flags&~O_NONBLOCK)==0);
 assert(!ally_post_auth_take(&r)&&!ally_post_auth.pending&&!ally_post_auth.active);
 assert(fcntl(l,F_SETFL,flags)==0&&!ally_post_auth_take(&r));close_pair(&stamp,fd,c);
 ally_post_auth_revoke();assert(!ally_post_auth_take(&r));close(l);unlink(a.sun_path);rmdir(dir);
 puts("PASS: actual pathname local metadata gates, one-shot, bounded mailbox, close, stale FD, and revoke");return 0;
}
int main(int argc,char **argv){assert(argc==2);if(!strcmp(argv[1],"neutral")){neutral();return 0;}assert(!strcmp(argv[1],"pathname"));return pathname();}
