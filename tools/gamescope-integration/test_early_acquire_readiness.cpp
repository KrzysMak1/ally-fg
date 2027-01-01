#include "early_acquire_readiness.hpp"
#include <cassert>
#include <memory>
#include <unistd.h>
using namespace allyfg::gamescope_integration;
// Actual Timeline.h declarations supplied by the pinned-source fixture.
#include "Timeline.h"
namespace gamescope {
CTimeline::CTimeline(int32_t f,uint32_t h,std::shared_ptr<VulkanTimelineSemaphore_t> s):
    m_nSyncobjFd(f),m_uSyncobjHandle(h),m_pVkSemaphore(std::move(s)){}
CTimeline::~CTimeline()=default;
int32_t CTimeline::GetDrmRenderFD(){return 29;}
template<TimelinePointType T>CTimelinePoint<T>::CTimelinePoint(std::shared_ptr<CTimeline> t,uint64_t p):m_pTimeline(std::move(t)),m_ulPoint(p){}
template<TimelinePointType T>CTimelinePoint<T>::~CTimelinePoint()=default;
template class CTimelinePoint<TimelinePointType::Acquire>;
template class CTimelinePoint<TimelinePointType::Release>;
}
struct Texture {
    uint64_t allyFgSourceCommit=7;
    bool externalImage()const noexcept{return true;} bool outputImage()const noexcept{return false;}
    bool isYcbcr()const noexcept{return false;} uint32_t depth()const noexcept{return 1;}
    uint32_t width()const noexcept{return 4;} uint32_t height()const noexcept{return 4;}
    uint32_t contentWidth()const noexcept{return 4;} uint32_t contentHeight()const noexcept{return 4;}
};
struct Commit {
    uint32_t appID=42;uint64_t win_seq=11,commitID=7,present_time=900;
    bool done=true,is_steam=false,bOverrideContent=false;std::atomic<bool> abandoned{false};
    void* surf=nullptr;std::shared_ptr<Texture> vulkanTex=std::make_shared<Texture>();
    std::shared_ptr<gamescope::CAcquireTimelinePoint> pAcquirePoint;
    std::weak_ptr<gamescope::CReleaseTimelinePoint> allyFgReleasePoint;
};
int main(){
    // Instantiate the real-query wrapper but never invoke it on a device.
    [[maybe_unused]] auto actual_probe=&early_acquire_observe<Commit>;
    unsigned queries=0;
    auto io=[&](int fd,unsigned long op,void* arg)noexcept {
        ++queries;assert(fd==29&&op==DRM_IOCTL_SYNCOBJ_QUERY);
        auto& q=*static_cast<drm_syncobj_timeline_array*>(arg);
        assert(q.count_handles==1&&q.flags==0);
        assert(*reinterpret_cast<uint32_t*>(uintptr_t(q.handles))==31);
        *reinterpret_cast<uint64_t*>(uintptr_t(q.points))=19;return 0;
    };
    assert(!early_signalled_query_with(-1,31,io)&&!early_signalled_query_with(29,0,io)&&queries==0);
    assert(early_signalled_query_with(29,31,io)==19&&queries==1);
    int p[2];assert(pipe(p)==0);assert(!early_signalled_query(p[0],31));close(p[0]);close(p[1]);
    RifeCaptureEpochTracker tracker;int surface=0,connector=0;
    RifeObservedKey source{42,11,1,&surface,&connector,1,4,4,4,4,60,0,1};
    auto id=tracker.observe(source,7,900,1000);Commit c;c.surf=&surface;
    auto timeline=std::make_shared<gamescope::CTimeline>(-1,31,nullptr);
    c.pAcquirePoint=std::make_shared<gamescope::CAcquireTimelinePoint>(timeline,20);
    auto release=std::make_shared<gamescope::CReleaseTimelinePoint>(timeline,21);c.allyFgReleasePoint=release;
    const auto release_refs=release.use_count();
    uint64_t observed=19;unsigned calls=0;
    auto query=[&](int fd,uint32_t h)noexcept -> std::optional<uint64_t> {
        ++calls;assert(fd==29&&h==31&&release.use_count()==release_refs);return observed;
    };
    auto read=[&]{return early_acquire_observe_with(c,id,tracker,query);};
    auto r=read();assert(r.state==EarlyAcquireState::NotSignalled&&r.point==20&&r.signalled==19);
    observed=20;r=read();assert(r.state==EarlyAcquireState::SignalledNoReservation&&r.stamp.commit==7);
    static_assert(EarlyAcquireObservation::stock_action==EarlyCaptureStockAction::PassReal);
    observed=UINT64_MAX;assert(read().state==EarlyAcquireState::SignalledNoReservation);
    assert(release.use_count()==release_refs&&calls==3);
    auto no_query=[&](int,uint32_t)noexcept->std::optional<uint64_t>{assert(false);return {};};
    c.done=false;assert(early_acquire_observe_with(c,id,tracker,no_query).state==EarlyAcquireState::Stale);c.done=true;
    c.vulkanTex->allyFgSourceCommit=8;assert(early_acquire_observe_with(c,id,tracker,no_query).state==EarlyAcquireState::Stale);c.vulkanTex->allyFgSourceCommit=7;
    c.allyFgReleasePoint.reset();assert(early_acquire_observe_with(c,id,tracker,no_query).state==EarlyAcquireState::Stale);c.allyFgReleasePoint=release;
    auto failed=[](int,uint32_t)noexcept->std::optional<uint64_t>{return {};};
    assert(early_acquire_observe_with(c,id,tracker,failed).state==EarlyAcquireState::QueryFailed);
    auto changed=[&](int,uint32_t)noexcept->std::optional<uint64_t>{c.pAcquirePoint->SetPoint(21);return 21;};
    assert(early_acquire_observe_with(c,id,tracker,changed).state==EarlyAcquireState::Stale);c.pAcquirePoint->SetPoint(20);
    auto replaced=[&](int,uint32_t)noexcept->std::optional<uint64_t>{c.pAcquirePoint=std::make_shared<gamescope::CAcquireTimelinePoint>(timeline,20);return 20;};
    assert(early_acquire_observe_with(c,id,tracker,replaced).state==EarlyAcquireState::Stale);
    auto revoked=[&](int,uint32_t)noexcept->std::optional<uint64_t>{tracker.cancel();return 20;};
    assert(early_acquire_observe_with(c,id,tracker,revoked).state==EarlyAcquireState::Stale);
    assert(early_acquire_observe_with(c,id,tracker,no_query).state==EarlyAcquireState::Stale);
    assert(release.use_count()==release_refs);
}
