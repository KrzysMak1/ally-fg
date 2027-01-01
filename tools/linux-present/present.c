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

enum { W = 320, H = 180, BYTES = W * H * 4, COUNT = 3 };
static struct wl_compositor *compositor;
static struct wl_shm *shm;
static struct xdg_wm_base *wm;
static struct wp_presentation *presentation;
static int configured, closed, callbacks, presented, discarded;

static void ping(void *data, struct xdg_wm_base *base, uint32_t serial) {
    xdg_wm_base_pong(base, serial);
}

static void clock_id(void *data, struct wp_presentation *p, uint32_t id) {
    printf("clock_id=%u\n", id);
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
    printf("frame=%d presented=%llu.%09u refresh_ns=%u flags=%u\n",
           *(int *)data, ((unsigned long long)hi << 32) | lo, ns, refresh, flags);
    presented++;
    wp_presentation_feedback_destroy(f);
}
static void dropped(void *data, struct wp_presentation_feedback *f) {
    printf("frame=%d discarded\n", *(int *)data);
    discarded++;
    wp_presentation_feedback_destroy(f);
}
static const struct wp_presentation_feedback_listener feedback = { output, shown, dropped };

static void timeout(int sig) { _exit(124); }

int main(int argc, char **argv) {
    if (argc != 2 || strcmp(argv[1], "--window")) {
        fprintf(stderr, "usage: present --window\n");
        return 2;
    }
    signal(SIGALRM, timeout);
    alarm(5);
    struct wl_display *d = wl_display_connect(NULL);
    if (!d) { perror("Wayland connection"); return 1; }
    struct wl_registry *r = wl_display_get_registry(d);
    wl_registry_add_listener(r, &globals, NULL);
    if (wl_display_roundtrip(d) < 0 || !compositor || !wm || !shm) {
        fprintf(stderr, "Need wl_compositor, wl_shm and xdg_wm_base\n");
        return 1;
    }

    struct wl_surface *s = wl_compositor_create_surface(compositor);
    struct xdg_surface *role = xdg_wm_base_get_xdg_surface(wm, s);
    xdg_surface_add_listener(role, &config_events, NULL);
    struct xdg_toplevel *top = xdg_surface_get_toplevel(role);
    xdg_toplevel_add_listener(top, &top_events, NULL);
    xdg_toplevel_set_title(top, "Ally synthetic presentation probe");
    wl_surface_commit(s);
    while (!configured && !closed)
        if (wl_display_dispatch(d) < 0) return 1;
    if (closed) return 1;

    // Separate immutable slices avoid overwriting a compositor-owned buffer.
    int fd = memfd_create("ally-colors", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, COUNT * BYTES)) { perror("memfd"); return 1; }
    uint32_t *pixels = mmap(NULL, COUNT * BYTES, PROT_WRITE, MAP_SHARED, fd, 0);
    if (pixels == MAP_FAILED) { perror("mmap"); return 1; }
    const uint32_t colors[COUNT] = { 0xffba4860, 0xff36aa83, 0xff4285ce };
    for (int i = 0; i < COUNT; i++)
        for (int p = 0; p < W * H; p++)
            pixels[i * W * H + p] = colors[i];
    munmap(pixels, COUNT * BYTES);
    struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, COUNT * BYTES);
    close(fd);
    int ids[COUNT];
    for (int i = 0; i < COUNT; i++) {
        struct wl_buffer *buf = wl_shm_pool_create_buffer(
            pool, i * BYTES, W, H, W * 4, WL_SHM_FORMAT_XRGB8888);
        wl_surface_attach(s, buf, 0, 0);
        wl_surface_damage(s, 0, 0, W, H);
        wl_callback_add_listener(wl_surface_frame(s), &frame_events, NULL);
        if (presentation) {
            ids[i] = i;
            wp_presentation_feedback_add_listener(
                wp_presentation_feedback(presentation, s), &feedback, &ids[i]);
        }
        wl_surface_commit(s);
        while (callbacks <= i && !closed)
            if (wl_display_dispatch(d) < 0) return 1;
        if (closed) return 1;
        wl_buffer_destroy(buf);
    }
    while (presentation && presented + discarded < COUNT && !closed)
        if (wl_display_dispatch(d) < 0) return 1;
    printf("callbacks=%d feedback=%s presented=%d discarded=%d\n",
           callbacks, presentation ? "yes" : "no", presented, discarded);
    wl_shm_pool_destroy(pool);
    xdg_toplevel_destroy(top);
    xdg_surface_destroy(role);
    wl_surface_destroy(s);
    if (presentation) wp_presentation_destroy(presentation);
    xdg_wm_base_destroy(wm);
    wl_shm_destroy(shm);
    wl_compositor_destroy(compositor);
    wl_registry_destroy(r);
    wl_display_flush(d);
    wl_display_disconnect(d);
    return closed || discarded ? 1 : 0;
}
