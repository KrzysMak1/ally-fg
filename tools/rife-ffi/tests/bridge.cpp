#include "ally_rife_neutral.h"
#include <algorithm>
#include <array>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <thread>
#include <vector>
#include <time.h>

static_assert(sizeof(ally_rife_pair_v1)==64);
static_assert(offsetof(ally_rife_pair_v1,width)==32);
static_assert(offsetof(ally_rife_pair_v1,deadline)==56);
static_assert(sizeof(ally_rife_neutral_state)==80);
static_assert(sizeof(ally_rife_neutral_result)==272);
static_assert(offsetof(ally_rife_neutral_result,fields)==160);
static_assert(offsetof(ally_rife_neutral_result,source_a)==192);
static_assert(offsetof(ally_rife_neutral_result,flow_bytes)==256);

struct Api {
    decltype(&ally_rife_neutral_submit) submit;
    decltype(&ally_rife_neutral_poll) poll;
    decltype(&ally_rife_neutral_take) take;
    decltype(&ally_rife_neutral_finish) finish;
    decltype(&ally_rife_neutral_cancel) cancel;
};
#define CHECK(x) do { if(!(x)) return __LINE__; } while(false)

static uint64_t now_ns() {
    timespec t{};
    if(clock_gettime(CLOCK_MONOTONIC,&t)!=0) return 0;
    return uint64_t(t.tv_sec)*1000000000ull+uint64_t(t.tv_nsec);
}
static bool wait_phase(const Api& api,ally_rife_neutral_handle* h,uint32_t phase,uint64_t limit,
                       bool retired=false) {
    while(now_ns()<limit) {
        ally_rife_neutral_state s{};
        auto code=api.poll(h,&s);
        if(code==ALLY_RIFE_OK) {
            if(s.hardware_verified!=0||s.reserved!=0) return false;
            if(s.phase==phase) return !retired||s.process_retired==1;
            if(s.phase==ALLY_RIFE_FAILED_PHASE||s.phase==ALLY_RIFE_CANCELED||s.phase==ALLY_RIFE_COMPLETE) return false;
        } else if(code!=ALLY_RIFE_BUSY) return false;
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    return false;
}
static bool hash_eq(const uint8_t* src,const char* hex) {
    auto hexval=[](char c)->uint8_t {return c>='a'?uint8_t(c-'a'+10):uint8_t(c-'0');};
    for(size_t i=0;i<32;i++) if(src[i]!=(hexval(hex[2*i])<<4|hexval(hex[2*i+1]))) return false;
    return true;
}
static uint32_t le(const uint8_t* p) {
    return uint32_t(p[0])|uint32_t(p[1])<<8|uint32_t(p[2])<<16|uint32_t(p[3])<<24;
}
extern "C" int run_rife_bridge(const Api* ap,ally_rife_neutral_handle* normal,
                              ally_rife_neutral_handle* slow,ally_rife_neutral_handle* bad) {
    const Api& api=*ap;
    CHECK(wait_phase(api,normal,ALLY_RIFE_IDLE,now_ns()+5000000000ull));
    constexpr uint32_t w=641,h=361;
    std::vector<uint8_t> a(size_t(w)*h*4,0x31),b(size_t(w)*h*4,0x72);
    std::vector<uint8_t> ra(ALLY_RIFE_REDUCED_BYTES,0),rb(ALLY_RIFE_REDUCED_BYTES,0);
    ally_rife_pair_v1 key{1,1,7,8,w,h,100,105,now_ns()+5000000000ull};
    CHECK(api.submit(normal,&key,a.data(),a.size(),b.data(),b.size(),ra.data(),ra.size(),rb.data(),rb.size())==ALLY_RIFE_OK);
    // Mutate all caller storage immediately. Neutral native peer requires
    // reduced zeros, and returned source digests must match original BGRA.
    std::fill(a.begin(),a.end(),0x11);std::fill(b.begin(),b.end(),0x22);
    std::fill(ra.begin(),ra.end(),0xff);std::fill(rb.begin(),rb.end(),0xff);
    CHECK(api.submit(normal,&key,a.data(),a.size(),b.data(),b.size(),ra.data(),ra.size(),rb.data(),rb.size())==ALLY_RIFE_BUSY);
    CHECK(wait_phase(api,normal,ALLY_RIFE_READY,key.deadline));
    std::vector<uint8_t> flow(ALLY_RIFE_FLOW_BYTES,0xcc),mask(ALLY_RIFE_MASK_BYTES,0xcc);
    ally_rife_neutral_result result{};
    CHECK(api.take(normal,&key,&result,flow.data(),flow.size()-1,mask.data(),mask.size())==ALLY_RIFE_INVALID);
    CHECK(flow.front()==0xcc&&mask.front()==0xcc);
    int take_code;
    do{
        take_code=api.take(normal,&key,&result,flow.data(),flow.size(),mask.data(),mask.size());
        if(take_code==ALLY_RIFE_BUSY) std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }while(take_code==ALLY_RIFE_BUSY&&now_ns()<key.deadline);
    CHECK(take_code==ALLY_RIFE_OK);
    CHECK(std::memcmp(&key,&result.key,sizeof(key))==0);
    CHECK(result.hardware_verified==0&&result.reserved==0);
    CHECK(result.flow_bytes==flow.size()&&result.mask_bytes==mask.size());
    CHECK(hash_eq(result.model,"dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24"));
    CHECK(hash_eq(result.fields,"0a1102557bb4e8249f76e6043a41aae20be6d69c7fab371a1f05d192ebb3a4bc"));
    CHECK(hash_eq(result.source_a,"dee2dc9dd8ca276154f03740a28c6d35d6eefbdb786805e1df5e7646262738f2"));
    CHECK(hash_eq(result.source_b,"bfb1138b1c0ee7b474c060acf5fa72a6636520e015e1465c8843c6e8d3599671"));
    CHECK(std::all_of(std::begin(result.report),std::end(result.report),[](uint8_t x){return x==0xaa;}));
    CHECK(std::all_of(std::begin(result.profile),std::end(result.profile),[](uint8_t x){return x==0xbb;}));
    constexpr std::array<uint32_t,4> expected{0x3f800000u,0xc0000000u,0x40400000u,0xc0800000u};
    for(size_t i=0;i<flow.size();i+=16) for(size_t j=0;j<4;j++) CHECK(le(flow.data()+i+4*j)==expected[j]);
    for(size_t i=0;i<mask.size();i+=4) CHECK(le(mask.data()+i)==0x3e800000u);
    std::fill(flow.begin(),flow.end(),0xcc);
    CHECK(api.take(normal,&key,&result,flow.data(),flow.size(),mask.data(),mask.size())==ALLY_RIFE_EMPTY);
    CHECK(flow.front()==0xcc);
    CHECK(api.finish(normal,now_ns()+5000000000ull)==ALLY_RIFE_OK);
    CHECK(wait_phase(api,normal,ALLY_RIFE_COMPLETE,now_ns()+5000000000ull,true));

    CHECK(wait_phase(api,slow,ALLY_RIFE_IDLE,now_ns()+5000000000ull));
    std::fill(ra.begin(),ra.end(),0);std::fill(rb.begin(),rb.end(),0);
    key.deadline=now_ns()+5000000000ull;
    CHECK(api.submit(slow,&key,a.data(),a.size(),b.data(),b.size(),ra.data(),ra.size(),rb.data(),rb.size())==ALLY_RIFE_OK);
    std::this_thread::sleep_for(std::chrono::milliseconds(100));
    CHECK(api.cancel(slow)==ALLY_RIFE_OK);
    CHECK(wait_phase(api,slow,ALLY_RIFE_CANCELED,now_ns()+5000000000ull,true));
    ally_rife_neutral_state canceled_state{};
    CHECK(api.poll(slow,&canceled_state)==ALLY_RIFE_OK);
    CHECK(std::memcmp(&key,&canceled_state.key,sizeof(key))==0);
    CHECK(api.take(slow,&key,&result,flow.data(),flow.size(),mask.data(),mask.size())==ALLY_RIFE_CLOSED);
    CHECK(flow.front()==0xcc);

    CHECK(wait_phase(api,bad,ALLY_RIFE_IDLE,now_ns()+5000000000ull));
    key.deadline=now_ns()+5000000000ull;
    CHECK(api.submit(bad,&key,a.data(),a.size(),b.data(),b.size(),ra.data(),ra.size(),rb.data(),rb.size())==ALLY_RIFE_OK);
    CHECK(wait_phase(api,bad,ALLY_RIFE_FAILED_PHASE,now_ns()+5000000000ull,true));
    CHECK(api.take(bad,&key,&result,flow.data(),flow.size(),mask.data(),mask.size())==ALLY_RIFE_CLOSED);
    CHECK(flow.front()==0xcc);
    return 0;
}
