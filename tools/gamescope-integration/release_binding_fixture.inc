// Actual pinned source fragments inserted by verify_release_binding_observation.py.
#include "Timeline.h"
#include "rc.h"
#include "rife_reduced_pair.hpp"
#include "release_binding_observation.hpp"
// Match actual steamcompmgr.cpp: backend observer is included before Xlib,
// then exact_commit_origin.hpp sees Xlib's Status macro. Use the actual
// installed header when available. The fallback faithfully models the
// upstream libX11 include/X11/Xlib.h Status macro (blob
// 29ea571505963342c882dc428fd2b2ea1c29a737), without requiring local X11.
#if __has_include(<X11/Xlib.h>)
#include <X11/Xlib.h>
#else
#define Status int
#endif
#include <type_traits>
static_assert(std::is_same_v<Status,int>);
#include "exact_commit_origin.hpp"
#include <algorithm>
#include <cassert>
#include <barrier>
#include <functional>
#include <map>
#include <mutex>
#include <thread>
#include <vector>
using namespace allyfg::gamescope_integration;
using VkImage=int;
using VkImageView=int;
// Fake monotonic syncobj state, not a DRM device or syscall.
static std::map<uint32_t,uint64_t> signalled;
static std::vector<std::pair<uint32_t,uint64_t>> actual_signal_calls;
int drmSyncobjTimelineSignal(int fd,const uint32_t* handle,const uint64_t* point,unsigned count){
    assert(fd==29&&count==1);actual_signal_calls.emplace_back(*handle,*point);
    signalled[*handle]=std::max(signalled[*handle],*point);return 0;
}
namespace gamescope {
struct LogMock{void errorf_errno(const char*,int){assert(false);}}s_TimelineLog;
CTimeline::CTimeline(int32_t f,uint32_t h,std::shared_ptr<VulkanTimelineSemaphore_t> s):
    m_nSyncobjFd(f),m_uSyncobjHandle(h),m_pVkSemaphore(std::move(s)){}
CTimeline::~CTimeline()=default;
int32_t CTimeline::GetDrmRenderFD(){return 29;}
// TIMELINE_METHODS
}
struct wlr_surface {};
struct wlr_buffer {int locks=0;};
static std::vector<std::function<void()>> callbacks;
void wlr_buffer_lock(wlr_buffer* b){assert(b);++b->locks;}
void wlr_buffer_unlock(wlr_buffer* b){assert(b&&b->locks>0);--b->locks;}
template<class F> void wlserver_emit_and_wait(F&& f){f();}
template<class F> void wlserver_emit(F&& f){callbacks.emplace_back(std::forward<F>(f));}
void drain(){for(auto& f:callbacks)f();callbacks.clear();}
void wlserver_present_timing_discard(int&){}
void wlserver_presentation_feedback_discard(int&){}
namespace gamescope {
// BACKEND_DECL
// BACKEND_METHODS
}
class CVulkanTexture : public gamescope::RcObjectOverridable {
    gamescope::PrivateRc<gamescope::IBackendFb> m_pBackendFb;
public:
    explicit CVulkanTexture(gamescope::IBackendFb* fb):m_pBackendFb(fb){}
    uint32_t AddRef() override;uint32_t Release() override;
    gamescope::IBackendFb* GetBackendFb(){return m_pBackendFb.get();}
    uint64_t allyFgSourceCommit=7;
    bool externalImage()const noexcept{return true;}bool outputImage()const noexcept{return false;}
    uint32_t width()const noexcept{return 4;}uint32_t height()const noexcept{return 4;}
    int vkImage() const{return 1;}int linearView()const{return 2;}
};
// TEXTURE_METHODS
namespace allyfg::gamescope_integration {struct RawSdrEvidence{};inline uint32_t capture_target_app_id(){return 42;}}
struct commit_t : public gamescope::RcObject {
    ~commit_t();
    std::mutex m_WaitableCommitStateMutex;bool CloseFenceInternal(){return true;}
    int present_timing=0,presentation_feedbacks=0;
    uint32_t appID=42;uint64_t win_seq=11,commitID=7,present_time=900;
    bool done=true;std::atomic<bool> abandoned=false;
    wlr_surface* surf=nullptr;wlr_buffer* buf=nullptr;gamescope::Rc<CVulkanTexture> vulkanTex;
    std::shared_ptr<gamescope::CAcquireTimelinePoint> pAcquirePoint;
    std::weak_ptr<gamescope::CReleaseTimelinePoint> allyFgReleasePoint;
    // ORIGIN_MEMBER
};
// COMMIT_DTOR
struct Entry {wlr_surface* surf=nullptr;wlr_buffer* buf=nullptr;
    std::shared_ptr<gamescope::CAcquireTimelinePoint> pAcquirePoint;
    std::shared_ptr<gamescope::CReleaseTimelinePoint> pReleasePoint;};
void handoff(gamescope::Rc<commit_t>& newCommit,Entry& reslistentry,bool bMerged=false){auto* buf=reslistentry.buf;
// STOCK_HANDOFF
}
struct Frame {
// BASE_TAG
};
int main(){
    // Deterministic collision across two actual threads; no stock method is
    // blocked by this stamp. Even after both guards end, observation stays poisoned.
    ReleaseBindingEpoch epoch;
    {ReleaseBindingEpoch::Mutation m(epoch);assert(!epoch.stable()&&m.finish()==2&&epoch.stable()==2);}
    std::barrier sync(2);
    std::thread other([&]{ReleaseBindingEpoch::Mutation m(epoch);sync.arrive_and_wait();sync.arrive_and_wait();assert(!m.finish());});
    sync.arrive_and_wait();{ReleaseBindingEpoch::Mutation m(epoch);assert(!m.finish()&&!epoch.stable());}sync.arrive_and_wait();other.join();
    {ReleaseBindingEpoch::Mutation m(epoch);assert(!m.finish()&&!epoch.stable());}
    wlr_surface surface;wlr_buffer buf;int connector=0;
    gamescope::PrivateRc<gamescope::CBaseBackendFb> backend=new gamescope::CBaseBackendFb;
    gamescope::PrivateRc<CVulkanTexture> memo=new CVulkanTexture(backend.get());
    gamescope::Rc<commit_t> commit=new commit_t;
    commit->surf=&surface;commit->buf=&buf;wlr_buffer_lock(&buf); // original inbound commit lock
    commit->vulkanTex=memo;assert(backend->GetRefCount()==1&&buf.locks==1);
    backend->SetBuffer(&buf);assert(buf.locks==2); // backend's separate stock implicit lock
    auto release_timeline=std::make_shared<gamescope::CTimeline>(10,31,nullptr);
    auto acquire_timeline=std::make_shared<gamescope::CTimeline>(11,32,nullptr);
    auto acquire=std::make_shared<gamescope::CAcquireTimelinePoint>(acquire_timeline,20);
    auto lower=std::make_shared<gamescope::CReleaseTimelinePoint>(release_timeline,21);
    commit->pAcquirePoint=acquire;
    Entry entry{&surface,&buf,acquire,lower};
    const auto old_refs=lower.use_count();handoff(commit,entry); // actual stock call + exact origin bind
    assert(lower.use_count()==old_refs+1); // only stock backend strong ref; observer adds none
    drain();assert(buf.locks==1); // explicit sync handoff drops separate backend lock
    RifeCaptureEpochTracker tracker;RifeObservedKey source{42,11,1,&surface,&connector,1,4,4,4,4,60,0,1};
    auto id=tracker.observe(source,7,900,1000);assert(id);
    Frame frame{};frame.allyFgBase={42,11,7,&surface,commit->vulkanTex.get(),acquire,lower,{},id};
    auto inspect=[&]{return commit->allyOrigin.inspect(commit,frame.allyFgBase,commit->vulkanTex.get(),tracker);};
#ifdef ALLYFG_EXPERIMENTAL_BACKEND_RELEASE_OBSERVATION
    assert(inspect()==SourceBlock::ReleaseTimelineIsolationUnproven);
#else
    assert(inspect()==SourceBlock::MissingBackendHandoff);
#endif
    const auto after_refs=lower.use_count();assert(inspect()!=SourceBlock::Stale&&lower.use_count()==after_refs);
    // Independent backend/point on the SAME release timeline. The pinned real
    // release destructor signals higher point 22; the mock models kernel timeline
    // monotonic signaling. Earlier release 21 is now effective despite strong
    // earlier point, commit, texture, backend and raw buffer retention.
    gamescope::PrivateRc<gamescope::CBaseBackendFb> second=new gamescope::CBaseBackendFb;
    gamescope::Rc<gamescope::CBaseBackendFb> second_public=second;
    auto higher=std::make_shared<gamescope::CReleaseTimelinePoint>(release_timeline,22);
    second->SetReleasePoint(higher);higher.reset();assert(actual_signal_calls.empty());
    second_public=nullptr;assert((actual_signal_calls==std::vector<std::pair<uint32_t,uint64_t>>{{31,22}}));
    assert(signalled.at(31)>=21&&lower.use_count()==after_refs&&buf.locks==1&&backend->GetRefCount()==1);
    // Distinct wrapper/Fd for the same mocked underlying syncobj handle also
    // advances it: numeric identity and object ownership are not isolation.
    auto imported_alias=std::make_shared<gamescope::CTimeline>(12,31,nullptr);
    assert(imported_alias.get()!=release_timeline.get()&&imported_alias->GetSyncobjFd()!=release_timeline->GetSyncobjFd());
    {auto alias_point=std::make_shared<gamescope::CReleaseTimelinePoint>(imported_alias,23);}
    assert((actual_signal_calls.back()==std::pair<uint32_t,uint64_t>{31,23})&&signalled.at(31)>=21);
    assert(lower.use_count()==after_refs&&buf.locks==1);
#ifdef ALLYFG_EXPERIMENTAL_BACKEND_RELEASE_OBSERVATION
    // Even now the backend stamp is unchanged: no claim about timeline state.
    assert(inspect()==SourceBlock::ReleaseTimelineIsolationUnproven);
    commit->vulkanTex->allyFgSourceCommit=0;assert(inspect()==SourceBlock::Image); // stock duplicate invalidation
    commit->vulkanTex->allyFgSourceCommit=7;
    auto same=backend->AllySetReleasePointObserved(lower);
    assert(same.status()==ReleaseBindingObservation::BindingState::SamePointer&&lower.use_count()==after_refs);
    assert(inspect()==SourceBlock::ReleaseBindingChanged);
    auto newer=std::make_shared<gamescope::CReleaseTimelinePoint>(release_timeline,23);
    auto refs=newer.use_count();auto r=backend->AllySetReleasePointObserved(newer);
    assert(newer.use_count()==refs+1&&r.status()==ReleaseBindingObservation::BindingState::Installed);
    assert(r.matches_handoff(backend.get(),newer,backend->AllyObserveReleaseEpoch()));
    assert(!r.matches_handoff(second.get(),newer,backend->AllyObserveReleaseEpoch()));
    auto alias=std::shared_ptr<gamescope::CReleaseTimelinePoint>(newer,lower.get());
    assert(!r.matches_handoff(backend.get(),alias,backend->AllyObserveReleaseEpoch()));alias.reset();
    newer->SetPoint(24);assert(!r.matches_handoff(backend.get(),newer,backend->AllyObserveReleaseEpoch()));newer->SetPoint(23);
    auto different_wrapper=std::make_shared<gamescope::CTimeline>(12,31,nullptr);
    const auto& original_timeline=newer->GetTimeline();auto saved=original_timeline;
    newer->GetTimeline()=different_wrapper;assert(!r.matches_handoff(backend.get(),newer,backend->AllyObserveReleaseEpoch()));newer->GetTimeline()=saved;
    assert(inspect()==SourceBlock::ReleaseBindingChanged);
    gamescope::Rc<gamescope::CBaseBackendFb> another_public=backend;another_public=nullptr;
    assert(!r.matches_handoff(backend.get(),newer,backend->AllyObserveReleaseEpoch())); // even non-last Release invalidates
    auto final_point=std::make_shared<gamescope::CReleaseTimelinePoint>(release_timeline,24);
    auto final=backend->AllySetReleasePointObserved(final_point);assert(final.status()==ReleaseBindingObservation::BindingState::Installed);
    backend->SetBuffer(&buf);assert(!final.matches_handoff(backend.get(),final_point,backend->AllyObserveReleaseEpoch()));
    drain();assert(buf.locks==2); // stock SetBuffer retains extra implicit lock
    // A real last public FB release invalidates even if a private memo keeps object alive.
    tracker.cancel();assert(inspect()==SourceBlock::Stale);
    newer.reset();final_point.reset();
#else
    tracker.cancel();assert(inspect()==SourceBlock::Stale);
#endif
    entry.pReleasePoint.reset();lower.reset(); // still stock backend in OFF; observed receipt never owns it
    commit=nullptr;drain();assert(buf.locks==0&&backend->GetRefCount()==0&&memo->GetRefCount()==0);
    second=nullptr;memo=nullptr;backend=nullptr;assert(callbacks.empty());
    assert(std::find(actual_signal_calls.begin(),actual_signal_calls.end(),std::pair<uint32_t,uint64_t>{31,21})!=actual_signal_calls.end());
}
