#define _GNU_SOURCE
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-client.h>
#include "xdg-shell.h"
#include "presentation-time.h"

#include "af02.h"
static struct wl_compositor *compositor;
static struct wl_shm *shm;
static struct xdg_wm_base *wm;
static struct wp_presentation *presentation;
static int configured, closed, callbacks, presented, discarded;

static void ping(void *data, struct xdg_wm_base *base, uint32_t serial) {
    xdg_wm_base_pong(base, serial);
}

static void clock_id(void *data, struct wp_presentation *p, uint32_t id) {
    fprintf(stderr, "clock_id=%u\n", id);
}

static const struct xdg_wm_base_listener wm_events = { .ping = ping };
static const struct wp_presentation_listener clock_events = { .clock_id = clock_id };

static void global(void *data, struct wl_registry *r, uint32_t name,
                   const char *iface, uint32_t version) {
    if (!strcmp(iface, "wl_compositor"))
        compositor = wl_registry_bind(r, name, &wl_compositor_interface, 1);
    else if (!strcmp(iface, "wl_shm"))
        shm = wl_registry_bind(r, name, &wl_shm_interface, 1);
    else if (!strcmp(iface, "xdg_wm_base")) {
        wm = wl_registry_bind(r, name, &xdg_wm_base_interface, 1);
        xdg_wm_base_add_listener(wm, &wm_events, NULL);
    } else if (!strcmp(iface, "wp_presentation")) {
        presentation = wl_registry_bind(r, name, &wp_presentation_interface, 1);
        wp_presentation_add_listener(presentation, &clock_events, NULL);
    }
}

static void removed(void *data, struct wl_registry *r, uint32_t name) {}
static const struct wl_registry_listener globals = { global, removed };

static void configure(void *data, struct xdg_surface *s, uint32_t serial) {
    xdg_surface_ack_configure(s, serial);
    configured = 1;
}

static void size_hint(void *data, struct xdg_toplevel *t, int32_t width,
                      int32_t height, struct wl_array *states) {}
static void stop(void *data, struct xdg_toplevel *t) { closed = 1; }
static const struct xdg_surface_listener config_events = { .configure = configure };
static const struct xdg_toplevel_listener top_events = {
    .configure = size_hint, .close = stop
};

static void done(void *data, struct wl_callback *cb, uint32_t time) {
    callbacks++;
    wl_callback_destroy(cb);
}
static const struct wl_callback_listener frame_events = { done };

static void output(void *data, struct wp_presentation_feedback *f, struct wl_output *o) {}
static void shown(void *data, struct wp_presentation_feedback *f, uint32_t hi,
                  uint32_t lo, uint32_t ns, uint32_t refresh, uint32_t seq_hi,
                  uint32_t seq_lo, uint32_t flags) {
    fprintf(stderr, "frame=%d presented=%llu.%09u refresh_ns=%u flags=%u\n",
           *(int *)data, ((unsigned long long)hi << 32) | lo, ns, refresh, flags);
    presented++;
    wp_presentation_feedback_destroy(f);
}
static void dropped(void *data, struct wp_presentation_feedback *f) {
    fprintf(stderr, "frame=%d discarded\n", *(int *)data);
    discarded++;
    wp_presentation_feedback_destroy(f);
}
static const struct wp_presentation_feedback_listener feedback = { output, shown, dropped };

static void timeout(int sig) { _exit(124); }

int main(int argc, char **argv) {
    struct stat st;
    if (argc != 3 || strcmp(argv[1], "--window") || !*argv[2] ||
        strlen(argv[2]) > 3 || strspn(argv[2], "0123456789") != strlen(argv[2]) ||
        atoi(argv[2]) < 1 || atoi(argv[2]) > 120 ||
        fstat(0, &st) || !S_ISFIFO(st.st_mode)) {
        fprintf(stderr, "usage: trusted-producer | receive --window REAL_COUNT (1..120)\n");
        return 2;
    }
    int count = atoi(argv[2]);
    signal(SIGALRM, timeout);
    alarm(15);
    struct record r = header();
    if (r.kind != 1 || r.first != 1 || r.generation != 1) fail("initial frame");
    const uint64_t origin = r.pts;
    const unsigned bytes = r.bytes;
    unsigned char *rgba = malloc(bytes);
    if (!rgba) fail("allocation");
    struct wl_display *d = wl_display_connect(NULL);
    if (!d) { perror("Wayland connection"); return 1; }
    struct wl_registry *registry = wl_display_get_registry(d);
    wl_registry_add_listener(registry, &globals, NULL);
    if (wl_display_roundtrip(d) < 0 || !compositor || !wm || !shm) {
        fprintf(stderr, "Need wl_compositor, wl_shm and xdg_wm_base\n");
        return 1;
    }

    struct wl_surface *s = wl_compositor_create_surface(compositor);
    struct xdg_surface *role = xdg_wm_base_get_xdg_surface(wm, s);
    xdg_surface_add_listener(role, &config_events, NULL);
    struct xdg_toplevel *top = xdg_surface_get_toplevel(role);
    xdg_toplevel_add_listener(top, &top_events, NULL);
    xdg_toplevel_set_title(top, "Ally AF02 diagnostic");
    wl_surface_commit(s);
    while (!configured && !closed)
        if (wl_display_dispatch(d) < 0) return 1;
    if (closed) return 1;


    int fd = memfd_create("ally-af02", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, 2*bytes)) fail("memfd");
    uint32_t *pixels = mmap(NULL, 2*bytes, PROT_WRITE, MAP_SHARED, fd, 0);
    if (pixels == MAP_FAILED) fail("mapping");
    struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, 2*bytes);
    close(fd);
    int busy[2] = {0}, ids[239], sent = 0, late = 0, real = 0;
    struct wl_buffer *buffers[2];
    for (int i = 0; i < 2; i++) {
        buffers[i] = wl_shm_pool_create_buffer(pool, i*bytes, r.w, r.h,
                                               r.w*4, WL_SHM_FORMAT_XRGB8888);
        wl_buffer_add_listener(buffers[i], &releases, &busy[i]);
    }
    struct record prev = {0}, next = {0};
    uint64_t start = 0;
    while (real < count) {
        if (real) successor(prev, r);
        if (fread(rgba, 1, bytes, stdin) != bytes) fail("short pixels");
        if (r.kind == 2) {
            next = header();
            successor(prev, next);
            if (next.kind != 1 || next.generation != prev.generation ||
                next.first != r.second || r.pts != prev.pts+(next.pts-prev.pts)/2)
                fail("invalid midpoint");
        } else {
            prev = r;
            real++;
        }
        if (!start) start = now_ns();
        uint64_t delta = r.pts-origin;
        if (delta >= 15000000000ULL) fail("timeline exceeds deadline");
        uint64_t target = start + delta;
        struct timespec when = {target/1000000000, target%1000000000};
        if (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &when, NULL))
            fail("pacing");
        while (!closed && (callbacks < sent || (busy[0] && busy[1])))
            if (wl_display_dispatch(d) < 0) fail("dispatch");
        if (closed) fail("closed");
        if (real < count && now_ns() > target + 100000000) {
            late++;
        } else {
            int slot = busy[0] ? 1 : 0;
            uint32_t *dst = pixels + slot*(bytes/4);
            for (unsigned j = 0; j < bytes; j += 4)
                dst[j/4] = 0xff000000u | (rgba[j]<<16) | (rgba[j+1]<<8) | rgba[j+2];
            busy[slot] = 1;
            wl_surface_attach(s, buffers[slot], 0, 0);
            wl_surface_damage(s, 0, 0, r.w, r.h);
            wl_callback_add_listener(wl_surface_frame(s), &frame_events, NULL);
            if (presentation) {
                ids[sent] = sent;
                wp_presentation_feedback_add_listener(
                    wp_presentation_feedback(presentation, s), &feedback, &ids[sent]);
            }
            wl_surface_commit(s);
            wl_display_flush(d);
            sent++;
        }
        if (real < count) r = r.kind == 2 ? next : header();
    }
    if (getc(stdin) != EOF || ferror(stdin)) fail("expected EOF");
    while (!closed && (callbacks < sent || (presentation && presented+discarded < sent)))
        if (wl_display_dispatch(d) < 0) fail("final dispatch");
    fprintf(stderr, "real=%d submitted=%d late=%d\n", real, sent, late);
    wl_buffer_destroy(buffers[0]);
    wl_buffer_destroy(buffers[1]);
    munmap(pixels, 2*bytes);
    free(rgba);
    fprintf(stderr, "callbacks=%d feedback=%s presented=%d discarded=%d\n",
           callbacks, presentation ? "yes" : "no", presented, discarded);
    wl_shm_pool_destroy(pool);
    xdg_toplevel_destroy(top);
    xdg_surface_destroy(role);
    wl_surface_destroy(s);
    if (presentation) wp_presentation_destroy(presentation);
    xdg_wm_base_destroy(wm);
    wl_shm_destroy(shm);
    wl_compositor_destroy(compositor);
    wl_registry_destroy(registry);
    wl_display_flush(d);
    wl_display_disconnect(d);
    return closed || discarded ? 1 : 0;
}
