// AF02 fixed-geometry diagnostic reader. Hold generated pixels until the
// following real header confirms their identity and midpoint.
#include <stdint.h>
#include <sys/stat.h>
#include <time.h>

struct record {
    uint32_t w, h, bytes;
    uint64_t pts, generation, first, second;
    int kind;
};

static uint64_t le(const unsigned char *p, unsigned n) {
    uint64_t x = 0;
    while (n) x = (x << 8) | p[--n];
    return x;
}

static void fail(const char *msg) {
    fprintf(stderr, "AF02: %s\n", msg);
    exit(1);
}

static struct record header(void) {
    unsigned char b[64];
    if (fread(b, 1, sizeof b, stdin) != sizeof b) fail("short header");
    struct record r = {
        .kind = le(b+8, 2), .w = le(b+12, 4), .h = le(b+16, 4),
        .bytes = le(b+24, 4), .pts = le(b+32, 8), .generation = le(b+40, 8),
        .first = le(b+48, 8), .second = le(b+56, 8)
    };
    if (memcmp(b, "AF02RGBA", 8) || le(b+10, 2) || le(b+28, 4) ||
        !r.w || !r.h || r.w > 1920 || r.h > 1080 ||
        le(b+20, 4) != r.w*4 || r.bytes != r.w*r.h*4 ||
        r.pts == UINT64_MAX || !r.first || !r.generation ||
        !((r.kind == 1 && r.first == r.second) ||
          (r.kind == 2 && r.first < r.second))) fail("invalid header");
    return r;
}

static void successor(struct record prev, struct record r) {
    if (r.w != prev.w || r.h != prev.h) fail("geometry change");
    if (r.pts <= prev.pts) fail("PTS regression");
    if (r.generation == prev.generation) {
        if (r.kind == 1 ? r.first != prev.first+1 :
            (r.first != prev.first || r.second != prev.first+1)) fail("frame ID");
    } else if (r.generation != prev.generation+1 || r.kind != 1 || r.first != 1)
        fail("generation reset");
}

static uint64_t now_ns(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) fail("clock");
    return (uint64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

static void release(void *busy, struct wl_buffer *buf) {
    *(int *)busy = 0;
}
static const struct wl_buffer_listener releases = { release };
