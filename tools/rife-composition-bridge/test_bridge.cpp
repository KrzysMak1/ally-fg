#define ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST 1
#include "bridge.hpp"
#include "../gamescope-integration/rife_reduced_pair.hpp"
#include <cassert>
#include <chrono>
#include <vector>
using namespace allyfg::rife_composition_bridge;
using namespace allyfg::rife_neutral_control;
using namespace allyfg::gamescope_integration;
using namespace std::chrono_literals;
enum class Fault {None,RevokedDuringRecord,OuterRejected,Expired,WrongTicket,MissingTicket,Discard,Retire,WrongExpected,ZeroOwnerOk,ZeroOwnerExpired,PartialHold,UnknownStatus,InitialOutstanding,CleanHold};

template<class T> T fake(uintptr_t n){return reinterpret_cast<T>(n);}
struct Mock {
    Fault fault;
    ExactPair key{};
    bool valid=true,discarded=false,pending=false,quarantined=false;
    unsigned record_count=0,discard_count=0,retire_count=0,destroy_count=0,quarantine_count=0,checks=0;
    AllyRifeExternalTicket ticket{};
    static Mock& get(AllyRifeExternal* p){return *reinterpret_cast<Mock*>(p);}
    static bool current(void* p,const ExactPair& k) noexcept {
        auto& m=*static_cast<Mock*>(p);
        if(m.record_count&&m.fault==Fault::OuterRejected&&++m.checks>=2)m.valid=false;
        return m.valid&&same_key(k.key,m.key.key)&&k.revocation==m.key.revocation&&k.diagnostic_serial==m.key.diagnostic_serial;
    }
    static int record(AllyRifeExternal* p,VkCommandBuffer command,const AllyRifeExternalTarget*,
                      const AllyRifeExternalInput* in,const AllyRifeExternalPair* expected,AllyRifeExternalTicket* out){
        auto& m=get(p);assert(!m.pending&&!m.record_count++&&same_pair(in->pair,*expected));
        assert(same_pair(*expected,external_pair(m.key.key)));
        // Caller changed all four original arrays after offer. The real
        // Stage10 callback/owned source and receipt-valid fields survive.
        assert(in->frame_a_bytes==64&&in->frame_b_bytes==64&&in->frame_a[0]==0x31&&in->frame_b[0]==0x72);
        assert(in->flow_bytes==ALLY_RIFE_FLOW_BYTES&&in->mask_bytes==ALLY_RIFE_MASK_BYTES);
        assert(in->flow[2]==0x80&&in->flow[3]==0x3f&&in->mask[2]==0x80&&in->mask[3]==0x3e);
        m.pending=true;m.ticket={1,1,command,*expected};
        if(m.fault==Fault::WrongTicket)++m.ticket.pair.pair;
        if(m.fault==Fault::MissingTicket||m.fault==Fault::CleanHold)return ALLY_RIFE_EXTERNAL_HOLD;
        *out=m.ticket;
        if(m.fault==Fault::ZeroOwnerOk||m.fault==Fault::ZeroOwnerExpired)out->owner_id=0;
        if(m.fault==Fault::PartialHold){out->owner_id=0;return ALLY_RIFE_EXTERNAL_HOLD;}
        if(m.fault==Fault::UnknownStatus)return 99;
        if(m.fault==Fault::RevokedDuringRecord)m.valid=false;
        if(m.fault==Fault::Expired||m.fault==Fault::ZeroOwnerExpired)return ALLY_RIFE_EXTERNAL_RECORDED_EXPIRED;
        return ALLY_RIFE_EXTERNAL_OK;
    }
    static int outstanding(const AllyRifeExternal* p,AllyRifeExternalTicket* out){
        auto& m=*reinterpret_cast<const Mock*>(p);
        if(!m.pending||m.fault==Fault::MissingTicket)return ALLY_RIFE_EXTERNAL_HOLD;
        *out=m.ticket;return ALLY_RIFE_EXTERNAL_OK;
    }
    static bool discard(void* p,VkCommandBuffer command) noexcept {
        auto& m=*static_cast<Mock*>(p);assert(command==m.ticket.command);++m.discard_count;
        return m.discarded=m.fault!=Fault::Discard;
    }
    static int retire(AllyRifeExternal* p,const AllyRifeExternalTicket* ticket){
        auto& m=get(p);assert(m.discarded&&m.pending&&same_ticket(m.ticket,*ticket));++m.retire_count;
        if(m.fault==Fault::Retire)return ALLY_RIFE_EXTERNAL_HOLD;
        m.pending=false;return ALLY_RIFE_EXTERNAL_OK;
    }
    static int destroy(AllyRifeExternal** p){auto& m=get(*p);assert(!m.pending&&!m.quarantined);++m.destroy_count;*p=nullptr;return ALLY_RIFE_EXTERNAL_OK;}
    static int quarantine(AllyRifeExternal** p){
        auto& m=get(*p);++m.quarantine_count;
        if(m.fault==Fault::MissingTicket)return ALLY_RIFE_EXTERNAL_HOLD;
        *p=nullptr;return ALLY_RIFE_EXTERNAL_OK;
    }
    static void host_quarantine(void* p) noexcept {auto& m=*static_cast<Mock*>(p);assert(!m.quarantined);m.quarantined=true;}
};
struct Full {RifeReducedPairView reduced;std::span<const uint8_t> a_native,b_native;};
bool wait(NeutralControlBridge& b,ControlPhase desired,uint64_t limit){
    while(monotonic_ns()<limit){auto phase=b.step();if(phase==desired)return true;
        if(phase==ControlPhase::Quarantined||phase==ControlPhase::Retired)return false;
        std::this_thread::sleep_for(2ms);}
    return false;
}
int main(int argc,char** argv){
    assert(argc==2);
    for(auto fault:{Fault::None,Fault::RevokedDuringRecord,Fault::OuterRejected,Fault::Expired,Fault::WrongTicket,
                   Fault::MissingTicket,Fault::Discard,Fault::Retire,Fault::WrongExpected,Fault::ZeroOwnerOk,Fault::ZeroOwnerExpired,
                   Fault::PartialHold,Fault::UnknownStatus,Fault::InitialOutstanding,Fault::CleanHold}){
        Mock m{fault};
        NeutralControlBridge control(&Mock::current,&m);
        assert(control.start(argv[1],1,9,ALLY_RIFE_FIXTURE_NORMAL,monotonic_ns()+5'000'000'000ull));
        assert(wait(control,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        auto n=monotonic_ns();ally_rife_pair_v1 k{1,1,7,8,4,4,n-100,n-95,n+5'000'000'000ull};
        m.key={k,9,1,42,11,1,1,1,{0,1,11,1},{1,2,12,2}};
        Domain d{42,11,1,1,1,4,4,true};
        std::vector<uint8_t> a(64,0x31),b(64,0x72),ra(ALLY_RIFE_REDUCED_BYTES),rb(ALLY_RIFE_REDUCED_BYTES);
        Full full={{{{0,1},1,11,{d,7,k.a_pts,true,true,false,true},9,1},
                    {{1,2},1,12,{d,8,k.b_pts,true,true,false,true},9,2},1,1,ra,rb},a,b};
        std::thread producer([&]{
            assert(control.offer(full,k)==OfferStatus::Accepted);
            std::fill(a.begin(),a.end(),0);std::fill(b.begin(),b.end(),0);
            std::fill(ra.begin(),ra.end(),0xff);std::fill(rb.begin(),rb.end(),0xff);
        });producer.join();
        assert(wait(control,ControlPhase::ResultReady,k.deadline));
        if(fault==Fault::InitialOutstanding){m.pending=true;m.ticket={1,1,fake<VkCommandBuffer>(9),external_pair(k)};}
        auto* owner=reinterpret_cast<AllyRifeExternal*>(&m);
        Bridge bridge(owner,{Mock::record,Mock::outstanding,Mock::retire,Mock::destroy,Mock::quarantine},
                      Mock::current,Mock::discard,Mock::host_quarantine,&m);
        assert(!owner);
        AllyRifeExternalTarget target{fake<VkDevice>(1),fake<VkQueue>(2),fake<VkImage>(3),fake<VkImageView>(4),
            0,4,4,VK_FORMAT_B8G8R8A8_UNORM,VK_IMAGE_USAGE_STORAGE_BIT,VK_IMAGE_LAYOUT_GENERAL,ALLY_RIFE_EXTERNAL_OPTIMAL};
        auto expected=m.key;
        if(fault==Fault::WrongExpected)++expected.a.serial; // current callback deliberately ignores this stamp
        auto outcome=bridge.exercise(control,fake<VkCommandBuffer>(5),target,expected);
        const bool quarantine=fault==Fault::WrongTicket||fault==Fault::MissingTicket||fault==Fault::Discard||fault==Fault::Retire||
            fault==Fault::ZeroOwnerOk||fault==Fault::ZeroOwnerExpired||fault==Fault::PartialHold||
            fault==Fault::UnknownStatus||fault==Fault::InitialOutstanding;
        assert(outcome==(quarantine?Outcome::Quarantined:fault==Fault::None?Outcome::RecordedAndDiscarded:Outcome::Rejected));
        assert(m.record_count==(fault==Fault::WrongExpected||fault==Fault::InitialOutstanding?0u:1u));
        assert(m.discard_count==m.record_count);
        assert(m.retire_count==(fault==Fault::None||fault==Fault::RevokedDuringRecord||fault==Fault::OuterRejected||
            fault==Fault::Expired||fault==Fault::Retire||fault==Fault::CleanHold?1u:0u));
        assert(bridge.quarantined()==quarantine&&m.quarantined==quarantine);
        assert(bridge.exercise(control,fake<VkCommandBuffer>(5),target,expected)==Outcome::Rejected);
        assert(bridge.close()!=quarantine);
        assert(m.destroy_count==(!quarantine)&&m.quarantine_count==quarantine);
        if(fault==Fault::InitialOutstanding)assert(control.step()!=ControlPhase::ResultReady);
        control.request_cancel();
        assert(wait(control,ControlPhase::Retired,monotonic_ns()+10'000'000'000ull));
        for(unsigned i=0;i<100&&!control.destroy_retired();++i)std::this_thread::sleep_for(2ms);
        assert(!control.handle_live());
    }
}
