#pragma once

namespace allyfg::gamescope_integration {
// Only synchronous, compositor-thread borrows. No successful lease state.
enum class SourceBlock { Stale, Image, Acquire, Release, MissingBackendHandoff };

template<class Base, class Commit, class Texture, class Tracker>
[[nodiscard]] SourceBlock inspect_source_owner(const Base& base, const Commit& commit,
                                               Texture* texture, const Tracker& tracker) noexcept {
    const auto& id = base.rife;
    const auto& real = id.real;
    const auto current = [&] {
        const auto stamp = tracker.current();
        return stamp && stamp->generation == id.generation && stamp->revocation == id.revocation &&
            stamp->observed_serial == id.observed_serial && stamp->commit == real.commit_id &&
            stamp->ready_ns == real.ready_ns;
    };
    if (!id || !current() || !commit.done || commit.abandoned.load() ||
        !base.surface || base.surface != commit.surf || base.commit_id != commit.commitID ||
        base.commit_id != real.commit_id || commit.present_time != real.ready_ns ||
        base.app_id != commit.appID || base.window_seq != commit.win_seq ||
        base.app_id != real.domain.app_id || base.window_seq != real.domain.window_seq)
        return SourceBlock::Stale;
    if (!texture || base.texture != texture || commit.vulkanTex.get() != texture ||
        texture->allyFgSourceCommit != base.commit_id || !texture->vkImage() ||
        !texture->linearView() || !texture->externalImage() || texture->outputImage() ||
        texture->width() != real.domain.width || texture->height() != real.domain.height)
        return SourceBlock::Image;

    const auto& acquire = commit.pAcquirePoint;
    if (!acquire || base.acquire.owner_before(acquire) || acquire.owner_before(base.acquire) ||
        base.acquire.lock().get() != acquire.get() || !acquire->GetPoint() ||
        !acquire->GetTimeline() || !acquire->GetTimeline()->IsValid())
        return SourceBlock::Acquire;

    // Weak owner equivalence cannot prove pointer identity for aliasing refs,
    // much less authorize extending the lifetime of a signalling destructor.
    const auto& release = commit.allyFgReleasePoint;
    if (release.expired() || release.owner_before(base.release) || base.release.owner_before(release))
        return SourceBlock::Release;
    return current() ? SourceBlock::MissingBackendHandoff : SourceBlock::Stale;
}
}
