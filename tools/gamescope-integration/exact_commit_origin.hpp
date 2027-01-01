#pragma once
#include "early_source_owner.hpp"
#include <cstdint>
#include <memory>

namespace allyfg::gamescope_integration {
// Embedded in the optional commit_t overlay only. No owner of external
// storage, no strong reference cycle, no operation on a release point.
template<class Image, class View>
class ExactCommitOrigin final {
    const void *commit_=nullptr, *buffer_=nullptr, *texture_=nullptr, *fb_=nullptr;
    const void *surface_=nullptr, *point_=nullptr, *timeline_=nullptr;
    Image image_{};
    View view_{};
    std::weak_ptr<const void> acquire_, timeline_owner_, release_;
    uint64_t serial_=0, value_=0;
    bool attempted_=false;

    template<class Ref>
    static bool same(const std::weak_ptr<const void>& stored, const Ref& now) noexcept {
        return !stored.expired() && !stored.owner_before(now) && !now.owner_before(stored);
    }

public:
    ExactCommitOrigin()=default;
    ExactCommitOrigin(const ExactCommitOrigin&)=delete;
    ExactCommitOrigin& operator=(const ExactCommitOrigin&)=delete;

    // Only at stock SetReleasePoint with the original strong entry refs.
    template<class Commit, class Entry, class Fb>
    void bind(const Commit& c, const Entry& entry, Fb* fb) noexcept {
        if (attempted_) { commit_=nullptr; return; }
        attempted_=true;
        auto* t=c.vulkanTex.get();
        const auto& a=entry.pAcquirePoint;
        const auto& r=entry.pReleasePoint;
        if (!fb || !t || t->GetBackendFb()!=fb || !c.buf || entry.buf!=c.buf ||
            !c.surf || entry.surf!=c.surf || !c.commitID || c.commitID!=t->allyFgSourceCommit ||
            !a || !r || a.get()!=c.pAcquirePoint.get() || !same(a,c.pAcquirePoint) ||
            !same(r,c.allyFgReleasePoint) || !a->GetTimeline() ||
            !a->GetTimeline()->IsValid() || !a->GetPoint() ||
            !r->GetTimeline() || !r->GetTimeline()->IsValid() || !r->GetPoint()) return;
        commit_=&c;
        serial_=c.commitID;
        buffer_=c.buf;
        surface_=c.surf;
        texture_=t;
        fb_=fb;
        image_=t->vkImage();
        view_=t->linearView();
        acquire_=a;
        point_=a.get();
        timeline_=a->GetTimeline().get();
        timeline_owner_=a->GetTimeline();
        value_=a->GetPoint();
        release_=r;
    }

    // Copy the stock public Rc by value only across this synchronous call.
    // No retained frame, no escaping pointer and no asynchronous access.
    template<class Rc, class Base, class Texture, class Tracker>
    [[nodiscard]] SourceBlock inspect(Rc pin, const Base& base, Texture* t,
                                      const Tracker& tracker) const noexcept {
        if (!commit_ || pin.get()!=commit_) return SourceBlock::Stale;
        const auto& c=*pin.get();
        if (serial_!=c.commitID || buffer_!=c.buf || surface_!=c.surf)
            return SourceBlock::Stale;
        if (texture_!=t || c.vulkanTex.get()!=t || fb_!=t->GetBackendFb() ||
            image_!=t->vkImage() || view_!=t->linearView()) return SourceBlock::Image;
        const auto& a=c.pAcquirePoint;
        if (!same(acquire_,a) || point_!=a.get() || value_!=a->GetPoint() ||
            !same(timeline_owner_,a->GetTimeline()) || timeline_!=a->GetTimeline().get())
            return SourceBlock::Acquire;
        if (!same(release_,c.allyFgReleasePoint)) return SourceBlock::Release;
        return inspect_source_owner(base,c,t,tracker);
    }
};
}
