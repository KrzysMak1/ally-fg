/* Test-only bridge into the alternate translation unit. No executable entry. */
#define ALLY_WLR_PRIVATE_PLAN_ONLY
#include "xwayland/server.c"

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
	struct private_plan *p = ally_private_plan_create(&in);
	if (fault >= 10) {
		if (p || !in.spent) return -10;
		p = neutral_arguments(&in);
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
