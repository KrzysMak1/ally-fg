#pragma once
#include "pair_gate.hpp"
#include <cstdint>
#include <limits>
#include <optional>

namespace allyfg::gamescope_integration {
// Inactive owner-thread policy. No Steam IPC, app discovery, launch,
// capture, queue, model or display operation. Inputs are trusted local
// controller observations, NOT client window properties or UI claims.
struct SteamLaunch {
    uint64_t steam_session=0,launch_epoch=0;
    uint32_t app_id=0;
    friend bool operator==(const SteamLaunch&,const SteamLaunch&)=default;
};
enum class SteamFgModel : uint8_t { Rife,DualPyr };
struct SteamGamePreference {
    uint32_t app_id=0;
    bool master_enabled=false,app_enabled=false;
    uint32_t multiplier=0;
    SteamFgModel model=SteamFgModel::Rife;
    friend bool operator==(const SteamGamePreference&,const SteamGamePreference&)=default;
};
// Actual stock window/commit identity observed on its sole owner thread.
// An independent trusted launch owner must establish the exact source
// lease; AppID/property/PID/cgroup/focus equality alone cannot mint it.
// Domain's window/surface/geometry/display tokens are owner-issued, never
// raw pointers used as cross-thread lifetime identities.
struct SteamSelectedWindow {
    SteamLaunch launch{};
    Domain domain{};
    uint32_t stock_app_id=0,commit_app_id=0;
    uint64_t source_lease=0;
    bool steam_mode=false,live_base=false,exact_current_focus=false,exact_main_surface=false,
         single_unambiguous_layer=false,has_explicit_acquire_release=false,launch_ownership_verified=false;
    bool is_steam=false,is_overlay=false,is_external_overlay=false,is_streaming_client=false,
         is_desktop=false,is_override=false,is_cached_or_repeat=false,is_screenshot_or_generated=false;
    friend bool operator==(const SteamSelectedWindow&,const SteamSelectedWindow&)=default;
};
struct SteamSelectionStamp {
    SteamLaunch launch{};
    Domain domain{};
    uint64_t source_lease=0,preference_revision=0,revocation=0;
    friend bool operator==(const SteamSelectionStamp&,const SteamSelectionStamp&)=default;
};
class SteamGameCapturePolicy {
public:
    SteamGameCapturePolicy()=default;
    SteamGameCapturePolicy(const SteamGameCapturePolicy&)=delete;
    SteamGameCapturePolicy& operator=(const SteamGameCapturePolicy&)=delete;
    // One monotonically sequenced controller event stream. A duplicate
    // launch notification must not reset selection; a genuinely new launch
    // (even same AppID) invalidates all prior work and preference snapshots.
    bool set_launch(uint64_t event,SteamLaunch launch) noexcept {
        if(!next_event(event))return false;
        if(launch_&&*launch_==launch)return true;
        launch_.reset();preference_.reset();window_.reset();
        if(!revoke())return false;
        if(!launch.launch_epoch||launch.launch_epoch<=launch_watermark_)return false;
        launch_watermark_=launch.launch_epoch;
        if(!valid_launch(launch))return false;
        launch_=launch;return true;
    }
    bool clear_launch(uint64_t event) noexcept {
        if(!next_event(event))return false;
        launch_.reset();preference_.reset();window_.reset();return revoke();
    }
    // Snapshot for the current trusted launched game only, not a generic
    // per-AppID settings store. Backend/UI preferences for other apps are
    // persisted by their separate controller; never select a game from UI.
    bool set_preference(uint64_t event,SteamLaunch launch,SteamGamePreference preference) noexcept {
        if(!next_event(event))return false;
        preference_.reset();preference_revision_=0;
        if(!revoke()||!launch_||*launch_!=launch||preference.app_id!=launch.app_id)return false;
        preference_=preference;preference_revision_=event;return true;
    }
    // Master kill is independent of UI app selection. Even a fresh focus
    // observation cannot re-arm until the trusted current preference owner
    // supplies a new enabled snapshot for the exact active launch.
    bool disable_master(uint64_t event) noexcept {
        if(!next_event(event))return false;
        preference_.reset();preference_revision_=0;return revoke();
    }
    // Loss/dirty focus, switch, source replacement, geometry/display/driver
    // invalidation must be observed BEFORE old work can cross any boundary.
    // Even restoration of the same domain after invalidation gets a fresh
    // stamp. Repeated identical observations do not churn a live selection.
    bool observe_window(uint64_t event,SteamSelectedWindow window) noexcept {
        if(!next_event(event))return false;
        if(!launch_||window.launch!=*launch_||!valid_window(window)){
            if(window_){window_.reset();(void)revoke();}return false;
        }
        if(window_&&*window_==window)return true;
        window_.reset();if(!revoke())return false;
        window_=window;return true;
    }
    // Explicit owner dirty/revoked event; retains preferences for the same
    // launch, but no capture until a fresh exact window observation.
    bool invalidate(uint64_t event) noexcept {
        if(!next_event(event))return false;
        window_.reset();return revoke();
    }
    // Selection stamp only, NOT physical NPU/driver/host/presentation
    // qualification. Only current midpoint RIFE 2x is supported by this
    // seam. Other choices remain HOLD without changing the existing modes.
    std::optional<SteamSelectionStamp> selection() const noexcept {
        if(exhausted_||!launch_||!preference_||!window_||!preference_revision_||!revocation_||
           preference_->app_id!=launch_->app_id||!preference_->master_enabled||!preference_->app_enabled||
           preference_->multiplier!=2||preference_->model!=SteamFgModel::Rife)return {};
        return SteamSelectionStamp{*launch_,window_->domain,window_->source_lease,preference_revision_,revocation_};
    }
    bool current(const SteamSelectionStamp& stamp) const noexcept {
        auto selected=selection();return selected&&*selected==stamp;
    }
    bool admit_real(const SteamSelectionStamp& stamp,const RealCommit& commit) const noexcept {
        return current(stamp)&&commit.domain==stamp.domain&&commit.commit_id&&commit.ready_ns&&
            commit.from_real_surface&&commit.done&&!commit.abandoned&&commit.base_plane;
    }
private:
    bool next_event(uint64_t e) noexcept {
        if(exhausted_||!e||e<=event_watermark_)return false;
        event_watermark_=e;
        if(e==std::numeric_limits<uint64_t>::max()){
            // No later ordered invalidation can be represented. Fail closed.
            exhausted_=true;launch_.reset();preference_.reset();window_.reset();return false;
        }
        return true;
    }
    bool revoke() noexcept {
        if(revocation_==std::numeric_limits<uint64_t>::max()){
            exhausted_=true;launch_.reset();preference_.reset();window_.reset();return false;
        }
        ++revocation_;return true;
    }
    static bool valid_launch(SteamLaunch l) noexcept {
        return l.steam_session&&l.launch_epoch&&l.app_id&&l.app_id!=769;
    }
    static bool valid_window(const SteamSelectedWindow& w) noexcept {
        const auto& d=w.domain;
        return valid_launch(w.launch)&&w.source_lease&&d.app_id==w.launch.app_id&&
            w.stock_app_id==d.app_id&&w.commit_app_id==d.app_id&&
            d.window_seq&&d.surface_epoch&&d.geometry_epoch&&d.display_epoch&&d.sdr_bgra8&&
            d.width>=2&&d.height>=2&&d.width<=1920&&d.height<=1080&&
            w.steam_mode&&w.live_base&&w.exact_current_focus&&w.exact_main_surface&&
            w.single_unambiguous_layer&&w.has_explicit_acquire_release&&w.launch_ownership_verified&&
            !w.is_steam&&!w.is_overlay&&!w.is_external_overlay&&!w.is_streaming_client&&!w.is_desktop&&
            !w.is_override&&!w.is_cached_or_repeat&&!w.is_screenshot_or_generated;
    }
    std::optional<SteamLaunch> launch_;
    std::optional<SteamGamePreference> preference_;
    std::optional<SteamSelectedWindow> window_;
    uint64_t event_watermark_=0,launch_watermark_=0,preference_revision_=0,revocation_=0;
    bool exhausted_=false;
};
}
