#pragma once
#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>

// Two-slot, compositor-producer / one-worker-consumer ownership protocol.
// GPU completion is asserted by the compositor only after actual stock sequence completion and
// transfer-to-host dependency. Atomic handoff then establishes CPU ordering.
namespace allyfg::gamescope_integration {

class SnapshotSlots {
public:
    static constexpr std::size_t count=2;
    enum class State { Free, Recording, GpuPending, Ready, WorkerBusy, WorkerDone, Poisoned };
    struct Ticket {
        std::size_t index;
        std::uint64_t serial;
        friend bool operator==(const Ticket&,const Ticket&)=default;
    };
    State state(std::size_t index) const {
        return index<count?slots_[index].state.load(std::memory_order_acquire):State::Poisoned;
    }

    // Only the compositor thread calls reserve/submitted/completed/reclaim.
    std::optional<Ticket> reserve() {
        if (next_serial_==std::numeric_limits<std::uint64_t>::max()) return {};
        for (std::size_t i=0;i<count;++i) {
            State expected=State::Free;
            if (slots_[i].state.compare_exchange_strong(expected,State::Recording,
                    std::memory_order_acq_rel)) {
                const auto serial=++next_serial_;
                slots_[i].serial.store(serial,std::memory_order_relaxed);
                return Ticket{i,serial};
            }
        }
        return {}; // No wait or allocation on pressure.
    }
    bool submitted(Ticket t) { return transition(t,State::Recording,State::GpuPending); }
    bool abort_record(Ticket t) { return transition(t,State::Recording,State::Free); }
    bool poison(Ticket t) { return transition(t,State::GpuPending,State::Poisoned); }

    // Release GPU/source ownership before calling this. The worker may start
    // reading as soon as Ready is published; producer metadata must be stable.
    bool completed(Ticket t,bool publish) {
        return transition(t,State::GpuPending,publish?State::Ready:State::Free);
    }
    bool reclaim(std::size_t i) {
        if (i>=count) return false;
        State expected=State::WorkerDone;
        return slots_[i].state.compare_exchange_strong(expected,State::Free,std::memory_order_acq_rel);
    }

    bool has_ready() const {
        for (std::size_t i=0;i<count;++i)
            if (state(i)==State::Ready) return true;
        return false;
    }

    // Only one background worker calls claim_latest / worker_finished.
    // The producer never revokes Ready or WorkerBusy slots.
    std::optional<Ticket> claim_latest() {
        std::optional<Ticket> newest;
        for (std::size_t i=0;i<count;++i) {
            if (state(i)!=State::Ready) continue;
            const auto serial=slots_[i].serial.load(std::memory_order_relaxed);
            Ticket t{i,serial};
            if (serial<=last_claimed_) {
                (void)transition(t,State::Ready,State::WorkerDone);
            } else if (!newest||serial>newest->serial) newest=t;
        }
        if (!newest||!transition(*newest,State::Ready,State::WorkerBusy)) return {};
        last_claimed_=newest->serial;
        for (std::size_t i=0;i<count;++i) {
            if (state(i)!=State::Ready) continue;
            const auto serial=slots_[i].serial.load(std::memory_order_relaxed);
            if (serial<last_claimed_)
                (void)transition({i,serial},State::Ready,State::WorkerDone);
        }
        return newest;
    }
    bool worker_finished(Ticket t) {
        return transition(t,State::WorkerBusy,State::WorkerDone);
    }
private:
    struct Slot {
        std::atomic<State> state{State::Free};
        std::atomic<std::uint64_t> serial{0};
    };
    bool transition(Ticket t,State from,State to) {
        if (t.index>=count||t.serial==0||
            slots_[t.index].serial.load(std::memory_order_acquire)!=t.serial) return false;
        return slots_[t.index].state.compare_exchange_strong(from,to,std::memory_order_acq_rel);
    }
    std::array<Slot,count> slots_{};
    std::uint64_t next_serial_=0; // compositor thread only
    std::uint64_t last_claimed_=0; // worker only
};

} // namespace allyfg::gamescope_integration
