/* Test-only bridge into the alternate translation unit. No executable entry. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdarg.h>
#include <unistd.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <stddef.h>
#include <string.h>
/* Inject a substitution of a fresh duplicate solely inside the neutral
 * fixture. The production plan never sees this interception. */
static int replacement = -1;
static int injected_duplicate = -1;
static int fixture_fcntl(int fd, int cmd, ...) {
	int result;
	if (cmd == F_DUPFD_CLOEXEC) {
		va_list args;
		va_start(args, cmd);
		int minimum = va_arg(args, int);
		va_end(args);
		result = fcntl(fd, cmd, minimum);
		if (result >= 0 && replacement >= 0) {
			if (dup3(replacement, result, O_CLOEXEC) < 0) {
				close(result);
				return -1;
			}
			injected_duplicate = result;
			replacement = -1;
		}
		return result;
	}
	return fcntl(fd, cmd);
}
static int simulate_named_local;
/* Pin the peer as a real socketpair, but simulate a named local endpoint
 * for the negative shape test on hosts that block actual AF_UNIX bind. */
static int fixture_getsockname(int fd, struct sockaddr *addr, socklen_t *len) {
	socklen_t capacity = *len;
	int result = getsockname(fd, addr, len);
	const char path[] = "/private/neutral-wm.sock";
	if (result == 0 && simulate_named_local && addr->sa_family == AF_UNIX &&
			*len == offsetof(struct sockaddr_un, sun_path) &&
			capacity >= offsetof(struct sockaddr_un, sun_path) + sizeof(path)) {
		memcpy(((struct sockaddr_un *)addr)->sun_path, path, sizeof(path));
		*len = offsetof(struct sockaddr_un, sun_path) + sizeof(path);
	}
	return result;
}
#define getsockname fixture_getsockname
#define fcntl fixture_fcntl
#define ALLY_WLR_PRIVATE_PLAN_ONLY
#include "xwayland/server.c"
#undef fcntl
#undef getsockname

/* Unit scope only. Test the argument builder with a non-listening channel
 * after confirming that the public preparation path rejects it. */
static struct private_plan *neutral_arguments(struct private_input *in) {
	struct private_plan *p = calloc(1, sizeof(*p));
	if (!p) return NULL;
	for (int i = 0; i < ROLES; ++i) p->fd[i] = -1;
	for (int i = 0; i < ROLES; ++i) {
		p->held[i] = in->expected[i];
		p->fd[i] = fcntl(in->fd[i], F_DUPFD_CLOEXEC, 3);
		if (p->fd[i] < 0) goto fail;
	}
	if (fill_arguments(p, in->display)) return p;
fail:
	ally_private_plan_destroy(&p);
	return NULL;
}

int inspect_plan(int *fds, int display, int fault) {
	struct private_input in = {.owner = getpid(), .display = display};
	for (int i = 0; i < ROLES; ++i) {
		in.fd[i] = fds[i];
		if (fstat(fds[i], &in.expected[i])) return -1;
	}
	if (fault == 1) in.expected[NODE].st_ino++;
	if (fault == 2) in.owner++;
	if (fault == 3) in.fd[LISTEN] = -1;
	if (fault == 7) {
		replacement = fds[DIRECTORY];
		injected_duplicate = -1;
	}
	struct private_plan *p = ally_private_plan_create(&in);
	if (fault == 7) {
		replacement = -1;
		if (p || !in.spent || injected_duplicate < 0) return -13;
		/* Rejected substituted fresh duplicate was closed, not leaked. */
		return fcntl(injected_duplicate, F_GETFD) < 0 ? 0 : -14;
	}
	if (fault >= 10) {
		if (p || !in.spent) return -10;
		simulate_named_local = fault == 17;
		p = neutral_arguments(&in);
		simulate_named_local = 0;
		fault -= 10;
	}
	if (!p) return 0;
	if (ally_private_plan_create(&in)) return -2;
	const char *expected[] = {"/usr/bin/Xwayland", ":42", "-rootless", "-terminate",
		"-nolisten", "tcp", "-listenfd", p->listener, "-auth", p->auth,
		"-displayfd", p->notify, "-wm", p->wm};
	for (size_t i = 0; i < sizeof(expected)/sizeof(*expected); ++i) {
		if (!p->argv[i] || strcmp(p->argv[i], expected[i])) return -3;
	}
	if (p->argv[14] || p->envp[1] || p->envp[0] != p->wayland ||
			atoi(p->listener) != p->fd[LISTEN] || atoi(p->notify) != p->fd[NOTIFY] ||
			atoi(p->wm) != p->fd[WM] || strncmp(p->wayland, "WAYLAND_SOCKET=", 15) ||
			atoi(p->wayland + 15) != p->fd[WAYLAND]) return -4;
	struct stat auth;
	if (stat(p->auth, &auth) || !same(&auth, &in.expected[AUTH])) return -5;
	for (int i = 0; i < ROLES; ++i) {
		if (fcntl(p->fd[i], F_GETFD) != FD_CLOEXEC || p->fd[i] == fds[i]) return -6;
	}
	if (fault == 5 || fault == 6) {
		int changed = p->fd[fault == 5 ? AUTH : LISTEN];
		if (fcntl(changed, fault == 5 ? F_SETFD : F_SETFL, 0) != 0) return -11;
		if (ally_private_plan_destroy(&p) || p || fcntl(changed, F_GETFD) >= 0) return -12;
		/* The plan closed its own exact duplicate and did not repair shared flags. */
		if (fault == 6 && (fcntl(fds[LISTEN], F_GETFL) & O_NONBLOCK)) return -15;
		return 2;
	}
	if (fault == 4) {
		int replaced = p->fd[NOTIFY];
		if (dup3(fds[DIRECTORY], replaced, O_CLOEXEC) < 0) return -7;
		if (ally_private_plan_destroy(&p) || fcntl(replaced, F_GETFD) < 0) return -8;
		close(replaced);
		return 2;
	}
	return ally_private_plan_destroy(&p) && !p ? 1 : -9;
}

int seal_placeholder(int fd) {
	return fcntl(fd, F_ADD_SEALS,
		F_SEAL_WRITE | F_SEAL_SEAL | F_SEAL_GROW | F_SEAL_SHRINK);
}

int check_address(const char *bytes, size_t len) {
	struct sockaddr_un addr = {.sun_family = AF_UNIX};
	if (len > sizeof(addr.sun_path)) return -1;
	memcpy(addr.sun_path, bytes, len);
	return address_matches(7, &addr, offsetof(struct sockaddr_un, sun_path) + len);
}
