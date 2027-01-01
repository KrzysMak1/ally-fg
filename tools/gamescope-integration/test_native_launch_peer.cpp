#include "native_launch_peer.hpp"
#include <cassert>
#include <array>
#include <csignal>
#include <cstring>
#include <sys/wait.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <wayland-server-protocol.h>
using namespace allyfg::gamescope_integration;
static void twofds(int channel,int a,int b){
    char payload='f'; iovec iov{&payload,1}; std::array<char,CMSG_SPACE(2*sizeof(int))> c{};
    msghdr m{};m.msg_iov=&iov;m.msg_iovlen=1;m.msg_control=c.data();m.msg_controllen=c.size();
    auto* h=CMSG_FIRSTHDR(&m);h->cmsg_level=SOL_SOCKET;h->cmsg_type=SCM_RIGHTS;h->cmsg_len=CMSG_LEN(2*sizeof(int));
    std::array<int,2> f{a,b};std::memcpy(CMSG_DATA(h),f.data(),sizeof(f));assert(sendmsg(channel,&m,0)==1);
}
static std::array<int,2> receive(int channel){
    char payload=0;iovec iov{&payload,1};std::array<char,CMSG_SPACE(2*sizeof(int))> c{};
    msghdr m{};m.msg_iov=&iov;m.msg_iovlen=1;m.msg_control=c.data();m.msg_controllen=c.size();
    assert(recvmsg(channel,&m,MSG_CMSG_CLOEXEC)==1&&payload=='f'&&!(m.msg_flags&MSG_CTRUNC));
    auto* h=CMSG_FIRSTHDR(&m);assert(h&&h->cmsg_level==SOL_SOCKET&&h->cmsg_type==SCM_RIGHTS&&h->cmsg_len==CMSG_LEN(2*sizeof(int)));
    std::array<int,2> f{};std::memcpy(f.data(),CMSG_DATA(h),sizeof(f));return f;
}
int main(){
    int boot[2]{};assert(socketpair(AF_UNIX,SOCK_SEQPACKET|SOCK_CLOEXEC,0,boot)==0);
    auto child=fork();assert(child>=0);
    if(!child){close(boot[0]);int sockets[2]{};if(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,sockets))_exit(1);twofds(boot[1],sockets[0],sockets[1]);close(sockets[0]);char stop=0;(void)read(boot[1],&stop,1);close(sockets[1]);close(boot[1]);_exit(0);}
    close(boot[1]);auto f=receive(boot[0]);int childfd=static_cast<int>(syscall(SYS_pidfd_open,child,0));assert(childfd>=0);
    int self=static_cast<int>(syscall(SYS_pidfd_open,getpid(),0));assert(self>=0);
    auto* display=wl_display_create();assert(display);
    auto* client=wl_client_create(display,f[0]);assert(client);
    auto* surface=wl_resource_create(client,&wl_surface_interface,1,0);assert(surface);
    auto* region=wl_resource_create(client,&wl_region_interface,1,0);assert(region);
    auto* second=wl_resource_create(client,&wl_surface_interface,1,0);assert(second);
    int other[2]{};assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,other)==0);
    auto* otherclient=wl_client_create(display,other[0]);assert(otherclient);
    auto* othersurface=wl_resource_create(otherclient,&wl_surface_interface,1,0);assert(othersurface);
    RegisteredNativeChild launch{{11,1,123},childfd,child};
    NativeMainSurface observed{{123,22,33,44,55,1280,720,true},66,client,surface,NativeRole::XdgToplevel};
    const int fdflags=fcntl(childfd,F_GETFD),sockflags=fcntl(wl_client_get_fd(client),F_GETFL);
    auto correlation=correlate_native_launch_peer(launch,observed);assert(correlation&&correlation->launch==launch.launch&&correlation->domain==observed.domain&&correlation->client_epoch==66&&correlation->resource_id==wl_resource_get_id(surface));
    assert(current_native_launch_peer(*correlation,launch,observed));
    assert(fdflags==fcntl(childfd,F_GETFD)&&sockflags==fcntl(wl_client_get_fd(client),F_GETFL));
    // Same exact process can create more than one surface. Correlation is
    // not unique game/main-surface authority; resource identities differ.
    auto second_observed=observed;second_observed.resource=second;second_observed.domain.surface_epoch++;
    assert(correlate_native_launch_peer(launch,second_observed));
    assert(!current_native_launch_peer(*correlation,launch,second_observed));
    // Parent holds a duplicate of the child's connected endpoint. Kernel
    // peer correlation still succeeds; it is NOT evidence of sole holder.
    assert(f[1]>=0&&current_native_launch_peer(*correlation,launch,observed));
    auto no=launch;no.child_pidfd=self;assert(!correlate_native_launch_peer(no,observed));
    no=launch;no.child_pidfd=f[1];assert(!correlate_native_launch_peer(no,observed));
    no=launch;no.pid=getpid();assert(!correlate_native_launch_peer(no,observed));
    no=launch;no.launch.app_id=456;assert(!correlate_native_launch_peer(no,observed));
    no=launch;no.launch.launch_epoch=2;assert(!current_native_launch_peer(*correlation,no,observed));
    auto bad=observed;bad.role=NativeRole::Xwayland;assert(!correlate_native_launch_peer(launch,bad));
    bad=observed;bad.role=NativeRole::Layer;assert(!correlate_native_launch_peer(launch,bad));
    bad=observed;bad.resource=region;assert(!correlate_native_launch_peer(launch,bad));
    bad=observed;bad.resource=othersurface;assert(!correlate_native_launch_peer(launch,bad));
    bad=observed;bad.client=otherclient;bad.resource=othersurface;assert(!correlate_native_launch_peer(launch,bad));
    bad=observed;bad.client_epoch++;assert(!current_native_launch_peer(*correlation,launch,bad));
    bad=observed;bad.domain.surface_epoch++;assert(!current_native_launch_peer(*correlation,launch,bad));
    bad=observed;bad.domain.window_seq=0;assert(!correlate_native_launch_peer(launch,bad));
    assert(write(boot[0],"x",1)==1);close(boot[0]);int status=0;assert(waitpid(child,&status,0)==child&&WIFEXITED(status)&&WEXITSTATUS(status)==0);
    // Original connector exited, but duplicate holder keeps client transport
    // alive: the live child/peer requirement fails regardless.
    assert(!current_native_launch_peer(*correlation,launch,observed));
    wl_client_destroy(client);wl_client_destroy(otherclient);wl_display_destroy(display);close(other[1]);close(f[1]);close(self);close(childfd);
}
