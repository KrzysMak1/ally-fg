// Neutral JSON formatter for diagnostic DRM node evidence, no sysfs access.
#ifndef ALLYFG_DMABUF_FEEDBACK_JSON_HPP
#define ALLYFG_DMABUF_FEEDBACK_JSON_HPP
#include <sys/sysmacros.h>
#include <sys/types.h>
#include <optional>
#include <ostream>
#include <string>
#include <string_view>

namespace allyfg::dmabuf_feedback {
struct Device {
    std::string node;
    std::string physical;
};
inline void print_json_string(std::ostream& out,std::string_view value){
    static constexpr char hex[]="0123456789abcdef";
    out<<'"';
    for(unsigned char c:value){
        if(c=='"'||c=='\\')out<<'\\'<<static_cast<char>(c);
        else if(c<32||c>=127)out<<"\\u00"<<hex[c>>4]<<hex[c&15];
        else out<<static_cast<char>(c);
    }
    out<<'"';
}
inline void print_device_json(std::ostream& out,dev_t raw,const std::optional<Device>& dev){
    out<<"{\"major\":"<<major(raw)<<",\"minor\":"<<minor(raw)<<",\"resolved\":"<<(dev?"true":"false");
    if(dev){
        out<<",\"node\":";print_json_string(out,std::string_view(dev->node));
        out<<",\"physical_sysfs\":";print_json_string(out,std::string_view(dev->physical));
    }
    out<<"}";
}
}
#endif
