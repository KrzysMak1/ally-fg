#pragma once
#include <condition_variable>
#include <cstdint>
#include <functional>
#include <limits>
#include <mutex>
#include <optional>
#include <stop_token>
#include <thread>
#include <utility>

// Reusable bounded handoff reference for compositor-owned work outside the
// render thread. No inference backend or actual compositor connection here.
namespace allyfg::gamescope_integration {

template<class Job,class Output>
class LatestWorker {
public:
    using Handler=std::function<std::optional<Output>(Job,std::stop_token)>;
    explicit LatestWorker(Handler handler)
        :handler_(std::move(handler)),worker_([this](std::stop_token stop){run(stop);}) {}
    ~LatestWorker() {
        worker_.request_stop();
        wake_.notify_all();
        // jthread joins before members are destroyed. A production NPU child
        // must have an independently bounded request/termination path.
    }
    LatestWorker(const LatestWorker&)=delete;
    LatestWorker& operator=(const LatestWorker&)=delete;

    // Compositor side: try-lock only, latest pending replaces older pending.
    // Use bounded lightweight jobs/results; expensive destructor/allocations
    // are not appropriate for a compositor timing-critical caller.
    bool submit(Job job) {
        std::unique_lock lock(mutex_,std::try_to_lock);
        if (!lock||serial_==std::numeric_limits<std::uint64_t>::max()) return false;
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
    void run(std::stop_token stop) {
        while (!stop.stop_requested()) {
            std::optional<Envelope> job;
            {
                std::unique_lock lock(mutex_);
                if (!wake_.wait(lock,stop,[this]{return pending_.has_value();})) return;
                if (stop.stop_requested()) return;
                job=std::move(pending_);
                pending_.reset();
            }
            std::optional<Output> output;
            // A failed worker cannot manufacture usable motion; the caller
            // sees no generated result and must enforce its own deadline.
            try { output=handler_(std::move(job->job),stop); }
            catch (...) { output.reset(); }
            {
                std::lock_guard lock(mutex_);
                if (!stop.stop_requested()&&job->serial==serial_&&output)
                    completed_=std::move(output);
            }
        }
    }

    Handler handler_;
    std::mutex mutex_;
    std::condition_variable_any wake_;
    std::uint64_t serial_=0;
    std::optional<Envelope> pending_;
    std::optional<Output> completed_;
    // Last member: joins before destroying mutex, handoff state and handler.
    std::jthread worker_;
};

} // namespace allyfg::gamescope_integration
