#include "latest_worker.hpp"
#include <cassert>
#include <cerrno>
#include <chrono>
#include <iostream>
#include <semaphore>
#include <thread>

using namespace allyfg::gamescope_integration;
using namespace std::chrono_literals;

int main() {
    LatestWorker<int,int> unavailable([](int,const std::atomic_bool&)->std::optional<int>{
        assert(false);return {};
    },+[](pthread_t*,const pthread_attr_t*,void*(*)(void*),void*) noexcept ->int{return EAGAIN;});
    assert(!unavailable.submit(7)&&!unavailable.take());
    std::binary_semaphore entered_first(0),release_first(0),entered_latest(0),release_latest(0);
    LatestWorker<int,int> worker([&](int value,const std::atomic_bool&)->std::optional<int> {
        if (value==1) {
            entered_first.release();
            release_first.acquire();
        } else if (value==3) {
            entered_latest.release();
            release_latest.acquire();
        } else {
            // 2 must be replaced while 1 is active; a non-latest execution is a failure.
            assert(false);
        }
        return value*10;
    });
    auto submit=[&](int n) {
        const auto limit=std::chrono::steady_clock::now()+2s;
        while (!worker.submit(n)) {
            assert(std::chrono::steady_clock::now()<limit);
            std::this_thread::yield();
        }
    };
    submit(1);
    assert(entered_first.try_acquire_for(2s));
    submit(2);
    submit(3);
    release_first.release();
    assert(entered_latest.try_acquire_for(2s));
    assert(!worker.take()); // superseded first result cannot escape
    release_latest.release();
    auto limit=std::chrono::steady_clock::now()+2s;
    std::optional<int> out;
    while (!(out=worker.take())) {
        assert(std::chrono::steady_clock::now()<limit);
        std::this_thread::yield();
    }
    assert(*out==30);
    assert(!worker.take()); // one-shot delivery
    std::cout<<"PASS latest worker: one active + one replaceable pending, stale result suppressed\n";
}
