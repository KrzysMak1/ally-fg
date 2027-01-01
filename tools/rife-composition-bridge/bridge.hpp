#pragma once
#ifndef ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST
#error "Composition bridge is explicit neutral-test code only"
#endif
#include "../rife-ffi/control/neutral_control.hpp"
#include "../rife-external-ffi/ally_rife_external.h"

namespace allyfg::rife_composition_bridge {
namespace nc=allyfg::rife_neutral_control;

// Trusted host binds these exact ABI functions and keeps their library,
// Vulkan device/target/command and callback context alive. No dynamic loader
// choice, device acquisition, submit or present is supplied by this bridge.
struct RecorderApi {
    decltype(&ally_rife_external_record) record;
    decltype(&ally_rife_external_outstanding) outstanding;
    decltype(&ally_rife_external_retire) retire;
    decltype(&ally_rife_external_destroy) destroy;
    decltype(&ally_rife_external_quarantine) quarantine;
};
enum class Outcome {Rejected,RecordedAndDiscarded,Quarantined};
inline AllyRifeExternalPair external_pair(const ally_rife_pair_v1& p) noexcept {
    return {p.generation,p.pair,p.first,p.second,p.width,p.height,p.a_pts,p.b_pts,p.deadline};
}
inline bool same_pair(const AllyRifeExternalPair& a,const AllyRifeExternalPair& b) noexcept {
    return a.generation==b.generation&&a.pair==b.pair&&a.first==b.first&&a.second==b.second&&
        a.width==b.width&&a.height==b.height&&a.a_pts==b.a_pts&&a.b_pts==b.b_pts&&a.deadline_ns==b.deadline_ns;
}
inline bool same_ticket(const AllyRifeExternalTicket& a,const AllyRifeExternalTicket& b) noexcept {
    return a.owner_id==b.owner_id&&a.serial==b.serial&&a.command==b.command&&same_pair(a.pair,b.pair);
}

class Bridge final {
public:
    // Host must actually reset/free the never-submitted, exclusively owned
    // begun command; success must mean definitive discard, not a bool
    // supplied by a user, an unproved fence or a promise to reset later.
    using Discard=bool(*)(void*,VkCommandBuffer) noexcept;
    // Terminal host action retaining device/loader/target/command resources.
    // No Vulkan calls or replacement owner, regardless of quarantine ABI
    // return. Host callbacks must be synchronous, bounded, and nonreentrant.
    using Quarantine=void(*)(void*) noexcept;
    Bridge(AllyRifeExternal*& owner,RecorderApi api,nc::NeutralControlBridge::Current current,
           Discard discard,Quarantine quarantine,void* context) noexcept:
        api_(api),current_(current),discard_(discard),quarantine_(quarantine),context_(context),
        thread_(std::this_thread::get_id()) {
        if(owner&&api.record&&api.outstanding&&api.retire&&api.destroy&&api.quarantine&&current&&discard&&quarantine){
            owner_=owner;owner=nullptr;
        }
    }
    Bridge(const Bridge&)=delete;
    Bridge& operator=(const Bridge&)=delete;
    ~Bridge(){
        // Contract: same owner thread, quiescent, valid callback context.
        // Never unload or destroy a device on behalf of the caller.
        if(owner_&&!closed_&&on_owner())(void)close();
        if(owner_&&!quarantined_&&on_owner())poison();
    }
    // Never submits even successful recordings. Only actual Stage10 consume
    // can enter the private recording callback. A rejected outer consume
    // (including revocation after callback) ALWAYS discards/retires first.
    Outcome exercise(nc::NeutralControlBridge& control,VkCommandBuffer command,
                     const AllyRifeExternalTarget& target,const nc::ExactPair& expected) noexcept {
        if(!on_owner()||busy_||!owner_||closed_||quarantined_||!command)return Outcome::Rejected;
        Guard guard(busy_);
        command_=command;target_=target;expected_=expected;
        attempted_=false;accepted_=false;reported_={};record_code_=ALLY_RIFE_EXTERNAL_HOLD;
        if(!eligible(expected_))return Outcome::Rejected;
        // Never record over an already outstanding owner.
        AllyRifeExternalTicket existing{};
        if(api_.outstanding(owner_,&existing)!=ALLY_RIFE_EXTERNAL_HOLD||!same_ticket(existing,{})){
            control.request_cancel();poison();return Outcome::Quarantined;
        }
        const bool consumed=control.consume(&deliver,this);
        const bool current=consumed&&accepted_&&eligible(expected_);
        if(!attempted_)return Outcome::Rejected;
        // A HOLD could be before or after actual command recording. Query
        // exact outstanding even on HOLD. The command must be discarded
        // independent of receipt/callback success, never implicitly reused.
        AllyRifeExternalTicket recovered{};
        const int status=api_.outstanding(owner_,&recovered);
        const bool correlated=status==ALLY_RIFE_EXTERNAL_OK&&
            recovered.owner_id&&recovered.serial&&recovered.command==command_&&
            same_pair(recovered.pair,external_pair(expected_.key));
        const bool consistent=correlated&&
            ((record_code_==ALLY_RIFE_EXTERNAL_OK||record_code_==ALLY_RIFE_EXTERNAL_RECORDED_EXPIRED)
                ?same_ticket(recovered,reported_):
             record_code_==ALLY_RIFE_EXTERNAL_HOLD&&same_ticket(reported_,{}));
        if(!discard_(context_,command_)){control.request_cancel();poison();return Outcome::Quarantined;}
        // No known ticket is conservatively quarantined: Rust may have an
        // internal recording not yet published in the ABI outstanding slot.
        if(!consistent||api_.retire(owner_,&recovered)!=ALLY_RIFE_EXTERNAL_OK){
            control.request_cancel();poison();return Outcome::Quarantined;
        }
        AllyRifeExternalTicket after{};
        if(api_.outstanding(owner_,&after)!=ALLY_RIFE_EXTERNAL_HOLD||!same_ticket(after,{})){
            control.request_cancel();poison();return Outcome::Quarantined;
        }
        if(current&&eligible(expected_))return Outcome::RecordedAndDiscarded;
        control.request_cancel();
        return Outcome::Rejected;
    }
    bool close() noexcept {
        if(!on_owner()||busy_||quarantined_)return false;
        if(closed_)return true;
        Guard guard(busy_);
        if(!owner_){closed_=true;return true;}
        if(api_.destroy(&owner_)!=ALLY_RIFE_EXTERNAL_OK||owner_){poison();return false;}
        closed_=true;return true;
    }
    bool quarantined() const noexcept {return quarantined_;}
private:
    struct Guard {bool& flag;explicit Guard(bool& f):flag(f){flag=true;}~Guard(){flag=false;}};
    bool on_owner() const noexcept {return std::this_thread::get_id()==thread_;}
    bool eligible(const nc::ExactPair& p) const noexcept {
        const auto n=nc::monotonic_ns();
        if(!n||p.key.b_pts>n||p.key.deadline<=n||p.key.deadline-n>nc::max_ns||!current_(context_,p))return false;
        const auto after=nc::monotonic_ns();
        return after>=n&&after<p.key.deadline;
    }
    static bool exact(const nc::ExactPair& a,const nc::ExactPair& b) noexcept {
        return nc::same_key(a.key,b.key)&&a.revocation==b.revocation&&a.diagnostic_serial==b.diagnostic_serial&&
            a.app==b.app&&a.window==b.window&&a.surface_epoch==b.surface_epoch&&
            a.geometry_epoch==b.geometry_epoch&&a.display_epoch==b.display_epoch&&a.a==b.a&&a.b==b.b;
    }
    static bool deliver(void* context,const nc::DiagnosticView& v) noexcept {
        return static_cast<Bridge*>(context)->record(v);
    }
    bool record(const nc::DiagnosticView& v) noexcept {
        if(attempted_||!exact(v.pair,expected_)||!nc::same_key(v.evidence.key,v.pair.key)||
           v.evidence.hardware_verified||v.evidence.reserved||!eligible(v.pair))return false;
        const auto& k=v.pair.key;
        if(k.width<2||k.height<2||k.width>1920||k.height>1080||k.width!=target_.width||k.height!=target_.height||
           !target_.device||!target_.queue||!target_.image||!target_.view||
           target_.format!=VK_FORMAT_B8G8R8A8_UNORM||target_.layout!=VK_IMAGE_LAYOUT_GENERAL||
           !(target_.usage&VK_IMAGE_USAGE_STORAGE_BIT)||v.a_native.size()!=size_t(k.width)*k.height*4||
           v.b_native.size()!=v.a_native.size()||v.flow.size()!=ALLY_RIFE_FLOW_BYTES||v.mask.size()!=ALLY_RIFE_MASK_BYTES||
           v.evidence.flow_bytes!=v.flow.size()||v.evidence.mask_bytes!=v.mask.size())return false;
        // Stage10 privately checks exact source SHA and field SHA, numeric
        // bounds, RA01+SA01 before this callback. It owns these immutable
        // buffers until callback return; external ABI copies synchronously.
        const auto key=external_pair(k);
        const auto expected=external_pair(expected_.key);
        const AllyRifeExternalInput in{key,v.a_native.data(),v.b_native.data(),v.flow.data(),v.mask.data(),
            v.a_native.size(),v.b_native.size(),v.flow.size(),v.mask.size(),k.width,k.height};
        if(!eligible(v.pair))return false;
        attempted_=true;
        record_code_=api_.record(owner_,command_,&target_,&in,&expected,&reported_);
        accepted_=record_code_==ALLY_RIFE_EXTERNAL_OK&&reported_.owner_id&&reported_.serial&&
            reported_.command==command_&&same_pair(reported_.pair,key)&&eligible(v.pair);
        return accepted_;
    }
    void poison() noexcept {
        if(quarantined_)return;
        quarantined_=true;
        if(owner_)(void)api_.quarantine(&owner_);
        // Even ABI HOLD (unknown hidden outstanding) retains the live owner
        // and all caller resources; never retry or destroy from this object.
        quarantine_(context_);
    }
    const RecorderApi api_;
    const nc::NeutralControlBridge::Current current_;
    const Discard discard_;
    const Quarantine quarantine_;
    void* const context_;
    const std::thread::id thread_;
    AllyRifeExternal* owner_=nullptr;
    VkCommandBuffer command_=VK_NULL_HANDLE;
    AllyRifeExternalTarget target_{};
    nc::ExactPair expected_{};
    AllyRifeExternalTicket reported_{};
    int record_code_=ALLY_RIFE_EXTERNAL_HOLD;
    bool busy_=false,closed_=false,quarantined_=false,attempted_=false,accepted_=false;
};
}
