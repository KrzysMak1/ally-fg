// Explicit connected Wayland FD only; collects default linux-dmabuf v4 feedback.
#include "dmabuf_feedback.hpp"
#include <wayland-client.h>
#include "linux-dmabuf-v1-client-protocol.h"
#include <sys/socket.h>
#include <fcntl.h>
#include <poll.h>
#include <cerrno>
#include <charconv>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>
#include <string_view>

using namespace allyfg::dmabuf_feedback;
namespace fs=std::filesystem;
struct Device {
    std::string node;
    std::string physical;
};
static bool node_name(std::string_view name){
    if(name.starts_with("card"))name.remove_prefix(4);
    else if(name.starts_with("renderD"))name.remove_prefix(7);
    else return false;
    if(name.empty())return false;
    for(char c:name)if(c<'0'||c>'9')return false;
    return true;
}
static std::optional<Device> resolve_device(dev_t dev){
    std::error_code ec;
    std::string id=std::to_string(major(dev))+":"+std::to_string(minor(dev));
    fs::path node=fs::canonical(fs::path("/sys/dev/char")/id,ec);
    if(ec)return {};
    std::string name=node.filename().string();
    if(!node_name(name))return {};
    fs::path drm=fs::canonical(fs::path("/sys/class/drm")/name,ec);
    if(ec||drm!=node)return {};
    // Bind advertised dev_t to exact actual character node and sysfs dev file.
    struct stat st{};
    if(lstat((fs::path("/dev/dri")/name).c_str(),&st) || !S_ISCHR(st.st_mode) || st.st_rdev!=dev)return {};
    std::ifstream input(node/"dev",std::ios::binary);
    char text[64]{};
    input.read(text,sizeof(text));
    if(input.bad() || std::string(text,static_cast<size_t>(input.gcount()))!=id+"\n")return {};
    fs::path physical=fs::canonical(node/"device",ec);
    if(ec||physical.empty()||!physical.string().starts_with("/sys/devices/"))return {};
    return Device{name,physical.string()};
}
static void quoted(std::string_view value){
    static constexpr char hex[]="0123456789abcdef";
    std::cout<<'"';
    for(unsigned char c:value){
        if(c=='"'||c=='\\')std::cout<<'\\'<<static_cast<char>(c);
        else if(c<32||c>=127)std::cout<<"\\u00"<<hex[c>>4]<<hex[c&15];
        else std::cout<<static_cast<char>(c);
    }
    std::cout<<'"';
}
static void print_device(dev_t raw,const std::optional<Device>& dev){
    std::cout<<"{\"major\":"<<major(raw)<<",\"minor\":"<<minor(raw)<<",\"resolved\":"<<(dev?"true":"false");
    if(dev){
        std::cout<<",\"node\":";quoted(dev->node);
        std::cout<<",\"physical_sysfs\":";quoted(dev->physical);
    }
    std::cout<<"}";
}
struct Client{
    Parser parser;
    wl_display* display=nullptr;
    wl_registry* registry=nullptr;
    wl_callback* sync=nullptr;
    zwp_linux_dmabuf_v1* dmabuf=nullptr;
    zwp_linux_dmabuf_feedback_v1* feedback=nullptr;
    uint32_t global_name=0;
    bool registry_done=false;
    ~Client(){
        if(feedback)zwp_linux_dmabuf_feedback_v1_destroy(feedback);
        if(dmabuf)zwp_linux_dmabuf_v1_destroy(dmabuf);
        if(sync)wl_callback_destroy(sync);
        if(registry)wl_registry_destroy(registry);
        if(display)wl_display_disconnect(display);
    }
};
static void done(void* d,zwp_linux_dmabuf_feedback_v1*){static_cast<Client*>(d)->parser.done();}
static void table(void* d,zwp_linux_dmabuf_feedback_v1*,int32_t fd,uint32_t bytes){
    static_cast<Client*>(d)->parser.format_table(fd,bytes);
}
static void main_dev(void* d,zwp_linux_dmabuf_feedback_v1*,wl_array* a){
    static_cast<Client*>(d)->parser.main_device(a?a->data:nullptr,a?a->size:0);
}
static void target(void* d,zwp_linux_dmabuf_feedback_v1*,wl_array* a){
    static_cast<Client*>(d)->parser.target_device(a?a->data:nullptr,a?a->size:0);
}
static void tranche_done(void* d,zwp_linux_dmabuf_feedback_v1*){static_cast<Client*>(d)->parser.tranche_done();}
static void formats(void* d,zwp_linux_dmabuf_feedback_v1*,wl_array* a){
    static_cast<Client*>(d)->parser.formats(a?a->data:nullptr,a?a->size:0);
}
static void flags(void* d,zwp_linux_dmabuf_feedback_v1*,uint32_t f){static_cast<Client*>(d)->parser.tranche_flags(f);}
static constexpr zwp_linux_dmabuf_feedback_v1_listener feedback_listener{
    done,table,main_dev,tranche_done,target,formats,flags
};
// Legacy format/modifier events should not be sent to a v4-bound client.
static void legacy_format(void* d,zwp_linux_dmabuf_v1*,uint32_t){static_cast<Client*>(d)->parser.reject();}
static void legacy_modifier(void* d,zwp_linux_dmabuf_v1*,uint32_t,uint32_t,uint32_t){static_cast<Client*>(d)->parser.reject();}
static constexpr zwp_linux_dmabuf_v1_listener dmabuf_listener{legacy_format,legacy_modifier};

static void global(void* data,wl_registry* registry,uint32_t name,const char* iface,uint32_t version){
    auto& c=*static_cast<Client*>(data);
    if(!iface || std::strcmp(iface,zwp_linux_dmabuf_v1_interface.name)!=0 || version<4)return;
    if(c.dmabuf){c.parser.reject();return;}
    c.global_name=name;
    c.dmabuf=static_cast<zwp_linux_dmabuf_v1*>(wl_registry_bind(registry,name,&zwp_linux_dmabuf_v1_interface,4));
    if(!c.dmabuf || zwp_linux_dmabuf_v1_add_listener(c.dmabuf,&dmabuf_listener,&c)){
        c.parser.reject();return;
    }
    c.feedback=zwp_linux_dmabuf_v1_get_default_feedback(c.dmabuf);
    if(!c.feedback || zwp_linux_dmabuf_feedback_v1_add_listener(c.feedback,&feedback_listener,&c))
        c.parser.reject();
}
static void removed(void* data,wl_registry*,uint32_t name){
    auto& c=*static_cast<Client*>(data);
    if(c.dmabuf&&c.global_name==name)c.parser.reject();
}
static constexpr wl_registry_listener registry_listener{global,removed};
static void synced(void* data,wl_callback* callback,uint32_t){
    auto& c=*static_cast<Client*>(data);
    wl_callback_destroy(callback);
    c.sync=nullptr;
    c.registry_done=true;
}
static constexpr wl_callback_listener sync_listener{synced};

static bool collect(Client& c){
    c.registry=wl_display_get_registry(c.display);
    if(!c.registry||wl_registry_add_listener(c.registry,&registry_listener,&c))return false;
    c.sync=wl_display_sync(c.display);
    if(!c.sync||wl_callback_add_listener(c.sync,&sync_listener,&c))return false;
    using Clock=std::chrono::steady_clock;
    const auto deadline=Clock::now()+std::chrono::seconds(5);
    while(Clock::now()<deadline){
        if(wl_display_dispatch_pending(c.display)<0||c.parser.failed())return false;
        if(c.registry_done && !c.feedback)return false;
        if(c.registry_done && c.parser.current())return true;
        if(wl_display_prepare_read(c.display)!=0)continue;
        int flushed=wl_display_flush(c.display);
        if(flushed<0 && errno!=EAGAIN){wl_display_cancel_read(c.display);return false;}
        auto ms=std::chrono::duration_cast<std::chrono::milliseconds>(deadline-Clock::now()).count();
        if(ms<=0){wl_display_cancel_read(c.display);return false;}
        pollfd p{wl_display_get_fd(c.display),static_cast<short>(POLLIN|(flushed<0?POLLOUT:0)),0};
        int ready=poll(&p,1,static_cast<int>(ms));
        if(ready<0 && errno==EINTR){wl_display_cancel_read(c.display);continue;}
        if(ready<=0 || (p.revents&(POLLERR|POLLHUP|POLLNVAL))){
            wl_display_cancel_read(c.display);return false;
        }
        if(p.revents&POLLIN){
            if(wl_display_read_events(c.display)<0)return false;
        }else wl_display_cancel_read(c.display);
    }
    return false;
}

int main(int argc,char** argv){
    if(argc!=3||std::string_view(argv[1])!="--collect-trusted-wayland-fd"){
        std::cerr<<"Usage: dmabuf_feedback_probe --collect-trusted-wayland-fd CONNECTED_FD\n";
        return 2;
    }
    int fd=-1;
    auto end=argv[2]+std::strlen(argv[2]);
    auto parsed=std::from_chars(argv[2],end,fd);
    sockaddr_storage peer{};
    socklen_t len=sizeof(peer);
    int socket_type=0;
    socklen_t type_size=sizeof(socket_type);
    if(parsed.ec!=std::errc{}||parsed.ptr!=end||fd<3 ||
       getsockopt(fd,SOL_SOCKET,SO_TYPE,&socket_type,&type_size)||socket_type!=SOCK_STREAM ||
       getpeername(fd,reinterpret_cast<sockaddr*>(&peer),&len)||peer.ss_family!=AF_UNIX){
        std::cerr<<"HOLD: explicit connected Wayland Unix stream fd required\n";return 1;
    }
    struct stat socket_stat{};
    if(fstat(fd,&socket_stat)){std::cerr<<"HOLD: fd identity\n";return 1;}
    for(int standard=0;standard<3;++standard){
        struct stat other{};
        if(!fstat(standard,&other)&&socket_stat.st_dev==other.st_dev&&socket_stat.st_ino==other.st_ino){
            std::cerr<<"HOLD: standard stream alias\n";return 1;
        }
    }
    // Ownership is transferred only after validation; libwayland closes even
    // when connect_to_fd fails. Never discover/open a live compositor socket.
    if(fcntl(fd,F_SETFD,FD_CLOEXEC)<0){std::cerr<<"HOLD: fd flags\n";return 1;}
    try{
        Client c;
        c.display=wl_display_connect_to_fd(fd);
        if(!c.display||!collect(c)){
            std::cerr<<"HOLD: complete v4 default feedback not collected\n";return 1;
        }
        const auto* snapshot=c.parser.current();
        auto main=resolve_device(snapshot->main);
        std::vector<std::optional<Device>> targets;
        bool all=main.has_value(),same=false;
        std::set<std::tuple<std::string,uint32_t,uint32_t,uint64_t>> physical_pairs;
        for(const auto& tranche:snapshot->tranches){
            auto device=resolve_device(tranche.target);
            all&=device.has_value();
            if(main&&device&&main->physical==device->physical)same=true;
            if(device){
                for(const auto& format:tranche.formats){
                    if(!physical_pairs.emplace(device->physical,tranche.flags,format.fourcc,format.modifier).second){
                        std::cerr<<"HOLD: duplicate physical target format/modifier\n";return 1;
                    }
                }
            }
            targets.push_back(std::move(device));
        }
        // Raw dev_t equality is not used as physical device evidence.
        bool verified=all&&same;
        std::cout<<"{\"protocol_version\":4,\"scope\":\"default_feedback\",\"generation\":"
                 <<snapshot->generation<<",\"main_device\":";
        print_device(snapshot->main,main);
        std::cout<<",\"tranches\":[";
        for(size_t i=0;i<snapshot->tranches.size();++i){
            if(i)std::cout<<",";
            const auto& t=snapshot->tranches[i];
            std::cout<<"{\"target\":";print_device(t.target,targets[i]);
            std::cout<<",\"flags\":"<<t.flags<<",\"formats\":[";
            for(size_t j=0;j<t.formats.size();++j){
                if(j)std::cout<<",";
                std::cout<<"{\"fourcc\":\"0x"<<std::hex<<t.formats[j].fourcc
                         <<"\",\"modifier\":\"0x"<<t.formats[j].modifier<<"\"}"<<std::dec;
            }
            std::cout<<"]}";
        }
        std::cout<<"],\"feedback_collected\":true,\"device_identity_verified\":"
                 <<(verified?"true":"false")<<",\"allocator_qualified\":false,\"import_verified\":false}\n";
        return verified?0:1;
    }catch(...){
        std::cerr<<"HOLD: feedback diagnostic failed\n";return 1;
    }
}
