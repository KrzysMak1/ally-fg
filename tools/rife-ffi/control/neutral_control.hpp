#pragma once
#ifndef ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST
#error "Neutral RIFE control is explicit diagnostic-test code only"
#endif
#include "../include/ally_rife_neutral.h"
#include <algorithm>
#include <array>
#include <atomic>
#include <bit>
#include <cstring>
#include <ctime>
#include <dlfcn.h>
#include <memory>
#include <span>
#include <sys/stat.h>
#include <thread>
#include <openssl/evp.h>

namespace allyfg::rife_neutral_control {
inline constexpr uint64_t max_ns=30'000'000'000ull;
inline constexpr size_t native_max=1920u*1080u*4u;
inline uint64_t monotonic_ns() noexcept {
    timespec t{};
    if(clock_gettime(CLOCK_MONOTONIC,&t)||t.tv_sec<0||t.tv_nsec<0||t.tv_nsec>=1'000'000'000||
       uint64_t(t.tv_sec)>(UINT64_MAX-uint64_t(t.tv_nsec))/1'000'000'000)return 0;
    return uint64_t(t.tv_sec)*1'000'000'000+uint64_t(t.tv_nsec);
}
inline bool same_key(const ally_rife_pair_v1& a,const ally_rife_pair_v1& b) noexcept {
    return a.generation==b.generation&&a.pair==b.pair&&a.first==b.first&&a.second==b.second&&
       a.width==b.width&&a.height==b.height&&a.a_pts==b.a_pts&&a.b_pts==b.b_pts&&a.deadline==b.deadline;
}
struct CaptureIdentity {
    size_t index=0;
    uint64_t serial=0,sequence=0,observed=0;
    friend bool operator==(const CaptureIdentity&,const CaptureIdentity&)=default;
};
struct ExactPair {
    ally_rife_pair_v1 key{};
    uint64_t revocation=0,diagnostic_serial=0;
    uint32_t app=0;
    uint64_t window=0,surface_epoch=0,geometry_epoch=0,display_epoch=0;
    CaptureIdentity a,b;
};
struct DiagnosticView {
    ExactPair pair;
    ally_rife_neutral_result evidence;
    std::span<const uint8_t> a_native,b_native,flow,mask;
};
enum class OfferStatus {Accepted,Busy,Invalid,Stale,Closed};
enum class ControlPhase {Fresh,Admitting,Idle,InFlight,ResultReady,Finishing,Canceling,CleanupPending,Retired,Quarantined,Dropped};

class NeutralApi {
public:
    NeutralApi()=default;
    NeutralApi(const NeutralApi&)=delete;
    NeutralApi& operator=(const NeutralApi&)=delete;
    ~NeutralApi(){close();}
    bool open(const char* path,bool drop_v2=false) noexcept {
        struct stat st{};
        // Explicit trusted local build path only. Symbols/version are not
        // authentication: never pass arbitrary or externally supplied paths.
        if(lib_||!path||path[0]!='/'||stat(path,&st)||!S_ISREG(st.st_mode))return false;
        lib_=dlopen(path,RTLD_NOW|RTLD_LOCAL);
        if(!lib_)return false;
        version=load<decltype(version)>("ally_rife_neutral_api_version");
        create=load<decltype(create)>("ally_rife_neutral_create");
        submit=load<decltype(submit)>("ally_rife_neutral_submit");
        poll=load<decltype(poll)>("ally_rife_neutral_poll");
        take=load<decltype(take)>("ally_rife_neutral_take");
        finish=load<decltype(finish)>("ally_rife_neutral_finish");
        cancel=load<decltype(cancel)>("ally_rife_neutral_cancel");
        destroy=load<decltype(destroy)>("ally_rife_neutral_destroy");
        if(!version||!create||!submit||!poll||!take||!finish||!cancel||!destroy||
           version()!=ALLY_RIFE_NEUTRAL_API_VERSION){close();return false;}
        if(drop_v2){
            drop_version=load<decltype(drop_version)>("ally_rife_neutral_drop_api_version");
            create_drop=load<decltype(create_drop)>("ally_rife_neutral_create_drop_v2");
            discard=load<decltype(discard)>("ally_rife_neutral_discard_ready_v2");
            confirm=load<decltype(confirm)>("ally_rife_neutral_confirm_drop_v2");
            if(!drop_version||!create_drop||!discard||!confirm||drop_version()!=ALLY_RIFE_NEUTRAL_DROP_API_VERSION){close();return false;}
        }
        return true;
    }
    void close() noexcept {if(lib_){dlclose(lib_);lib_=nullptr;}}
    void quarantine() noexcept {lib_=nullptr;} // retain loaded code with unresolved live handle
    decltype(&ally_rife_neutral_drop_api_version) drop_version=nullptr;
    decltype(&ally_rife_neutral_create_drop_v2) create_drop=nullptr;
    decltype(&ally_rife_neutral_discard_ready_v2) discard=nullptr;
    decltype(&ally_rife_neutral_confirm_drop_v2) confirm=nullptr;
    decltype(&ally_rife_neutral_api_version) version=nullptr;
    decltype(&ally_rife_neutral_create) create=nullptr;
    decltype(&ally_rife_neutral_submit) submit=nullptr;
    decltype(&ally_rife_neutral_poll) poll=nullptr;
    decltype(&ally_rife_neutral_take) take=nullptr;
    decltype(&ally_rife_neutral_finish) finish=nullptr;
    decltype(&ally_rife_neutral_cancel) cancel=nullptr;
    decltype(&ally_rife_neutral_destroy) destroy=nullptr;
private:
    template<class T> T load(const char* name) noexcept {return reinterpret_cast<T>(dlsym(lib_,name));}
    void* lib_=nullptr;
};

class NeutralControlBridge {
public:
    using Current=bool(*)(void*,const ExactPair&) noexcept;
    using Deliver=bool(*)(void*,const DiagnosticView&) noexcept;
    explicit NeutralControlBridge(Current current,void* context,Current drop_current=nullptr) noexcept:
        owner_(std::this_thread::get_id()),current_(current),drop_current_(drop_current),context_(context){}
    NeutralControlBridge(const NeutralControlBridge&)=delete;
    NeutralControlBridge& operator=(const NeutralControlBridge&)=delete;
    NeutralControlBridge(NeutralControlBridge&&)=delete;
    NeutralControlBridge& operator=(NeutralControlBridge&&)=delete;
    ~NeutralControlBridge(){
        // All producer and control calls must already be quiesced. Never
        // unload code below a live opaque worker. No new owner is permitted
        // after unknown cleanup; defensive process-lifetime quarantine.
        if(handle_){
            if(on_owner()&&api_.cancel&&!cancel_sent_&&phase_!=ControlPhase::CleanupPending&&
               phase_!=ControlPhase::Quarantined&&phase_!=ControlPhase::Retired)(void)api_.cancel(handle_);
            api_.quarantine();
        }
    }

    bool start(const char* trusted_absolute_library,uint64_t generation,uint64_t revocation,uint32_t fixture,uint64_t deadline) noexcept {
        if(!on_owner()||phase_!=ControlPhase::Fresh)return false;
        phase_=ControlPhase::Quarantined; // one-shot even on rejection
        if(!current_||!generation||!revocation||fixture>ALLY_RIFE_FIXTURE_BAD_EXIT||!live(deadline))return false;
        buffers_.reset(new(std::nothrow) Buffers());
        if(!buffers_||!api_.open(trusted_absolute_library,drop_current_!=nullptr))return false;
        const ally_rife_neutral_config config{generation,deadline,fixture,0};
        auto code=(drop_current_?api_.create_drop:api_.create)(&config,&handle_);
        if(code!=ALLY_RIFE_OK||!handle_)return false;
        generation_=generation;session_revocation_=revocation;accepted_key_.generation=generation;admission_deadline_=deadline;phase_=ControlPhase::Admitting;return true;
    }
    bool handle_live() const noexcept {return handle_!=nullptr;} // control-owner observation only
    ControlPhase phase() const noexcept {return phase_;}
    uint32_t terminal_phase() const noexcept {return terminal_phase_;}
    int32_t destroy_status() const noexcept {return destroy_status_;}

    // Producer-only, OFF render thread. Template structurally matches the
    // separate Stage9 RifeFullDiagnosticView (exact original/reduced stamps).
    // Only the trusted host may supply that view and independent PairV1.
    template<class FullView>
    OfferStatus offer(const FullView& view,const ally_rife_pair_v1& key) noexcept {
        if(on_owner())return OfferStatus::Invalid;
        if(canceled_.load())return OfferStatus::Closed;
        if(!accepting_.load())return OfferStatus::Busy;
        const auto& r=view.reduced;const auto& a=r.a;const auto& b=r.b;
        const auto& d=a.real.domain;
        if(!key.generation||key.generation!=generation_||!key.pair||key.pair<=last_consumed_.load()||
           !key.first||key.second<=key.first||!key.a_pts||key.b_pts<=key.a_pts||
           key.b_pts-key.a_pts<2||key.b_pts-key.a_pts>250'000'000ull||
           key.width<2||key.height<2||key.width>1920||key.height>1080||
           r.generation!=key.generation||!r.serial||a.generation!=key.generation||b.generation!=key.generation||
           !a.revocation||a.revocation!=session_revocation_||a.revocation!=b.revocation||a.real.domain!=b.real.domain||
           !d.app_id||!d.window_seq||!d.sdr_bgra8||d.width!=key.width||d.height!=key.height||
           d.surface_epoch!=key.generation||d.geometry_epoch!=key.generation||d.display_epoch!=key.generation||
           !real(a.real)||!real(b.real)||a.real.commit_id!=key.first||b.real.commit_id!=key.second||
           a.real.ready_ns!=key.a_pts||b.real.ready_ns!=key.b_pts||
           a.ticket.index>=2||b.ticket.index>=2||!a.ticket.serial||b.ticket.serial<=a.ticket.serial||
           !a.stock_sequence||b.stock_sequence<=a.stock_sequence||
           !a.observed_serial||a.observed_serial==UINT64_MAX||b.observed_serial!=a.observed_serial+1)
            return OfferStatus::Invalid;
        const size_t native=size_t(key.width)*key.height*4;
        const std::array<std::span<const uint8_t>,4> spans{view.a_native,view.b_native,r.a_fp32,r.b_fp32};
        if(spans[0].size()!=native||spans[1].size()!=native||
           spans[2].size()!=ALLY_RIFE_REDUCED_BYTES||spans[3].size()!=ALLY_RIFE_REDUCED_BYTES||
           !disjoint(spans))return OfferStatus::Invalid;
        const ExactPair id{key,a.revocation,r.serial,d.app_id,d.window_seq,
            d.surface_epoch,d.geometry_epoch,d.display_epoch,
            {a.ticket.index,a.ticket.serial,a.stock_sequence,a.observed_serial},
            {b.ticket.index,b.ticket.serial,b.stock_sequence,b.observed_serial}};
        Slot expected=Slot::Empty;
        if(!slot_.compare_exchange_strong(expected,Slot::Writing))return OfferStatus::Busy;
        auto drop=[&](OfferStatus status){slot_.store(Slot::Empty);return status;};
        if(!eligible(id)||!accepting_.load()||key.pair<=last_consumed_.load())return drop(OfferStatus::Stale);
        auto& x=*buffers_;
        x.pair=id;x.native_bytes=native;
        std::memcpy(x.a.data(),spans[0].data(),native);std::memcpy(x.b.data(),spans[1].data(),native);
        std::memcpy(x.ra.data(),spans[2].data(),spans[2].size());std::memcpy(x.rb.data(),spans[3].data(),spans[3].size());
        if(!normalized(x.ra)||!normalized(x.rb))return drop(OfferStatus::Invalid);
        if(!eligible(id)||!accepting_.load()||key.pair<=last_consumed_.load())return drop(OfferStatus::Stale);
        slot_.store(Slot::Offered);return OfferStatus::Accepted;
    }
    // Any thread may revoke. Only the control owner calls the actual FFI.
    void request_cancel() noexcept {canceled_.store(true);accepting_.store(false);}

    // Bounded control-owner step, no external callback under a lock and
    // never called on the render thread. FFI may allocate/copy internally.
    ControlPhase step() noexcept {
        if(!on_owner()||busy_||!handle_)return phase_;
        Busy guard(busy_);
        if(phase_==ControlPhase::Retired||phase_==ControlPhase::Quarantined)return phase_;
        if(phase_==ControlPhase::Admitting&&!live(admission_deadline_))request_cancel();
        const auto slot=slot_.load();
        if((slot==Slot::Offered||slot==Slot::ResultReady)&&!eligible(buffers_->pair))request_cancel();
        if(slot==Slot::InFlight&&!inflight_current(buffers_->pair))request_cancel();
        if((slot==Slot::DropPending||slot==Slot::DropConfirmed)&&!drop_eligible(buffers_->pair))request_cancel();
        if(canceled_.load()&&!cancel_sent_){
            auto code=api_.cancel(handle_);
            if(code==ALLY_RIFE_BUSY)return phase_;
            if(code!=ALLY_RIFE_OK){phase_=ControlPhase::Quarantined;return phase_;}
            cancel_sent_=true;phase_=ControlPhase::Canceling;
        }
        ally_rife_neutral_state s{};
        auto code=api_.poll(handle_,&s);
        if(code==ALLY_RIFE_BUSY)return phase_;
        if(code!=ALLY_RIFE_OK||s.hardware_verified||s.reserved||s.process_retired>1||
           (!same_key(s.key,accepted_key_)&&!(canceled_.load()&&possible_key_valid_&&same_key(s.key,possible_key_)))){
            request_cancel();
            // Cancel once before quarantining if the handle is still live.
            // A malformed status can never certify actual process retirement.
            phase_=cancel_sent_?ControlPhase::Quarantined:ControlPhase::Canceling;
            return phase_;
        }
        const bool terminal=s.phase==ALLY_RIFE_COMPLETE||s.phase==ALLY_RIFE_CANCELED||s.phase==ALLY_RIFE_FAILED_PHASE;
        if(terminal){
            accepting_.store(false);
            terminal_phase_=s.phase;phase_=s.process_retired?ControlPhase::Retired:ControlPhase::Quarantined;
            return phase_;
        }
        if(s.process_retired||s.phase==ALLY_RIFE_CLEANUP_UNKNOWN){
            request_cancel();phase_=ControlPhase::Quarantined;return phase_;
        }
        if(s.phase==ALLY_RIFE_CLEANUP_PENDING){
            request_cancel();cancel_sent_=true;phase_=ControlPhase::CleanupPending;return phase_;
        }
        if(canceled_.load())return phase_=ControlPhase::Canceling;
        if(s.phase==ALLY_RIFE_ADMITTING)return phase_=ControlPhase::Admitting;
        if(s.phase==ALLY_RIFE_FINISHING)return phase_=ControlPhase::Finishing;
        if(s.phase==ALLY_RIFE_IDLE){
            if(slot==Slot::DropConfirmed){
                auto& x=*buffers_;
                if(!drop_eligible(x.pair)){request_cancel();return phase_=ControlPhase::Canceling;}
                last_pair_=x.pair;last_dropped_=true;++consumed_count_;last_consumed_.store(x.pair.key.pair);
                dropping_=false;slot_.store(Slot::Empty);return phase_=ControlPhase::Dropped;
            }
            if(slot==Slot::InFlight||slot==Slot::DropPending){request_cancel();return phase_=ControlPhase::Canceling;}
            if(slot==Slot::ResultReady)return phase_=ControlPhase::ResultReady;
            if(slot==Slot::Offered){
                accepting_.store(false);
                auto& x=*buffers_;
                if(!eligible(x.pair)||!valid_next(x)||!eligible(x.pair)){request_cancel();return phase_=ControlPhase::Canceling;}
                code=api_.submit(handle_,&x.pair.key,x.a.data(),x.native_bytes,x.b.data(),x.native_bytes,
                    x.ra.data(),x.ra.size(),x.rb.data(),x.rb.size());
                if(code==ALLY_RIFE_BUSY)return phase_=ControlPhase::Idle;
                if(code!=ALLY_RIFE_OK){possible_key_=x.pair.key;possible_key_valid_=true;request_cancel();return phase_=ControlPhase::Canceling;}
                accepted_key_=x.pair.key;slot_.store(Slot::InFlight);
                if(!inflight_current(x.pair)){request_cancel();return phase_=ControlPhase::Canceling;}
                return phase_=ControlPhase::InFlight;
            }
            if(slot==Slot::Empty)accepting_.store(true);
            return phase_=ControlPhase::Idle;
        }
        if(s.phase==ALLY_RIFE_DROP_ACK_PENDING_V2){
            auto& x=*buffers_;
            if(slot!=Slot::DropPending||!dropping_||!drop_eligible(x.pair)||!validate_drop(x,x.ack)){
                request_cancel();return phase_=ControlPhase::Canceling;
            }
            code=api_.confirm(handle_,&x.ack);
            if(code==ALLY_RIFE_BUSY)return phase_=ControlPhase::InFlight;
            if(code!=ALLY_RIFE_OK||!drop_eligible(x.pair)){request_cancel();return phase_=ControlPhase::Canceling;}
            slot_.store(Slot::DropConfirmed);return phase_=ControlPhase::InFlight;
        }
        if(s.phase==ALLY_RIFE_COPYING||s.phase==ALLY_RIFE_PENDING||s.phase==ALLY_RIFE_READY){
            if(slot!=Slot::InFlight||!same_key(s.key,buffers_->pair.key)){
                request_cancel();return phase_=ControlPhase::Canceling;
            }
            if(s.phase!=ALLY_RIFE_READY)return phase_=ControlPhase::InFlight;
            auto& x=*buffers_;
            if(!inflight_current(x.pair)){request_cancel();return phase_=ControlPhase::Canceling;}
            if(dropping_){
                ally_rife_neutral_drop_ack_v2 ack{};
                code=api_.discard(handle_,&x.pair.key,&ack);
                if(code==ALLY_RIFE_BUSY)return phase_=ControlPhase::InFlight;
                if(code!=ALLY_RIFE_OK||!validate_drop(x,ack)||!drop_eligible(x.pair)){
                    request_cancel();return phase_=ControlPhase::Canceling;
                }
                x.ack=ack;slot_.store(Slot::DropPending);return phase_=ControlPhase::InFlight;
            }
            ally_rife_neutral_result result{};
            code=api_.take(handle_,&x.pair.key,&result,x.flow.data(),x.flow.size(),x.mask.data(),x.mask.size());
            if(code==ALLY_RIFE_BUSY)return phase_=ControlPhase::InFlight;
            if(code!=ALLY_RIFE_OK||!validate_result(x,result)||!eligible(x.pair)){
                request_cancel();return phase_=ControlPhase::Canceling;
            }
            x.result=result;slot_.store(Slot::ResultReady);return phase_=ControlPhase::ResultReady;
        }
        request_cancel();return phase_=ControlPhase::Canceling;
    }

    // One-shot diagnostic use of the exact owned native pair and validated
    // typed fields. Callback must be bounded and synchronous, never present.
    bool consume(Deliver deliver,void* context) noexcept {
        if(!on_owner()||busy_||!deliver||slot_.load()!=Slot::ResultReady||canceled_.load())return false;
        Busy guard(busy_);auto& x=*buffers_;
        slot_.store(Slot::Consuming);
        if(!eligible(x.pair)||!deliver(context,{x.pair,x.result,
            {x.a.data(),x.native_bytes},{x.b.data(),x.native_bytes},x.flow,x.mask})||!eligible(x.pair)){
            request_cancel();return false;
        }
        std::array<uint8_t,32> reduced_hash{};
        if(!digest(x.rb,{},reduced_hash)||!eligible(x.pair)){request_cancel();return false;}
        last_pair_=x.pair;last_dropped_=false;last_reduced_b_=reduced_hash;
        std::memcpy(last_native_b_.data(),x.result.source_b,last_native_b_.size());
        ++consumed_count_;last_consumed_.store(x.pair.key.pair);slot_.store(Slot::Empty);return true;
    }

    bool finish(uint64_t deadline) noexcept {
        if(!on_owner()||busy_||!handle_||phase_!=ControlPhase::Idle||!last_consumed_.load()||canceled_.load()||!live(deadline))return false;
        Slot expected=Slot::Empty;
        if(!slot_.compare_exchange_strong(expected,Slot::Closing))return false;
        accepting_.store(false);Busy guard(busy_);
        if(canceled_.load()||api_.finish(handle_,deadline)!=ALLY_RIFE_OK){request_cancel();return false;}
        phase_=ControlPhase::Finishing;return true;
    }
    bool retry_cleanup() noexcept {
        if(!on_owner()||busy_||!handle_||phase_!=ControlPhase::CleanupPending)return false;
        Busy guard(busy_);return api_.cancel(handle_)==ALLY_RIFE_OK;
    }
    bool destroy_retired() noexcept {
        if(!on_owner()||busy_||!handle_||phase_!=ControlPhase::Retired||slot_.load()==Slot::Writing)return false;
        Busy guard(busy_);auto code=api_.destroy(handle_);destroy_status_=code;
        if(code==ALLY_RIFE_BUSY)return false;
        if(code!=ALLY_RIFE_OK&&code!=ALLY_RIFE_PANIC_CONSUMED){phase_=ControlPhase::Quarantined;return false;}
        handle_=nullptr;api_.close();return true; // both statuses consume exactly once
    }
private:
    enum class Slot {Empty,Writing,Offered,InFlight,ResultReady,DropPending,DropConfirmed,Consuming,Closing};
    struct Busy {bool& flag;explicit Busy(bool& f):flag(f){flag=true;}~Busy(){flag=false;}};
    struct Buffers {
        ExactPair pair{};size_t native_bytes=0;
        std::array<uint8_t,native_max> a{},b{};
        std::array<uint8_t,ALLY_RIFE_REDUCED_BYTES> ra{},rb{};
        std::array<uint8_t,ALLY_RIFE_FLOW_BYTES> flow{};
        std::array<uint8_t,ALLY_RIFE_MASK_BYTES> mask{};
        ally_rife_neutral_result result{};
        ally_rife_neutral_drop_ack_v2 ack{};
    };
    bool on_owner() const noexcept {return std::this_thread::get_id()==owner_;}
    static bool live(uint64_t deadline) noexcept {
        auto n=monotonic_ns();return n&&deadline>n&&deadline-n<=max_ns;
    }
    bool eligible(const ExactPair& id) noexcept {
        auto n=monotonic_ns();
        return !canceled_.load()&&n&&id.key.b_pts<=n&&live(id.key.deadline)&&
               current_(context_,id)&&!canceled_.load()&&live(id.key.deadline);
    }
    bool drop_eligible(const ExactPair& id) noexcept {
        return drop_current_&&!canceled_.load()&&live(id.key.deadline)&&
            drop_current_(context_,id)&&!canceled_.load()&&live(id.key.deadline);
    }
    bool inflight_current(const ExactPair& id) noexcept {
        if(!dropping_&&eligible(id))return true;
        if(drop_eligible(id)){dropping_=true;return true;}
        return false;
    }
    template<class Real> static bool real(const Real& r) noexcept {
        return r.from_real_surface&&r.done&&!r.abandoned&&r.base_plane;
    }
    static bool disjoint(const std::array<std::span<const uint8_t>,4>& s) noexcept {
        for(size_t i=0;i<s.size();++i){
            auto a=reinterpret_cast<uintptr_t>(s[i].data());
            if(!a||s[i].size()>UINTPTR_MAX-a)return false;
            for(size_t j=0;j<i;++j){
                auto b=reinterpret_cast<uintptr_t>(s[j].data());
                if(a<b+s[j].size()&&b<a+s[i].size())return false;
            }
        }
        return true;
    }
    static uint32_t le(const uint8_t* p) noexcept {
        return uint32_t(p[0])|(uint32_t(p[1])<<8)|(uint32_t(p[2])<<16)|(uint32_t(p[3])<<24);
    }
    static bool normalized(std::span<const uint8_t> data) noexcept {
        for(size_t i=0;i<data.size();i+=4){
            uint32_t b=le(data.data()+i);
            if((b&0x80000000u)?b!=0x80000000u:b>0x3f800000u)return false;
        }return true;
    }
    static bool digest(std::span<const uint8_t> a,std::span<const uint8_t> b,std::array<uint8_t,32>& hash) noexcept {
        auto* ctx=EVP_MD_CTX_new();if(!ctx)return false;
        unsigned len=0;
        const bool ok=EVP_DigestInit_ex(ctx,EVP_sha256(),nullptr)==1&&
            EVP_DigestUpdate(ctx,a.data(),a.size())==1&&
            (b.empty()||EVP_DigestUpdate(ctx,b.data(),b.size())==1)&&
            EVP_DigestFinal_ex(ctx,hash.data(),&len)==1&&len==hash.size();
        EVP_MD_CTX_free(ctx);return ok;
    }
    static bool sha(std::span<const uint8_t> a,std::span<const uint8_t> b,const uint8_t* expected) noexcept {
        std::array<uint8_t,32> hash{};
        return digest(a,b,hash)&&std::memcmp(hash.data(),expected,hash.size())==0;
    }
    bool valid_next(const Buffers& x) const noexcept {
        const auto& id=x.pair;const auto& k=id.key;
        if(consumed_count_>=32||k.pair<=last_consumed_.load())return false;
        if(!consumed_count_)return true;
        const auto& p=last_pair_;const auto& last=p.key;
        if(id.diagnostic_serial<=p.diagnostic_serial||
           id.revocation!=p.revocation||id.app!=p.app||id.window!=p.window||
           id.surface_epoch!=p.surface_epoch||id.geometry_epoch!=p.geometry_epoch||
           id.display_epoch!=p.display_epoch||k.width!=last.width||k.height!=last.height||
           k.first<last.second)return false;
        if(k.first==last.second){
            if(last_dropped_)return false;
            // Shared anchor must be the same exact capture and owned bytes,
            // not merely the same frame ID. Hash both native and reduced.
            return k.a_pts==last.b_pts&&id.a==p.b&&
                sha({x.a.data(),x.native_bytes},{},last_native_b_.data())&&
                sha(x.ra,{},last_reduced_b_.data());
        }
        return k.a_pts>last.b_pts&&id.a.serial>p.b.serial&&id.a.sequence>p.b.sequence&&id.a.observed>p.b.observed;
    }
    static bool neutral_evidence(const ally_rife_neutral_result& r) noexcept {
        // Exact version-1 fixture evidence, NOT an AMD model digest or
        // physical report. Refuse a different neutral contract.
        constexpr char hex[]="dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24";
        auto digit=[](char c){return uint8_t(c>='a'?c-'a'+10:c-'0');};
        for(size_t i=0;i<32;++i)
            if(r.model[i]!=uint8_t((digit(hex[2*i])<<4)|digit(hex[2*i+1]))||
               r.report[i]!=0xaa||r.profile[i]!=0xbb)return false;
        return true;
    }
    static bool validate_drop(const Buffers& x,const ally_rife_neutral_drop_ack_v2& ack) noexcept {
        const auto& r=ack.evidence;
        // Neutral fixture has a fixed independently pinned flow+mask digest;
        // never read stale field bytes just to validate the discard receipt.
        constexpr char hex[]="0a1102557bb4e8249f76e6043a41aae20be6d69c7fab371a1f05d192ebb3a4bc";
        auto digit=[](char c){return uint8_t(c>='a'?c-'a'+10:c-'0');};
        for(size_t i=0;i<32;++i)if(r.fields[i]!=uint8_t((digit(hex[2*i])<<4)|digit(hex[2*i+1])))return false;
        return ack.version==ALLY_RIFE_NEUTRAL_DROP_API_VERSION&&ack.disposition==ALLY_RIFE_NEUTRAL_DROP_DISPOSITION&&
            !ack.reserved[0]&&!ack.reserved[1]&&same_key(x.pair.key,r.key)&&!r.hardware_verified&&!r.reserved&&
            r.flow_bytes==x.flow.size()&&r.mask_bytes==x.mask.size()&&neutral_evidence(r)&&
            sha({x.a.data(),x.native_bytes},{},r.source_a)&&sha({x.b.data(),x.native_bytes},{},r.source_b);
    }
    static bool validate_result(const Buffers& x,const ally_rife_neutral_result& r) noexcept {
        if(!same_key(x.pair.key,r.key)||r.hardware_verified||r.reserved||
           r.flow_bytes!=x.flow.size()||r.mask_bytes!=x.mask.size()||
           !neutral_evidence(r)||
           !sha({x.a.data(),x.native_bytes},{},r.source_a)||!sha({x.b.data(),x.native_bytes},{},r.source_b)||
           !sha(x.flow,x.mask,r.fields)||!normalized(x.mask))return false;
        constexpr uint32_t max_x=std::bit_cast<uint32_t>(383.0f),max_y=std::bit_cast<uint32_t>(255.0f);
        for(size_t i=0;i<x.flow.size();i+=4){
            const auto abs=le(x.flow.data()+i)&0x7fffffffu;
            if(abs>((i/4)%2?max_y:max_x))return false;
        }
        return true;
    }
    static_assert(std::atomic<Slot>::is_always_lock_free);
    static_assert(sizeof(ally_rife_pair_v1)==64&&sizeof(ally_rife_neutral_result)==272);
    const std::thread::id owner_;
    const Current current_,drop_current_;
    void* const context_;
    NeutralApi api_;
    ally_rife_neutral_handle* handle_=nullptr;
    std::unique_ptr<Buffers> buffers_;
    ally_rife_pair_v1 accepted_key_{},possible_key_{};
    bool possible_key_valid_=false;
    uint64_t generation_=0,session_revocation_=0,admission_deadline_=0;
    ExactPair last_pair_{};
    std::array<uint8_t,32> last_native_b_{},last_reduced_b_{};
    unsigned consumed_count_=0;
    std::atomic<Slot> slot_{Slot::Empty};
    std::atomic<bool> accepting_{false},canceled_{false};
    std::atomic<uint64_t> last_consumed_{0};
    ControlPhase phase_=ControlPhase::Fresh;
    uint32_t terminal_phase_=0;
    int32_t destroy_status_=ALLY_RIFE_BUSY;
    bool busy_=false,cancel_sent_=false,dropping_=false,last_dropped_=false;
};
}
