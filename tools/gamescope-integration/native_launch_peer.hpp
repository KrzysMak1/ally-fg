#pragma once
#include "steam_game_selection.hpp"
#include <cstring>
#include <fcntl.h>
#include <linux/magic.h>
#include <optional>
#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/vfs.h>
#include <unistd.h>
#include <wayland-server-core.h>

namespace allyfg::gamescope_integration {
// This diagnostic proves only the exact kernel-recorded native client
// connector equals the owner's registered DIRECT child. It deliberately
// does not issue source_lease or launch_ownership_verified. A connected
// transport can be retained/inherited/passed while its original peer lives.
struct RegisteredNativeChild {
    SteamLaunch launch{};
    int child_pidfd=-1; // borrowed from independently verified launch owner
    pid_t pid=0;       // diagnostic corroboration, never authority alone
};
enum class NativeRole { Unknown,XdgToplevel,Xwayland,Layer,Popup };
struct NativeMainSurface {
    Domain domain{};
    uint64_t client_epoch=0; // external nonreusable wl_client lifetime epoch
    wl_client* client=nullptr;
    wl_resource* resource=nullptr;
    NativeRole role=NativeRole::Unknown;
    // Caller must hold exact live main wlr_surface and XDG toplevel ownership
    // on actual compositor owner thread, not stale pointers or client claims.
};
struct NativePeerCorrelation {
    SteamLaunch launch{};
    Domain domain{};
    uint64_t client_epoch=0;
    uint32_t resource_id=0;
    uint64_t pidfs_device=0,pidfs_inode=0;
    pid_t peer_pid=0;
    friend bool operator==(const NativePeerCorrelation&,const NativePeerCorrelation&)=default;
};
namespace native_peer_detail {
// Linux UAPI asm-generic/socket.h and linux/magic.h. No numeric PID fallback
// on older kernels lacking SO_PEERPIDFD or unique pidfs inode identity.
constexpr int peer_pidfd_option=77;
constexpr long pidfs_magic=0x50494446L;
struct OwnedFd {
    int fd=-1;
    explicit OwnedFd(int value):fd(value){}
    OwnedFd(const OwnedFd&)=delete;
    OwnedFd& operator=(const OwnedFd&)=delete;
    ~OwnedFd(){if(fd>=0)close(fd);}
};
struct PidObject {
    uint64_t device=0,inode=0;
    friend bool operator==(const PidObject&,const PidObject&)=default;
};
inline std::optional<PidObject> pidfs_object(int fd) noexcept {
    struct statfs fs{};struct stat st{};
    if constexpr(sizeof(unsigned long)<8||sizeof(ino_t)<8)return {}; // no 32-bit truncated inode comparison
    if(fd<0||fstatfs(fd,&fs)||fs.f_type!=pidfs_magic||fstat(fd,&st)||!st.st_ino)return {};
    return PidObject{uint64_t(st.st_dev),uint64_t(st.st_ino)};
}
inline bool live(int child,int peer,int socket) noexcept {
    pollfd fds[3]{{child,POLLIN,0},{peer,POLLIN,0},{socket,POLLRDHUP,0}};
    // Ordinary Wayland protocol traffic is not a disconnect. Never read or
    // alter the borrowed client socket or borrowed launch pidfd.
    return poll(fds,3,0)==0;
}
template<class T> inline bool socket_option(int fd,int name,T& value) noexcept {
    socklen_t len=sizeof(value);
    return getsockopt(fd,SOL_SOCKET,name,&value,&len)==0&&len==sizeof(value);
}
inline bool valid(const RegisteredNativeChild& a,const NativeMainSurface& b) noexcept {
    const auto& d=b.domain;const auto& l=a.launch;
    return getuid()!=0&&geteuid()==getuid()&&a.child_pidfd>=0&&a.pid>0&&
        l.steam_session&&l.launch_epoch&&l.app_id&&l.app_id!=769&&b.client_epoch&&
        b.client&&b.resource&&b.role==NativeRole::XdgToplevel&&d.app_id==l.app_id&&
        d.window_seq&&d.surface_epoch&&d.geometry_epoch&&d.display_epoch&&d.sdr_bgra8&&
        d.width>=2&&d.height>=2&&d.width<=1920&&d.height<=1080;
}
}
inline std::optional<NativePeerCorrelation> correlate_native_launch_peer(
    const RegisteredNativeChild& launch,const NativeMainSurface& source) noexcept {
    using namespace native_peer_detail;
    if(!valid(launch,source)||wl_resource_get_client(source.resource)!=source.client)return {};
    const char* cls=wl_resource_get_class(source.resource);
    if(!cls||std::strcmp(cls,"wl_surface")!=0)return {};
    const uint32_t resource_id=wl_resource_get_id(source.resource);
    if(!resource_id)return {};
    const int fd=wl_client_get_fd(source.client);
    int domain=0,type=0,accepting=0;ucred cred{};
    if(fd<0||!socket_option(fd,SO_DOMAIN,domain)||domain!=AF_UNIX||
       !socket_option(fd,SO_TYPE,type)||type!=SOCK_STREAM||
       !socket_option(fd,SO_ACCEPTCONN,accepting)||accepting||
       !socket_option(fd,SO_PEERCRED,cred)||cred.pid!=launch.pid||cred.uid!=getuid())return {};
    pid_t cached_pid=0;uid_t cached_uid=0;gid_t cached_gid=0;
    wl_client_get_credentials(source.client,&cached_pid,&cached_uid,&cached_gid);
    if(cached_pid!=cred.pid||cached_uid!=cred.uid||cached_gid!=cred.gid)return {};
    int peer=-1;socklen_t size=sizeof(peer);
    const int result=getsockopt(fd,SOL_SOCKET,peer_pidfd_option,&peer,&size);
    if(result)return {};
    OwnedFd peer_owner(peer);
    if(size!=sizeof(peer)||peer<0||fcntl(peer,F_SETFD,FD_CLOEXEC)==-1)return {};
    // Kernel pidfs gives a process object identity, not a reopened /proc PID.
    // Both descriptors are open and live across comparison; same nonzero
    // pidfs device/inode means the exact same kernel process object.
    if(!live(launch.child_pidfd,peer,fd))return {};
    auto child=pidfs_object(launch.child_pidfd),p=pidfs_object(peer);
    if(!child||!p||*child!=*p||!live(launch.child_pidfd,peer,fd))return {};
    return NativePeerCorrelation{launch.launch,source.domain,source.client_epoch,resource_id,
        child->device,child->inode,cred.pid};
}
inline bool current_native_launch_peer(const NativePeerCorrelation& old,
    const RegisteredNativeChild& launch,const NativeMainSurface& source) noexcept {
    const auto current=correlate_native_launch_peer(launch,source);
    return current&&*current==old;
}
}
