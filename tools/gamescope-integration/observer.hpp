#pragma once
#include "latest_worker.hpp"
#include <charconv>
#include <cstdint>
#include <cstdlib>
#include <cstdio>
#include <string_view>

// Stage-0 diagnostic only: bounded metadata observation of a real compositor
// base commit. No pixels, no NPU execution, no generated texture or frame
// replacement, no private protocol calls. Disabled unless the compositor owner
// explicitly supplies a nonzero AppID at launch.
namespace allyfg::gamescope_integration {

inline std::uint32_t parse_observe_app_id(const char* text) {
    if (!text) return 0;
    std::string_view input{text};
    std::uint32_t value=0;
    const auto parsed=std::from_chars(input.data(),input.data()+input.size(),value);
    if (parsed.ec!=std::errc{}||parsed.ptr!=input.data()+input.size()) return 0;
    return value;
}

struct Observation {
    std::uint32_t app_id=0,width=0,height=0;
    std::uint64_t window_seq=0,commit_id=0,ready_ns=0;
};

inline bool eligible_observation(std::uint32_t target,const Observation& o) {
    return target&&o.app_id==target&&o.window_seq&&o.commit_id&&o.ready_ns&&
        o.width>=2&&o.height>=2&&o.width<=1920&&o.height<=1080;
}

inline std::uint32_t observe_target_app_id() {
    static const std::uint32_t target=parse_observe_app_id(std::getenv("ALLYFG_OBSERVE_APPID"));
    return target;
}

inline void observe_base_metadata(const Observation& observation) {
    const std::uint32_t target=observe_target_app_id();
    if (!eligible_observation(target,observation)) return;
    // Construct the worker lazily only for an explicitly selected eligible app.
    // The test/observer handler emits metadata only, never model outputs.
    static LatestWorker<Observation,Observation> worker(
        [](Observation o,const std::atomic_bool&)->std::optional<Observation> {
            // At most occasional diagnostics; no compositor/render-thread I/O.
            static std::uint64_t observed=0;
            if (++observed==1||observed%120==0) {
                std::fprintf(stderr,
                    "AllyFG observer (metadata only): app=%u window=%llu commit=%llu size=%ux%u ready_ns=%llu\n",
                    o.app_id,static_cast<unsigned long long>(o.window_seq),
                    static_cast<unsigned long long>(o.commit_id),o.width,o.height,
                    static_cast<unsigned long long>(o.ready_ns));
            }
            return std::nullopt;
        });
    (void)worker.submit(observation); // Busy/newer data may drop this observation.
}

} // namespace allyfg::gamescope_integration
