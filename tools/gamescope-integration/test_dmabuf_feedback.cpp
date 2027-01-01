// Neutral memfd/state-machine tests; no compositor or DRM device opened.
#include "dmabuf_feedback.hpp"
#include "dmabuf_feedback_json.hpp"
#include <sstream>
#include <cassert>
#include <cerrno>
#include <fcntl.h>
#include <linux/memfd.h>
#include <sys/syscall.h>

using namespace allyfg::dmabuf_feedback;
static int table_fd(const std::vector<Format>& formats){
    int fd=static_cast<int>(syscall(SYS_memfd_create,"allyfg-neutral-table",MFD_CLOEXEC));
    assert(fd>=0);
    for(auto f:formats){
        unsigned char record[16]{};
        std::memcpy(record,&f.fourcc,4);
        std::memset(record+4,0xab,4); // unused padding must not be interpreted
        std::memcpy(record+8,&f.modifier,8);
        assert(write(fd,record,sizeof(record))==static_cast<ssize_t>(sizeof(record)));
    }
    return fd;
}
static void closed(int fd){errno=0;assert(fcntl(fd,F_GETFD)<0&&errno==EBADF);}
static constexpr uint32_t ARGB=0x34325241u;
static constexpr uint64_t MOD=UINT64_C(0x0203040506070809);
static const dev_t render=makedev(226,128),card=makedev(226,0);
static bool begin(Parser& p,const std::vector<Format>& f={{ARGB,0},{ARGB,MOD}}){
    int fd=table_fd(f);
    bool ok=p.format_table(fd,static_cast<uint32_t>(f.size()*16));
    closed(fd);
    return ok&&p.main_device(&render,sizeof(render));
}
static void tranche(Parser& p,dev_t target_dev,uint32_t flags,uint16_t index){
    assert(p.target_device(&target_dev,sizeof(target_dev)));
    assert(p.tranche_flags(flags));
    assert(p.formats(&index,sizeof(index)));
    assert(p.tranche_done());
}
int main(){
    {
        std::ostringstream json;
        print_device_json(json,render,Device{"renderD128","/sys/devices/mock\"node"});
        assert(json.str()==R"({"major":226,"minor":128,"resolved":true,"node":"renderD128","physical_sysfs":"/sys/devices/mock\"node"})");
        std::ostringstream unresolved;
        print_device_json(unresolved,card,std::nullopt);
        assert(unresolved.str()==R"({"major":226,"minor":0,"resolved":false})");
    }
    {
        Parser p;
        assert(begin(p,{{ARGB,0},{ARGB,MOD},{ARGB,0}})); // duplicate table values allowed
        assert(!p.current());
        assert(p.target_device(&card,sizeof(card)));
        assert(p.tranche_flags(1));
        uint16_t indices[]={0,1};
        // Actual multiple formats events per tranche, native-endian u16.
        assert(p.formats(indices,2));
        unsigned char unaligned[3]{};
        std::memcpy(unaligned+1,indices+1,2);
        assert(p.formats(unaligned+1,2));
        assert(p.tranche_done());
        tranche(p,render,0,2);
        assert(p.done());
        auto* snap=p.current();
        assert(snap&&snap->generation==1&&snap->main==render&&snap->tranches.size()==2);
        assert(snap->tranches[0].target==card&&snap->tranches[0].flags==1);
        assert((snap->tranches[0].formats[1]==Format{ARGB,MOD}));
        // Resend main/tranches with unchanged table; old snapshot unavailable.
        assert(p.main_device(&render,sizeof(render)));
        assert(!p.current());
        tranche(p,render,0,1);
        assert(p.done());
        assert(p.current()->generation==2&&p.current()->tranches[0].formats[0].modifier==MOD);
        // A malformed subsequent update invalidates the previously valid snapshot.
        assert(p.main_device(&render,sizeof(render)));
        assert(!p.done()&&p.failed()&&!p.current());
    }
    {
        Parser p; assert(begin(p,{{ARGB,0},{ARGB,0}}));
        assert(p.target_device(&render,sizeof(render)));assert(p.tranche_flags(0));
        uint16_t indices[]={0,1};
        assert(!p.formats(indices,sizeof(indices))&&p.failed()); // duplicate pair
    }
    {
        Parser p; assert(begin(p));
        tranche(p,render,0,0);
        assert(p.target_device(&render,sizeof(render)));assert(p.tranche_flags(0));
        uint16_t index=0;
        assert(!p.formats(&index,2)); // duplicate across same target+flags
    }
    {
        Parser p; assert(begin(p));
        assert(p.target_device(&render,sizeof(render)));assert(!p.tranche_flags(2));
    }
    {
        Parser p; assert(begin(p));
        assert(p.target_device(&render,sizeof(render)));assert(p.tranche_flags(0));
        uint16_t index=2;assert(!p.formats(&index,2));
    }
    {
        Parser p; assert(begin(p));
        assert(p.target_device(&render,sizeof(render)));assert(p.tranche_flags(0));
        unsigned char byte=0;assert(!p.formats(&byte,1));
    }
    {
        Parser p; assert(begin(p));
        assert(p.target_device(&render,sizeof(render)));
        uint16_t index=0;assert(!p.formats(&index,2)); // flags required first
    }
    {
        Parser p; assert(begin(p));
        assert(p.target_device(&render,sizeof(render)));assert(p.tranche_flags(0));
        assert(!p.tranche_done()); // missing formats
    }
    {
        Parser p; assert(begin(p));
        tranche(p,render,0,0);
        int fd=table_fd({{ARGB,0}});assert(!p.format_table(fd,16));closed(fd);
    }
    {
        Parser p; int fd=table_fd({{ARGB,0}});assert(!p.format_table(fd,15));closed(fd);
    }
    {
        Parser p; int fd=table_fd({{ARGB,0}});assert(!p.format_table(fd,32));closed(fd);
    }
    {
        Parser p; int fd=table_fd({{ARGB,0}});assert(!p.format_table(fd,16*65537u));closed(fd);
    }
    {
        Parser p; int fds[2];assert(pipe(fds)==0);
        assert(!p.format_table(fds[0],16));closed(fds[0]);close(fds[1]);
    }
    {
        Parser p; assert(!p.main_device(&render,sizeof(render)-1));assert(p.failed());
    }
    {
        Parser p; dev_t invalid=0;assert(!p.main_device(&invalid,sizeof(invalid)));
    }
    {
        Parser p; assert(p.main_device(&render,sizeof(render)));
        assert(!p.target_device(&render,sizeof(render))); // no format table
    }
    {
        Parser p; assert(begin(p));assert(!p.main_device(&render,sizeof(render)));
    }
    return 0;
}
