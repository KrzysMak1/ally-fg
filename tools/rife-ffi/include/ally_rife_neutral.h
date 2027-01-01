#ifndef ALLY_RIFE_NEUTRAL_H
#define ALLY_RIFE_NEUTRAL_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
/* Test-only API. Symbols absent from default production library. */
#define ALLY_RIFE_NEUTRAL_API_VERSION 1u
#define ALLY_RIFE_REDUCED_BYTES 1179648u
#define ALLY_RIFE_FLOW_BYTES 1572864u
#define ALLY_RIFE_MASK_BYTES 393216u
typedef struct ally_rife_neutral_handle ally_rife_neutral_handle;
enum ally_rife_neutral_status {
    ALLY_RIFE_OK=0, ALLY_RIFE_BUSY=1, ALLY_RIFE_EMPTY=2,
    ALLY_RIFE_INVALID=-1, ALLY_RIFE_EXPIRED=-2, ALLY_RIFE_CLOSED=-3,
    ALLY_RIFE_FAILED=-4, ALLY_RIFE_PANIC=-5, ALLY_RIFE_PANIC_CONSUMED=-6
};
enum ally_rife_neutral_phase {
    ALLY_RIFE_ADMITTING=1, ALLY_RIFE_IDLE=2, ALLY_RIFE_COPYING=3,
    ALLY_RIFE_PENDING=4, ALLY_RIFE_READY=5, ALLY_RIFE_FINISHING=6,
    ALLY_RIFE_CANCELING=7, ALLY_RIFE_COMPLETE=8, ALLY_RIFE_CANCELED=9,
    ALLY_RIFE_FAILED_PHASE=10, ALLY_RIFE_CLEANUP_PENDING=11, ALLY_RIFE_CLEANUP_UNKNOWN=12,
    ALLY_RIFE_DROP_ACK_PENDING_V2=13
};
enum ally_rife_neutral_fixture {
    ALLY_RIFE_FIXTURE_NORMAL=0, ALLY_RIFE_FIXTURE_STALL=1,
    ALLY_RIFE_FIXTURE_BAD_STATUS=2, ALLY_RIFE_FIXTURE_NO_RECEIPT=3,
    ALLY_RIFE_FIXTURE_BAD_EXIT=4
};
typedef struct ally_rife_pair_v1 {
    uint64_t generation, pair, first, second;
    uint32_t width, height;
    uint64_t a_pts, b_pts, deadline;
} ally_rife_pair_v1;
typedef struct ally_rife_neutral_config {
    uint64_t generation, admission_deadline;
    uint32_t fixture, reserved;
} ally_rife_neutral_config;
typedef struct ally_rife_neutral_state {
    ally_rife_pair_v1 key;
    uint32_t phase, hardware_verified, process_retired, reserved;
} ally_rife_neutral_state;
typedef struct ally_rife_neutral_result {
    ally_rife_pair_v1 key;
    uint8_t model[32], report[32], profile[32], fields[32];
    uint8_t source_a[32], source_b[32];
    uint32_t flow_bytes, mask_bytes, hardware_verified, reserved;
} ally_rife_neutral_result;
/* Explicit v2 neutral-only extension. V1 handles refuse drop operations.
 * No stale field bytes are copied. Only exact metadata acknowledgment can
 * advance DROP_ACK_PENDING to IDLE; a dropped anchor may never be reused. */
#define ALLY_RIFE_NEUTRAL_DROP_API_VERSION 2u
#define ALLY_RIFE_NEUTRAL_DROP_DISPOSITION 1u
typedef struct ally_rife_neutral_drop_ack_v2 {
    ally_rife_neutral_result evidence;
    uint32_t version, disposition, reserved[2];
} ally_rife_neutral_drop_ack_v2;
uint32_t ally_rife_neutral_drop_api_version(void);
int32_t ally_rife_neutral_create_drop_v2(const ally_rife_neutral_config *, ally_rife_neutral_handle **);
int32_t ally_rife_neutral_discard_ready_v2(const ally_rife_neutral_handle *, const ally_rife_pair_v1 *, ally_rife_neutral_drop_ack_v2 *);
int32_t ally_rife_neutral_confirm_drop_v2(const ally_rife_neutral_handle *, const ally_rife_neutral_drop_ack_v2 *);

/* Clock: absolute Linux CLOCK_MONOTONIC ns. Create only neutral fixtures,
 * explicitly test-only. OK = async worker created, not admission. */
uint32_t ally_rife_neutral_api_version(void);
int32_t ally_rife_neutral_create(const ally_rife_neutral_config *, ally_rife_neutral_handle **);
/* Each BGRA buffer exact width*height*4; each reduced RGB buffer exact
 * ALLY_RIFE_REDUCED_BYTES LE float32 NCHW. Copies all four buffers; no C
 * pointer retained. One pair outstanding through READY and take. */
int32_t ally_rife_neutral_submit(const ally_rife_neutral_handle *, const ally_rife_pair_v1 *,
    const uint8_t *a, size_t a_bytes, const uint8_t *b, size_t b_bytes,
    const uint8_t *reduced_a, size_t reduced_a_bytes,
    const uint8_t *reduced_b, size_t reduced_b_bytes);
int32_t ally_rife_neutral_poll(const ally_rife_neutral_handle *, ally_rife_neutral_state *);
/* One-shot exact expected key. Only after matching RA01 + SA01: copies
 * LE RGBA32F backward flow and R32F A mask. No callbacks or pointers
 * into worker storage. Caller must independently check current source
 * and deadline before use; hardware_verified is always zero. */
int32_t ally_rife_neutral_take(const ally_rife_neutral_handle *, const ally_rife_pair_v1 *,
    ally_rife_neutral_result *, uint8_t *flow, size_t flow_bytes,
    uint8_t *mask, size_t mask_bytes);
/* Idle after >=1 taken pair; bounded terminal deadline. Completion means
 * neutral transport and exact owned groups reaped, not hardware. */
int32_t ally_rife_neutral_finish(const ally_rife_neutral_handle *, uint64_t deadline);
/* Invalidate immediately and asynchronously retire exact groups. Calling
 * again in CLEANUP_PENDING requests a bounded cleanup retry. */
int32_t ally_rife_neutral_cancel(const ally_rife_neutral_handle *);
/* After terminal process_retired and all calls quiesced. OK and
 * PANIC_CONSUMED both consume the handle (joined worker returned/panicked,
 * respectively); never retry or access it. BUSY retains a live handle.
 * Ordinary PANIC from other calls does not consume. Never destroys an
 * active/cleanup-pending worker. */
int32_t ally_rife_neutral_destroy(ally_rife_neutral_handle *);
#ifdef __cplusplus
}
#endif
#endif
