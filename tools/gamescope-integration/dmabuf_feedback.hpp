// Neutral linux-dmabuf v4 feedback state machine, no allocator or stock path.
#ifndef ALLYFG_DMABUF_FEEDBACK_HPP
#define ALLYFG_DMABUF_FEEDBACK_HPP
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>
#include <cstdint>
#include <cstddef>
#include <utility>
#include <cstring>
#include <optional>
#include <set>
#include <tuple>
#include <vector>

namespace allyfg::dmabuf_feedback {
constexpr size_t MaxTable=65536, MaxPairs=65536, MaxTranches=128;
struct Format {
    uint32_t fourcc{};
    uint64_t modifier{};
    friend bool operator==(const Format&, const Format&)=default;
};
struct Tranche {
    dev_t target{};
    uint32_t flags{};
    std::vector<Format> formats;
};
struct Snapshot {
    uint64_t generation{};
    dev_t main{};
    std::vector<Tranche> tranches;
};
struct OwnedFd {
    int fd;
    ~OwnedFd(){if(fd>=0)close(fd);}
};
struct Mapping {
    void *ptr;
    size_t size;
    ~Mapping(){if(ptr!=MAP_FAILED)munmap(ptr,size);}
};

class Parser {
    bool failed_=false, pending_=false, flags_seen_=false;
    std::optional<dev_t> main_;
    std::optional<Tranche> active_;
    std::vector<Format> table_;
    std::optional<std::vector<Format>> new_table_;
    std::vector<Tranche> tranches_;
    std::set<std::tuple<dev_t,uint32_t,uint32_t,uint64_t>> seen_;
    std::optional<Snapshot> current_;
    uint64_t generation_=0;
    static std::optional<dev_t> device(const void* data,size_t n) {
        if(!data || n!=sizeof(dev_t))return {};
        dev_t value{};
        std::memcpy(&value,data,sizeof(value));
        if(!value || makedev(major(value),minor(value))!=value)return {};
        return value;
    }
    const std::vector<Format>& effective_table() const {
        return new_table_ ? *new_table_ : table_;
    }

public:
    bool failed()const{return failed_;}
    bool reject() noexcept {
        failed_=true;
        current_.reset();
        return false;
    }
    // Previous snapshot never usable while a new feedback transaction is open.
    const Snapshot* current()const {
        return !failed_ && !pending_ && current_ ? &*current_ : nullptr;
    }
    bool format_table(int fd,uint32_t bytes) noexcept {
        OwnedFd owned{fd}; // Always consume Wayland-delivered fd, including errors.
        try {
            if(failed_ || fd<0 || !bytes || bytes%16 || bytes/16>MaxTable ||
               active_ || !tranches_.empty() || new_table_)return reject();
            struct stat st{};
            if(fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_size!=bytes)return reject();
            // The protocol mandates PROT_READ/MAP_PRIVATE and an immutable
            // table from the trusted compositor. Do not retain the mapping/fd.
            Mapping map{mmap(nullptr,bytes,PROT_READ,MAP_PRIVATE,fd,0),bytes};
            if(map.ptr==MAP_FAILED)return reject();
            std::vector<Format> next;
            next.reserve(bytes/16);
            const auto* p=static_cast<const unsigned char*>(map.ptr);
            for(size_t i=0;i<bytes;i+=16){
                Format f{};
                std::memcpy(&f.fourcc,p+i,4);
                std::memcpy(&f.modifier,p+i+8,8);
                // Padding unused by protocol; do not require zero.
                next.push_back(f);
            }
            struct stat after{};
            if(fstat(fd,&after) || after.st_size!=st.st_size)return reject();
            new_table_=std::move(next);
            pending_=true;
            return true;
        }catch(...){return reject();}
    }
    bool main_device(const void* data,size_t bytes) noexcept {
        try {
            if(failed_ || main_ || active_ || !tranches_.empty())return reject();
            auto d=device(data,bytes);
            if(!d)return reject();
            main_=*d;
            pending_=true;
            return true;
        }catch(...){return reject();}
    }
    bool target_device(const void* data,size_t bytes) noexcept {
        try {
            if(failed_ || !main_ || active_ || effective_table().empty() ||
               tranches_.size()>=MaxTranches)return reject();
            auto d=device(data,bytes);
            if(!d)return reject();
            active_=Tranche{*d,0,{}};
            flags_seen_=false;
            return true;
        }catch(...){return reject();}
    }
    bool tranche_flags(uint32_t flags) noexcept {
        if(failed_ || !active_ || flags_seen_ || (flags&~1u))return reject();
        active_->flags=flags;
        flags_seen_=true;
        return true;
    }
    bool formats(const void* data,size_t bytes) noexcept {
        try {
            if(failed_ || !active_ || !flags_seen_ || !data || !bytes ||
               bytes%sizeof(uint16_t) || bytes/sizeof(uint16_t)>MaxPairs-seen_.size())
                return reject();
            const auto& table=effective_table();
            const auto* p=static_cast<const unsigned char*>(data);
            for(size_t off=0;off<bytes;off+=2){
                uint16_t index{};
                std::memcpy(&index,p+off,2);
                if(index>=table.size())return reject();
                auto f=table[index];
                // Duplicate format/modifier table entries are allowed, but
                // repeated pair within or across tranches of same advertised
                // target node and flags is a protocol violation.
                if(!seen_.emplace(active_->target,active_->flags,f.fourcc,f.modifier).second)
                    return reject();
                active_->formats.push_back(f);
            }
            return true;
        }catch(...){return reject();}
    }
    bool tranche_done() noexcept {
        try {
            if(failed_ || !active_ || !flags_seen_ || active_->formats.empty())return reject();
            tranches_.push_back(std::move(*active_));
            active_.reset();
            flags_seen_=false;
            return true;
        }catch(...){return reject();}
    }
    bool done() noexcept {
        try {
            if(failed_ || !pending_ || !main_ || active_ || tranches_.empty() ||
               effective_table().empty() || generation_==UINT64_MAX)return reject();
            // The resolver must separately establish at least one tranche
            // targeting the main physical DRM device; raw dev_t is only a
            // node identity, not proof primary/render nodes differ.
            current_=Snapshot{++generation_,*main_,std::move(tranches_)};
            if(new_table_)table_=std::move(*new_table_);
            new_table_.reset();
            main_.reset();
            tranches_.clear();
            seen_.clear();
            pending_=false;
            return true;
        }catch(...){return reject();}
    }
};
}

#endif
