#pragma once
#include <condition_variable>
#include <cstdint>
#include <cstdlib>
#include <functional>
#include <limits>
#include <mutex>
#include <optional>
#include <atomic>
#include <pthread.h>

#include <utility>

// Reusable bounded handoff reference for compositor-owned work outside the
// render thread. No inference backend or actual compositor connection here.
namespace allyfg::gamescope_integration {

// Gamescope's pinned build disables C++ exceptions. A checked pthread start
// keeps optional diagnostics disabled if the OS cannot create a thread.
class CheckedWorker {
public:
    using Entry=void (*)(void*);
    using Create=decltype(&pthread_create);
    bool start(Entry entry,void* context,Create create=&pthread_create) noexcept {
        if (started_||stopping()) return false;
        entry_=entry;context_=context;
        started_=create(&thread_,nullptr,&invoke,this)==0;
        return started_;
    }
    void request_stop() noexcept { stop_.store(true,std::memory_order_release); }
    bool stopping() const noexcept { return stop_.load(std::memory_order_acquire); }
    const std::atomic_bool& stop_flag() const noexcept { return stop_; }
    bool started() const noexcept { return started_; }
    void join() noexcept {
        if (started_) {
            // The thread is joinable and this is its owner, never itself.
            if (pthread_join(thread_,nullptr)!=0) std::abort();
            started_=false;
        }
    }
    ~CheckedWorker() { request_stop();join(); }
    CheckedWorker()=default;
    CheckedWorker(const CheckedWorker&)=delete;
    CheckedWorker& operator=(const CheckedWorker&)=delete;
private:
    static void* invoke(void* self) {
        auto& worker=*static_cast<CheckedWorker*>(self);
        worker.entry_(worker.context_);
        return nullptr;
    }
    pthread_t thread_{};
    Entry entry_=nullptr;
    void* context_=nullptr;
    std::atomic_bool stop_{false};
    bool started_=false; // owner thread only
};

template<class Job,class Output>
class LatestWorker {
public:
    using Handler=std::function<std::optional<Output>(Job,const std::atomic_bool&)>;
    explicit LatestWorker(Handler handler,CheckedWorker::Create create=&pthread_create)
        :handler_(std::move(handler)) {
        (void)worker_.start([](void* self){static_cast<LatestWorker*>(self)->run();},this,create);
    }
    ~LatestWorker() {
        { std::lock_guard lock(mutex_);worker_.request_stop(); }
        wake_.notify_all();
        worker_.join();
        // A production NPU child
        // must have an independently bounded request/termination path.
    }
    LatestWorker(const LatestWorker&)=delete;
    LatestWorker& operator=(const LatestWorker&)=delete;

    // Compositor side: try-lock only, latest pending replaces older pending.
    // Use bounded lightweight jobs/results; expensive destructor/allocations
    // are not appropriate for a compositor timing-critical caller.
    bool submit(Job job) {
        std::unique_lock lock(mutex_,std::try_to_lock);
        if (!worker_.started()||!lock||serial_==std::numeric_limits<std::uint64_t>::max()) return false;
        ++serial_;
        pending_.emplace(Envelope{serial_,std::move(job)});
        completed_.reset();
        lock.unlock();
        wake_.notify_one();
        return true;
    }

    std::optional<Output> take() {
        std::unique_lock lock(mutex_,std::try_to_lock);
        if (!lock||!completed_) return {};
        auto result=std::move(completed_);
        completed_.reset();
        return result;
    }

private:
    struct Envelope { std::uint64_t serial; Job job; };
    void run() {
        while (!worker_.stopping()) {
            std::optional<Envelope> job;
            {
                std::unique_lock lock(mutex_);
                wake_.wait(lock,[this]{return worker_.stopping()||pending_.has_value();});
                if (worker_.stopping()) return;
                job=std::move(pending_);
                pending_.reset();
            }
            // A handler returns empty on failure. No throwing contract: pinned
            // Gamescope disables exceptions, as does this compile fixture.
            auto output=handler_(std::move(job->job),worker_.stop_flag());
            {
                std::lock_guard lock(mutex_);
                if (!worker_.stopping()&&job->serial==serial_&&output)
                    completed_=std::move(output);
            }
        }
    }

    Handler handler_;
    std::mutex mutex_;
    std::condition_variable wake_;
    std::uint64_t serial_=0;
    std::optional<Envelope> pending_;
    std::optional<Output> completed_;
    // Last member: joins before destroying mutex, handoff state and handler.
    CheckedWorker worker_;
};

} // namespace allyfg::gamescope_integration
