#pragma once
#include "diagnostic_authority.hpp"
#include "../../gamescope-integration/latest_worker.hpp"
#include <chrono>

namespace allyfg::rife_neutral_control {
enum class LifecyclePhase {Fresh,Starting,Running,Stopping,Rejected,Retired,Quarantined};
// Explicit neutral-test only. The real selection owner supplies and keeps
// alive the tracker, immutable session and independent authority callback.
// This object never discovers a window, mints authority, or presents output.
class DiagnosticLifecycle {
public:
    DiagnosticLifecycle(const gs::RifeCaptureEpochTracker& tracker,DiagnosticSession session,
                        DiagnosticAuthority::Current current,void* context,unsigned max_pairs=1,bool drop_v2=false) noexcept:
        owner_(std::this_thread::get_id()),session_(session),context_(context),current_(current),max_pairs_(max_pairs),drop_v2_(drop_v2),
        authority_(tracker,session,&check_authority,&clock,this){}
    DiagnosticLifecycle(const DiagnosticLifecycle&)=delete;
    DiagnosticLifecycle& operator=(const DiagnosticLifecycle&)=delete;
    // Host contract: stop/join the sole capture producer before destruction.
    ~DiagnosticLifecycle(){request_cancel();worker_.join();}
    // Explicit owner only, OFF render thread. Library is trusted local test
    // build, never client/env-selected. One start, no fallback or restart.
    bool start(const char* trusted_absolute_library,gs::CheckedWorker::Create create=&pthread_create) noexcept {
        if(std::this_thread::get_id()!=owner_||phase_.load()!=LifecyclePhase::Fresh)return false;
        phase_.store(LifecyclePhase::Rejected);
        if(!trusted_absolute_library||trusted_absolute_library[0]!='/'||!create||
           !current_||!max_pairs_||max_pairs_>32||!authority_.session_current()){request_cancel();return false;}
        const auto n=strnlen(trusted_absolute_library,path_.size());
        if(!n||n==path_.size()){request_cancel();return false;}
        std::memcpy(path_.data(),trusted_absolute_library,n+1);
        phase_.store(LifecyclePhase::Starting);
        if(!worker_.start([](void* p){static_cast<DiagnosticLifecycle*>(p)->run();},this,create)){
            request_cancel();phase_.store(LifecyclePhase::Rejected);return false;
        }
        return true;
    }
    LifecyclePhase phase() const noexcept {return phase_.load();}
    bool ready_for_pair() const noexcept {return !stopping_.load()&&gate_.load()==open;}
    uint64_t completed() const noexcept {return completed_.load();} // neutral metadata count, no fields
    bool native_work_pending() const noexcept {return native_work_pending_.load();} // observation only, no authority
    uint64_t dropped() const noexcept {return dropped_.load();}
    uint32_t terminal_phase() const noexcept {return terminal_.load();}
    int32_t destroy_status() const noexcept {return destroy_status_.load();}
    // Existing Stage9 capture worker only. Borrowed spans remain valid until
    // offer returns, which synchronously copies them using Stage10. No FFI,
    // mutex, waiting, allocation or foreign callback on the render thread.
    template<class FullView>
    OfferStatus offer(const FullView& view,uint64_t diagnostic_expiry) noexcept {
        unsigned expected=open;
        if(!gate_.compare_exchange_strong(expected,active))return expected&closed?OfferStatus::Closed:OfferStatus::Busy;
        struct Guard {std::atomic<unsigned>& gate;~Guard(){gate.fetch_and(~active);}} guard{gate_};
        if(stopping_.load()||!bridge_)return OfferStatus::Closed;
        const auto prior=completed_.load()+dropped_.load();
        if(prior>=max_pairs_){close();return OfferStatus::Closed;}
        auto key=authority_.map(view.reduced,diagnostic_expiry);
        if(!key)return OfferStatus::Stale;
        const auto status=bridge_->offer(view,*key);
        // Pause after each accepted offer; final pair permanently closes.
        // The control owner can reopen only after exact consume and Idle.
        if(status==OfferStatus::Accepted){
            if(prior+1>=max_pairs_)close();
            else gate_.fetch_or(paused);
        }
        return status;
    }
    // Any thread. Closing and publication share the same atomic gate; a
    // stop racing startup cannot reopen admission. No pointer dereference.
    void request_cancel() noexcept {
        stopping_.store(true);authority_.revoke();close();
    }
    // Explicit owner, OFF render thread, after capture worker join. A
    // trusted callback/library may still delay pthread join; never detach
    // or claim a hard wall-clock timeout for in-process code.
    bool shutdown_after_producer_join() noexcept {
        if(std::this_thread::get_id()!=owner_)return false;
        request_cancel();worker_.join();
        return phase()==LifecyclePhase::Rejected||phase()==LifecyclePhase::Retired||phase()==LifecyclePhase::Fresh;
    }
private:
    static constexpr unsigned open=0,active=1,closed=2,starting=4,paused=8;
    static constexpr uint64_t cleanup_ns=5'000'000'000ull;
    static_assert(std::atomic<unsigned>::is_always_lock_free);
    static bool check_authority(void* p,const DiagnosticSession& s) noexcept {
        auto& self=*static_cast<DiagnosticLifecycle*>(p);
        return !self.stopping_.load()&&self.current_&&self.current_(self.context_,s)&&!self.stopping_.load();
    }
    static uint64_t clock(void*) noexcept {return monotonic_ns();}
    void close() noexcept {gate_.fetch_or(closed);}
    // Closed is permanent, and an in-progress producer is guaranteed to
    // leave before its borrowed pointer can become invalid. No detach.
    void drain_producer() noexcept {
        close();while(gate_.load()&active)std::this_thread::sleep_for(std::chrono::milliseconds(1));
        bridge_=nullptr;native_work_pending_.store(false);
    }
    static bool discard_result(void*,const DiagnosticView& result) noexcept {
        return result.evidence.hardware_verified==0; // no caller output or field export
    }
    void run() noexcept {
        NeutralControlBridge bridge(&DiagnosticAuthority::callback,&authority_,drop_v2_?&DiagnosticAuthority::drop_callback:nullptr);
        if(!authority_.session_current()||!bridge.start(path_.data(),session_.generation,session_.revocation,
           ALLY_RIFE_FIXTURE_NORMAL,session_.expiry)){
            close();phase_.store(bridge.handle_live()?LifecyclePhase::Quarantined:LifecyclePhase::Rejected);return;
        }
        uint64_t cleanup_at=0;
        bool opened=false,reopen_pending=false,finish_sent=false,cleanup_retry=false;
        for(;;){
            if(!authority_.session_current()||stopping_.load()){
                request_cancel();bridge.request_cancel();phase_.store(LifecyclePhase::Stopping);
            }
            const auto state=bridge.step();
            native_work_pending_.store(state==ControlPhase::InFlight);
            if(state==ControlPhase::Quarantined){drain_producer();phase_.store(LifecyclePhase::Quarantined);return;}
            if(state==ControlPhase::Retired){
                drain_producer();terminal_.store(bridge.terminal_phase());
                // No producer can still refer to the stack's bridge.
                for(unsigned attempt=0;attempt<32&&bridge.handle_live();++attempt){
                    const bool consumed=bridge.destroy_retired();destroy_status_.store(bridge.destroy_status());
                    if(consumed)break;
                    if(bridge.phase()!=ControlPhase::Retired)break;
                    std::this_thread::sleep_for(std::chrono::milliseconds(1));
                }
                phase_.store(bridge.handle_live()?LifecyclePhase::Quarantined:LifecyclePhase::Retired);return;
            }
            if(state==ControlPhase::Canceling||state==ControlPhase::CleanupPending){
                request_cancel();bridge.request_cancel();
                if(state==ControlPhase::CleanupPending&&!cleanup_retry){cleanup_retry=true;(void)bridge.retry_cleanup();}
            }
            if(stopping_.load()){
                phase_.store(LifecyclePhase::Stopping);const auto now=monotonic_ns();
                if(!cleanup_at)cleanup_at=now;
                if(!now||now<cleanup_at||now-cleanup_at>=cleanup_ns){
                    drain_producer();phase_.store(LifecyclePhase::Quarantined);return;
                }
            }else if(state==ControlPhase::Idle&&!opened){
                bridge_=&bridge;unsigned expected=starting;
                if(gate_.compare_exchange_strong(expected,open)){
                    opened=true;phase_.store(LifecyclePhase::Running);
                }else{bridge_=nullptr;request_cancel();bridge.request_cancel();}
            }else if(state==ControlPhase::ResultReady){
                // Stage10 proves exact current receipt and numeric payload.
                // Do not reopen until the result is consumed AND FFI idle.
                if(completed_.load()+dropped_.load()<max_pairs_&&bridge.consume(&discard_result,nullptr)){
                    const auto count=completed_.fetch_add(1)+1+dropped_.load();
                    if(count==max_pairs_)close();else reopen_pending=true;
                }else{request_cancel();bridge.request_cancel();}
            }else if(state==ControlPhase::Dropped){
                const auto count=dropped_.fetch_add(1)+1+completed_.load();
                if(!drop_v2_||count>max_pairs_){request_cancel();bridge.request_cancel();}
                else if(count==max_pairs_)close();else reopen_pending=true;
            }else if(state==ControlPhase::Idle&&completed_.load()+dropped_.load()==max_pairs_&&!finish_sent){
                close();if(bridge.finish(session_.expiry))finish_sent=true;
                else{request_cancel();bridge.request_cancel();}
            }else if(state==ControlPhase::Idle&&reopen_pending){
                // Only exact paused (producer fully released) may reopen.
                // A concurrent cancel sets closed, which never reopens.
                unsigned expected=paused;
                if(gate_.compare_exchange_strong(expected,open))reopen_pending=false;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
    }
    const std::thread::id owner_;
    const DiagnosticSession session_;
    void* const context_;
    const DiagnosticAuthority::Current current_;
    const unsigned max_pairs_;
    const bool drop_v2_;
    DiagnosticAuthority authority_;
    std::array<char,4096> path_{};
    std::atomic<LifecyclePhase> phase_{LifecyclePhase::Fresh};
    std::atomic<bool> stopping_{false},native_work_pending_{false};
    std::atomic<unsigned> gate_{starting};
    std::atomic<uint64_t> completed_{0},dropped_{0};
    std::atomic<uint32_t> terminal_{0};
    std::atomic<int32_t> destroy_status_{ALLY_RIFE_EMPTY};
    NeutralControlBridge* bridge_=nullptr; // publication/close via gate, not independent lifetime
    gs::CheckedWorker worker_; // joins before state destruction
};
}
