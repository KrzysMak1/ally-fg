#pragma once
#include <array>
#include <atomic>
#include <cstdint>
#include <cstdlib>
#include <limits>
#include <optional>
#include <unordered_set>

// Metadata only: no texture ownership, scheduling or feedback synthesis.
namespace allyfg::gamescope_integration {
struct PresentIdentity {
    uint32_t app=0;
    uint64_t window=0,commit=0;
    explicit operator bool() const noexcept {return app&&window&&commit;}
};
inline uint32_t presentation_target_app() noexcept {
    static const uint32_t target=[]() noexcept {
        const char* text=std::getenv("ALLYFG_PRESENT_APPID");
        if(!text||!*text)return uint32_t{0};
        uint32_t n=0;
        for(;*text;++text){
            if(*text<'0'||*text>'9')return uint32_t{0};
            const uint32_t digit=uint32_t(*text-'0');
            if(n>(std::numeric_limits<uint32_t>::max()-digit)/10)return uint32_t{0};
            n=n*10+digit;
        }
        return n;
    }();
    return target;
}
struct PresentToken {
    PresentIdentity identity;
    uint32_t clock_id;
    uint64_t serial;
};
// Process-wide monotonic identity; connector/plane recreation cannot reset it.
// Saturation disables new metadata instead of wrapping to an old token.
inline uint64_t allocate_present_serial() noexcept {
    static std::atomic<uint64_t> serial{0};
    auto old=serial.load(std::memory_order_relaxed);
    while(old!=std::numeric_limits<uint64_t>::max()){
        if(serial.compare_exchange_weak(old,old+1,std::memory_order_relaxed))return old+1;
    }
    return 0;
}
// Ownership mirrors the outstanding stock proxies, not the bounded diagnostic
// slots. No cap or eviction here: dropping a stock feedback changes timing.
// Only the proxy's dispatch/creation/destruction thread may touch this set.
template<class Proxy> class FeedbackOwners {
public:
    bool add(Proxy* proxy){return proxy&&proxies_.insert(proxy).second;}
    bool remove(Proxy* proxy){return proxies_.erase(proxy)!=0;}
    template<class Destroy> void destroy_all(Destroy destroy){
        while(!proxies_.empty()){
            auto it=proxies_.begin();auto proxy=*it;proxies_.erase(it);destroy(proxy);
        }
    }
private:
    std::unordered_set<Proxy*> proxies_;
};
class IdentitySlots {
public:
    bool add(const void* proxy,PresentIdentity identity,uint32_t clock_id) noexcept {
        if(!proxy||!identity)return false;
        Slot* free=nullptr;
        for(auto& slot:slots_){
            if(slot.proxy==proxy)return false;
            if(!slot.proxy&&!free)free=&slot;
        }
        if(!free)return false;
        const auto serial=allocate_present_serial();
        if(!serial)return false;
        *free={proxy,{identity,clock_id,serial}};
        return true;
    }
    std::optional<PresentToken> take(const void* proxy) noexcept {
        if(!proxy)return {};
        for(auto& slot:slots_)if(slot.proxy==proxy){
            auto token=slot.token;
            slot={};
            return token;
        }
        return {};
    }
    void clear() noexcept {slots_={};}
private:
    struct Slot {const void* proxy=nullptr;PresentToken token{};};
    std::array<Slot,16> slots_{};
};
}
