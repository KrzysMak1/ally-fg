#ifndef ALLY_AFGP_H
#define ALLY_AFGP_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#define ALLY_AFGP_FRAME_BYTES 393216u
#define ALLY_AFGP_TEXTURE_BYTES 589824u
#define ALLY_AFGP_API_VERSION 1u
typedef struct ally_afgp_handle ally_afgp_handle;
enum ally_afgp_status {
    ALLY_AFGP_OK=0, ALLY_AFGP_EMPTY=1, ALLY_AFGP_BUSY=2,
    ALLY_AFGP_INVALID=-1, ALLY_AFGP_EXPIRED=-2, ALLY_AFGP_CLOSED=-3,
    ALLY_AFGP_FAILED=-4, ALLY_AFGP_PANIC=-5
};
enum ally_afgp_kind {
    ALLY_AFGP_PRIMED=2, ALLY_AFGP_STATIC=3, ALLY_AFGP_CUT=4,
    ALLY_AFGP_STALE=5, ALLY_AFGP_READY=6
};
typedef struct ally_afgp_result {
    uint64_t generation, first_id, second_id, remaining_ns;
    uint32_t kind, texture_bytes;
} ally_afgp_result;
uint32_t ally_afgp_api_version(void);
/* Explicit trusted Linux worker paths, bounded byte strings, not NUL terminated.
 * Control thread only. OK means dispatcher created, NOT NPU admission. */
int32_t ally_afgp_create(const uint8_t *python, size_t python_len,
    const uint8_t *worker, size_t worker_len, const uint8_t *models, size_t models_len,
    uint32_t trust_linux_contexts, uint32_t timeout_ms, ally_afgp_handle **out);
/* Packed BGRA, exact frame size. Absolute Linux CLOCK_MONOTONIC deadline (ns).
 * Copies input; no retained C pointers. Nonblocking worker/queue access.
 * Caller must provide valid, nonoverlapping memory and keep handle alive. */
int32_t ally_afgp_submit(const ally_afgp_handle *handle, uint64_t generation,
    uint64_t frame_id, uint64_t deadline_ns, const uint8_t *frame, size_t frame_len);
/* Requires exact caller-owned texture storage even for non-ready results.
 * On OK only READY writes 589824 LE bytes, t2/t3/t4 in order. Other kinds write
 * only result metadata. All non-OK statuses leave result/texture unchanged.
 * No verified-hardware flag. Caller gates exact retained pair and original deadline. */
int32_t ally_afgp_poll(const ally_afgp_handle *handle, ally_afgp_result *out,
    uint8_t *textures, size_t texture_len);
/* Control thread only; quiesce all concurrent calls first. Consumes handle
 * even on failure. Invalidate application-held results before stop. */
int32_t ally_afgp_stop(ally_afgp_handle *handle);
#ifdef __cplusplus
}
#endif
#endif
