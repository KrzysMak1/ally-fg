#pragma once
#include "rife_reduced_pair.hpp"
#if __has_include(<drm/drm.h>)
#include <drm/drm.h>
#elif __has_include(<libdrm/drm.h>)
#include <libdrm/drm.h>
#else
#include <drm.h>
#endif
#include <sys/ioctl.h>
#include <cstdint>
#include <optional>
#include <type_traits>

namespace allyfg::gamescope_integration {
// This diagnostic has no valid capture/presentation permit. Even a
// successful signalled-point query cannot mint a backend reservation.
enum class EarlyAcquireState {Stale, QueryFailed, NotSignalled, SignalledNoReservation};
enum class EarlyCaptureStockAction {PassReal};
struct EarlyAcquireObservation {
    EarlyAcquireState state=EarlyAcquireState::Stale;
    RifeCurrentStamp stamp{};
    uint64_t point=0,signalled=0;
    static constexpr EarlyCaptureStockAction stock_action=EarlyCaptureStockAction::PassReal;
};

// One read-only UAPI query of the signalled timeline (flags=0, NOT
// LAST_SUBMITTED). No wait, retry, eventfd, import, signal or ownership
// transfer. This is not a guarantee of driver/CPU scheduling latency.
template<class Ioctl>
std::optional<uint64_t> early_signalled_query_with(int fd,uint32_t handle,Ioctl&& query) noexcept {
    static_assert(std::is_nothrow_invocable_r_v<int,Ioctl&,int,unsigned long,void*>);
    if(fd<0||!handle)return {};
    uint32_t local_handle=handle;
    uint64_t point=0;
    drm_syncobj_timeline_array request{};
    request.handles=static_cast<uint64_t>(reinterpret_cast<uintptr_t>(&local_handle));
    request.points=static_cast<uint64_t>(reinterpret_cast<uintptr_t>(&point));
    request.count_handles=1;request.flags=0;
    if(query(fd,DRM_IOCTL_SYNCOBJ_QUERY,&request)!=0)return {};
    return point;
}
inline std::optional<uint64_t> early_signalled_query(int fd,uint32_t handle) noexcept {
    return early_signalled_query_with(fd,handle,[](int f,unsigned long op,void* arg) noexcept {return ::ioctl(f,op,arg);});
}

// Sole compositor owner, synchronously while the ordinary real commit is
// retained (after selection, before feedback/paint). The numeric current
// stamp comes from exact selected-source observation, not UI context or
// a caller's fabricated generation. Commit is the stock commit_t shape;
// template permits a neutral API fixture without a complete compositor.
// This does not produce a FrameInfo, acquire image queue/layout ownership,
// retain a release ref, record, submit, wait or reserve a real B. No pointer
// or external object escapes. Future actual backend reservation and source
// lease are necessarily a separate owner contract, absent in this tree.
template<class Commit,class Query>
EarlyAcquireObservation early_acquire_observe_with(const Commit& commit,const RifeFrameIdentity& id,
    const RifeCaptureEpochTracker& tracker,Query&& query) noexcept {
    static_assert(std::is_nothrow_invocable_r_v<std::optional<uint64_t>,Query&,int,uint32_t>);
    const auto& real=id.real;const auto& domain=real.domain;
    const RifeCurrentStamp stamp{id.generation,id.revocation,real.commit_id,real.ready_ns,id.observed_serial};
    auto source_matches=[&]() noexcept {
        const auto* texture=commit.vulkanTex.get();
        return id&&tracker.current()==std::optional<RifeCurrentStamp>{stamp}&&domain.app_id&&domain.window_seq&&domain.sdr_bgra8&&
            domain.surface_epoch==id.generation&&domain.geometry_epoch==id.generation&&domain.display_epoch==id.generation&&
            domain.width>=2&&domain.height>=2&&domain.width<=1920&&domain.height<=1080&&
            real.from_real_surface&&real.done&&!real.abandoned&&real.base_plane&&
            commit.done&&!commit.abandoned.load()&&!commit.is_steam&&!commit.bOverrideContent&&commit.surf&&
            commit.appID==domain.app_id&&commit.win_seq==domain.window_seq&&commit.commitID==real.commit_id&&commit.present_time==real.ready_ns&&
            texture&&texture->allyFgSourceCommit==real.commit_id&&texture->externalImage()&&!texture->outputImage()&&
            !texture->isYcbcr()&&texture->depth()==1&&texture->width()==domain.width&&texture->height()==domain.height&&
            texture->contentWidth()==domain.width&&texture->contentHeight()==domain.height&&
            !commit.allyFgReleasePoint.expired(); // inspect only; NEVER lock()
    };
    if(!source_matches()||!commit.pAcquirePoint)return {};
    const auto* texture=commit.vulkanTex.get();const auto* surface=commit.surf;
    // Hold only acquire timeline identity during the single query, never
    // the release point (its destructor can signal the client timeline).
    const auto acquire=commit.pAcquirePoint;
    const auto timeline=acquire->GetTimeline();
    const uint64_t point=acquire->GetPoint();
    if(!timeline||!timeline->IsValid()||!point)return {};
    const int fd=timeline->GetDrmRenderFD();const uint32_t handle=timeline->GetSyncobjHandle();
    if(fd<0||!handle)return {};
    const auto signalled=query(fd,handle);
    if(!source_matches()||commit.vulkanTex.get()!=texture||commit.surf!=surface||commit.pAcquirePoint!=acquire||
       acquire->GetTimeline()!=timeline||acquire->GetPoint()!=point||!timeline->IsValid()||
       timeline->GetDrmRenderFD()!=fd||timeline->GetSyncobjHandle()!=handle||
       tracker.current()!=std::optional<RifeCurrentStamp>{stamp})return {};
    if(!signalled)return {EarlyAcquireState::QueryFailed,stamp,point,0};
    return {*signalled>=point?EarlyAcquireState::SignalledNoReservation:EarlyAcquireState::NotSignalled,stamp,point,*signalled};
}
template<class Commit>
EarlyAcquireObservation early_acquire_observe(const Commit& commit,const RifeFrameIdentity& id,
    const RifeCaptureEpochTracker& tracker) noexcept {
    return early_acquire_observe_with(commit,id,tracker,early_signalled_query);
}
}
