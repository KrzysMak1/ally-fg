#pragma once
#include "linux-dmabuf-client.h"
#include <chrono>
#include <cstdint>
#include <fcntl.h>
#include <sys/stat.h>

namespace allyfg::gamescope_integration {
// Wire-only, one-shot, owner-thread helper; never connects, flushes, dispatches,
// attaches, waits, allocates a GPU image, or establishes device admission.
// The factory's own queue/connection is inherited by params and the new buffer.
class AsyncDmabufImport {
public:
    using Clock=std::chrono::steady_clock;
    static constexpr uint32_t argb8888=uint32_t('A')|(uint32_t('R')<<8)|(uint32_t('2')<<16)|(uint32_t('4')<<24);
    struct Plane {
        int fd=-1;
        uint32_t width=0,height=0,offset=0,stride=0;
        uint64_t allocation_bytes=0;
    };
    enum class State {Fresh,Rejected,Pending,ExpiredPending,Ready,Failed,Expired,ConnectionError,Transferred,Closing,Disconnected};
    AsyncDmabufImport()=default;
    AsyncDmabufImport(const AsyncDmabufImport&)=delete;
    AsyncDmabufImport& operator=(const AsyncDmabufImport&)=delete;
    AsyncDmabufImport(AsyncDmabufImport&&)=delete;
    AsyncDmabufImport& operator=(AsyncDmabufImport&&)=delete;

    // The control owner must retain the actual allocation through pending
    // drain or confirmed disconnect. This destructor is only defensive:
    // detaching userdata avoids UAF on a late terminal event, but does NOT
    // authorize dropping the allocation or starting another request.
    // The owner must report actual display disconnection before destruction.
    ~AsyncDmabufImport(){
        if(params_) wl_proxy_set_user_data(reinterpret_cast<wl_proxy*>(params_),nullptr);
        if(buffer_){
            if(state_==State::ConnectionError) wl_proxy_destroy(reinterpret_cast<wl_proxy*>(buffer_));
            else wl_buffer_destroy(buffer_);
        }
    }

    // Only after independent exact v4 feedback/device/export proof.
    // One borrowed FD; libwayland duplicates fd arguments on marshal, so the
    // caller may close its own descriptor after begin returns. This checks a
    // narrow linear one-plane layout, not DMA-BUF provenance or physical GPU.
    bool begin(zwp_linux_dmabuf_v1* factory,const Plane& p,std::chrono::milliseconds timeout) noexcept {
        if(state_!=State::Fresh) return false;
        state_=State::Rejected;
        if(!factory || zwp_linux_dmabuf_v1_get_version(factory)<4 ||
           timeout.count()<1 || timeout.count()>5000 || !valid_plane(p))
            return false;
        params_=zwp_linux_dmabuf_v1_create_params(factory);
        if(!params_) return false;
        if(zwp_linux_buffer_params_v1_add_listener(params_,&params_listener_,this)!=0){
            zwp_linux_buffer_params_v1_destroy(params_);params_=nullptr;return false;
        }
        deadline_=Clock::now()+timeout;
        state_=State::Pending;
        zwp_linux_buffer_params_v1_add(params_,p.fd,0,p.offset,p.stride,0,0);
        zwp_linux_buffer_params_v1_create(params_,int32_t(p.width),int32_t(p.height),argb8888,0);
        // Marshalled only, not a transport/host acknowledgement.
        return true;
    }

    State state() const noexcept {return state_;}
    bool retains_allocation() const noexcept {return params_ || buffer_ || state_==State::ConnectionError;}
    State poll() noexcept {
        if(Clock::now()>=deadline_){
            if(state_==State::Pending) state_=State::ExpiredPending;
            else if(state_==State::Ready){
                wl_buffer_destroy(buffer_);buffer_=nullptr;state_=State::Expired;
            }
        }
        return state_;
    }

    // Feedback/device/generation change invalidates an unattached result.
    // Pending params are still retained until exact terminal drain.
    void invalidate_unattached() noexcept {
        if(state_==State::Pending) state_=State::ExpiredPending;
        else if(state_==State::Ready){
            wl_buffer_destroy(buffer_);buffer_=nullptr;state_=State::Expired;
        }
    }

    // Event-loop owner reports fatal transport/protocol failure. No wire
    // requests/handovers now; pending object is not assumed retired until
    // actual display disconnect or an exact terminal callback, if dispatched.
    void transport_failed() noexcept {
        if(retains_allocation()) state_=State::ConnectionError;
    }
    // After stopping all dispatch, immediately before destroying this
    // exact connection: locally release our proxies (no wire request).
    // Pending allocation retention remains mandatory until disconnect.
    void prepare_display_disconnect() noexcept {
        state_=retains_allocation()?State::ConnectionError:State::Closing;
        if(params_){wl_proxy_destroy(reinterpret_cast<wl_proxy*>(params_));params_=nullptr;}
        if(buffer_){wl_proxy_destroy(reinterpret_cast<wl_proxy*>(buffer_));buffer_=nullptr;}
    }
    // Must be called AFTER the exact factory display has actually been
    // disconnected (after prepare_display_disconnect) and can never dispatch
    // again, not just after an error.
    void after_display_disconnected() noexcept {
        params_=nullptr;buffer_=nullptr;state_=State::Disconnected;
    }
    // Unattached output only. Install the exact future ownership listener
    // before handing the proxy to the owner; never hand it out twice.
    wl_buffer* take_unattached(const wl_buffer_listener* listener,void* context) noexcept {
        if(poll()!=State::Ready || !listener || !listener->release) return nullptr;
        if(wl_buffer_add_listener(buffer_,listener,context)!=0){
            wl_buffer_destroy(buffer_);buffer_=nullptr;state_=State::Failed;return nullptr;
        }
        auto* result=buffer_;buffer_=nullptr;state_=State::Transferred;return result;
    }

private:
    static bool valid_plane(const Plane& p) noexcept {
        if(p.fd<0 || !p.width || !p.height || p.width>4096 || p.height>4096 ||
           p.stride<p.width*4u || (p.stride&3u) || (p.offset&3u) ||
           !p.allocation_bytes || p.allocation_bytes>128u*1024u*1024u)
            return false;
        const uint64_t end=uint64_t(p.offset)+uint64_t(p.stride)*p.height;
        struct stat st{};
        return end<=p.allocation_bytes && fcntl(p.fd,F_GETFD)>=0 &&
               fstat(p.fd,&st)==0 && st.st_size>=0 && p.allocation_bytes<=uint64_t(st.st_size);
    }
    static void created(void* data,zwp_linux_buffer_params_v1* params,wl_buffer* buffer) noexcept {
        auto* self=static_cast<AsyncDmabufImport*>(data);
        // A detached owner's late event still destroys the server-created,
        // never-attached buffer and one-use params. No destroyed C++ userdata.
        if(!self){
            if(buffer) wl_buffer_destroy(buffer);
            zwp_linux_buffer_params_v1_destroy(params);return;
        }
        if(params!=self->params_){
            // Impossible for a conforming exact listener. Do not retire current params.
            if(buffer) wl_buffer_destroy(buffer);
            self->transport_failed();return;
        }
        self->complete(params,buffer);
    }
    static void failed(void* data,zwp_linux_buffer_params_v1* params) noexcept {
        auto* self=static_cast<AsyncDmabufImport*>(data);
        if(!self){zwp_linux_buffer_params_v1_destroy(params);return;}
        if(params!=self->params_){self->transport_failed();return;}
        self->complete(params,nullptr);
    }
    void complete(zwp_linux_buffer_params_v1* params,wl_buffer* buffer) noexcept {
        poll();
        if(state_==State::ConnectionError){
            // Local destruction only on a failed transport; no future handoff.
            wl_proxy_destroy(reinterpret_cast<wl_proxy*>(params));
            if(buffer) wl_proxy_destroy(reinterpret_cast<wl_proxy*>(buffer));
            params_=nullptr;return;
        }
        zwp_linux_buffer_params_v1_destroy(params);params_=nullptr;
        if(state_!=State::Pending){
            if(buffer) wl_buffer_destroy(buffer);
            state_=State::Expired;return;
        }
        if(!buffer){state_=State::Failed;return;}
        buffer_=buffer;state_=State::Ready;
    }
    static constexpr zwp_linux_buffer_params_v1_listener params_listener_{created,failed};
    zwp_linux_buffer_params_v1* params_=nullptr;
    wl_buffer* buffer_=nullptr;
    Clock::time_point deadline_{};
    State state_=State::Fresh;
};
}
