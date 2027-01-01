#include "snapshot_slots.hpp"
#include <cassert>
#include <iostream>

using namespace allyfg::gamescope_integration;

int main() {
    SnapshotSlots slots;
    auto a=slots.reserve();
    auto b=slots.reserve();
    assert(a&&b&&a->index!=b->index);
    assert(!slots.reserve());
    assert(!slots.claim_latest()); // recording/GPU pending is not host readable
    assert(slots.submitted(*a)&&slots.submitted(*b));
    assert(!slots.claim_latest());
    assert(!slots.completed({a->index,a->serial+1},true));
    assert(slots.completed(*a,true)&&slots.completed(*b,true));
    auto latest=slots.claim_latest();
    assert(latest==b);
    assert(slots.state(a->index)==SnapshotSlots::State::WorkerDone); // older ready dropped
    assert(slots.state(b->index)==SnapshotSlots::State::WorkerBusy);
    assert(slots.reclaim(a->index));
    assert(!slots.reclaim(b->index));
    auto c=slots.reserve();
    assert(c&&c->index==a->index&&c->serial>a->serial);
    assert(!slots.abort_record(*a)); // stale handle cannot recycle c
    assert(slots.abort_record(*c));
    assert(!slots.worker_finished(*a));
    assert(slots.worker_finished(*b));
    assert(slots.reclaim(b->index));

    auto d=slots.reserve();
    assert(d&&slots.submitted(*d));
    assert(slots.completed(*d,false)); // GPU done but focus invalidated
    assert(!slots.claim_latest());
    auto e=slots.reserve();
    assert(e&&slots.submitted(*e)&&slots.poison(*e));
    assert(slots.state(e->index)==SnapshotSlots::State::Poisoned);
    assert(!slots.reclaim(e->index));
    auto f=slots.reserve();
    assert(f&&f->index!=e->index);
    assert(slots.abort_record(*f));
    std::cout<<"PASS two-slot snapshot ownership: no prerender read, latest-only, stale rejection, poison quarantine\n";
}
