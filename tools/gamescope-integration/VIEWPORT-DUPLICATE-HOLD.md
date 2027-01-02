# Same-buffer viewport metadata transition — prerequisite, acceptance HOLD

The pinned Stage9 + viewport metadata + viewport sample profile has a
specific stock duplicate path. In `xwayland_surface_commit`, wlroots can
commit the same buffer again after viewport-only state changes; the owner
takes a buffer lock and `PrepareCommit` transfers per-commit explicit
acquire/release points, timing and feedback plus the immutable viewport
snapshot. This happens before the owner processes its queue.

`update_wayland_res` first invalidates any cached diagnostic source tag
(`allyFgSourceCommit=0`). After its existing current-surface/damage policy,
it scans the window's commit queue for any matching buffer. If one exists
and there is no swapchain feedback, presentation feedback or timing serial,
it discards the duplicate, emits the matching buffer unlock, and sets
`receivedDoneCommit` for frame-callback forward progress. It does not
compare viewport metadata. This existing behavior remains unchanged.

`commit_t::allyFgViewport` is const. Replacing it on an old commit or
painting the old texture with the new event's metadata would fabricate
an association with a retired/substituted commit. Nor is bypassing the
duplicate branch diagnostic-only: `import_commit` allocates a new
stock commit ID and reuses a memoized Vulkan texture for the same buffer;
later code can replace that backend framebuffer's release point and write
a new source tag, import an acquire event, enqueue a waitable commit, and
advance the selected/held base commit and stock repaint. The old commit's
destructor independently discards feedback/timing and unlocks its buffer.
The existing stock diagnostic requires exact current texture source tag,
acquire and release points. The old and new shared-image release
ownership cannot be inferred merely from equal buffer pointer or a
different viewport snapshot. An earlier timeline point may be signalled
or replaced while another reader still owns the image.

For this reason the **only** implementation here is the inactive, pure
`classify_viewport_duplicate` prerequisite. It is not called by stock code,
has no runtime environment toggle, stores no new commit state, does not
acquire a resource, and never authorizes retaining/painting/submitting a
duplicate. A future owner must independently establish explicit viewport
metadata+sample profile, previous commit is the latest relevant one
(not any older matching queue entry), same live selected main surface,
same exact retained buffer, valid previous nonzero commit identity and
existing stock feedback-free duplicate conditions. These caller facts
are neither discovered nor authenticated by the helper. Both snapshots
must have exact valid canonical geometry, same raw buffer dimensions,
and nonempty legal crop texel-center bounds.

The classifier compares logical dimensions, raw crop box, exact affine
origin and signed horizontal/vertical axes. A changed crop, orientation,
or logical destination can classify Changed even with unchanged
wrapping 32-bit wlroots surface sequence. Sequence equality/difference
does not establish order. Equivalent implicit/explicit full source or
scale/destination spellings with identical actual geometry classify
Unchanged. Missing, inconsistent, unqualified or unsupported inputs
cannot classify Changed. No generation or FG-authority marker is minted.

Before implementing any actual acceptance, a reviewed owner path must
prove per-new-commit buffer/acquire/release lifetime even across shared
texture/backend framebuffer and old held/queued/in-flight commands,
bounded ordering and FIFO behavior, exact frame/present feedback,
surface reassociation and invalidation, and no stock repaint/VRR,
input, direct-plane or global protocol behavior change in the inactive
profile. A viewport-only state transition is not evidence that the old
texture contents were still valid. This audit deliberately does not
override the existing duplicate discard/acknowledgement path.

## Tests

```sh
g++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic \
    tools/gamescope-integration/test_viewport_duplicate_policy.cpp -o /tmp/viewport-duplicate
/tmp/viewport-duplicate
python3 -B tools/gamescope-integration/verify_viewport_duplicate_source.py "$EXACT_PATCHED_SOURCE"
```

The neutral fixture exercises explicit profile/context rejection,
sequence-only and wrap cases, all eight transforms, equivalent geometry
spellings, changed crop and destination, inconsistent actual raw boxes,
subtexel crops with no legal centers, mismatched raw extent and absent
metadata. The source verifier checks seven exact blobs of the earlier
Stage9 + metadata + sample profile and actual ordered duplicate/feedback/
import/held-commit/lifetime source semantics. It does not compile or run
Gamescope, alter the stock code, sample a frame or activate FG.

Actual hosted verification at ally-fg
`c2dcd0d26e90992dee940846e03792f2eb2e3e2f`: [Linux source job
53222051089/164814811007](https://github.com/KrzysMak1/ally-fg/actions/runs/53222051089/job/164814811007)
compiled and ran the strict neutral classifier successfully. The independent
[viewport-sample compile job 53222051078/164814811109](https://github.com/KrzysMak1/ally-fg/actions/runs/53222051078/job/164814811109)
logged the exact sampled-profile duplicate discard/import/feedback/lease/
held-commit source audit PASS without stock change, then linked 719/719
steps. These are source/neutral and full-build evidence only: actual stock
duplicate acceptance, live reader lifetime, compositor execution and
generated presentation remain HOLD.
