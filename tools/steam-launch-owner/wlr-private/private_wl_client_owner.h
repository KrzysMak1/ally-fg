/* Inactive private wl_client identity observation; no global or source grant. */
#ifndef ALLY_PRIVATE_WL_CLIENT_OWNER_H
#define ALLY_PRIVATE_WL_CLIENT_OWNER_H
#include <stdbool.h>
#include <stdint.h>
#include <sys/types.h>
#include <sys/stat.h>
#include <wayland-server-core.h>
struct private_wl_owner {
    struct wl_client *client;
    struct wl_listener destroyed;
    struct stat server_id, peer_id, pidfd_id;
    pid_t owner_pid, child_pid;
    uid_t owner_uid; gid_t owner_gid;
    uint64_t epoch, birth, owner_thread;
    int peer_fd, pidfd, role;
    bool created, spent, revoked, cleanup_uncertain, client_quarantined;
};
/* Zero-initialized, serialized sole owner. Creates only a private socketpair
 * and its own wl_client. Borrowed peer FD is valid until bind or revoke;
 * trusted direct child launcher alone inherits its exact fixed role. */
bool private_wl_prepare(struct private_wl_owner *,struct wl_display *,uint64_t epoch);
int private_wl_peer(const struct private_wl_owner *);
/* Actual independently retained direct child and start ticks; caller owns
 * original pidfd. The helper owns only a fresh duplicate. */
bool private_wl_bind(struct private_wl_owner *,pid_t child,uint64_t birth,int pidfd,int role);
struct wl_client *private_wl_current(struct private_wl_owner *,uint64_t epoch);
bool private_wl_revoke(struct private_wl_owner *);
#endif
