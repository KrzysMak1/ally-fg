#pragma once
#include <cstdint>
namespace allyfg::gamescope_integration {
inline constexpr uint64_t composite_gpu_copy_allocation_cap=16ull*1024*1024;
// Value-only identity for an already ordinary, selected real-base composite.
// This is NOT a raw capture stamp, source lease, model input, present grant,
// or display PTS. ready_ns is the ordinary acquired-ready commit timestamp.
struct CompositeGpuCopyStamp {
    uint32_t app=0,width=0,height=0,refresh=0;
    uint64_t window=0,commit=0,ready_ns=0,focus=0,connector_id=0;
    bool valid()const noexcept{return app&&window&&commit&&ready_ns&&focus&&connector_id&&refresh&&width>=2&&height>=2&&width<=1920&&height<=1080;}
    friend bool operator==(const CompositeGpuCopyStamp&,const CompositeGpuCopyStamp&)=default;
};
}
