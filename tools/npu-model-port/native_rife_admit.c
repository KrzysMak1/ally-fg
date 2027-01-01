/* Native VitisAI-only admission diagnostic; no Run or frame transport. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <openssl/sha.h>
#include "onnxruntime_c_api.h"
#include "rife_vaiml.h"

#if ORT_API_VERSION != 25
#error "Use the reviewed upstream ORT v1.25.0 C headers"
#endif

typedef const OrtApiBase* (ORT_API_CALL *GetApiBaseFn)(void);
#ifdef ALLY_NATIVE_RIFE_STREAM_DIAGNOSTIC
int native_rife_stream(const OrtApi*,OrtSession*,const char*);
#endif
static const char ep[]="VitisAIExecutionProvider";
static const char pinned[]="dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24";
static int ok(const OrtApi *a,OrtStatus *s) {
    if (!s) return 1;
    a->ReleaseStatus(s);
    return 0;
}
#define CHECK(call) do { if (!ok(api,(call))) { phase=#call; goto done; } } while (0)

static int private_empty_dir(const char *path) {
    struct stat s;
    if (path[0]!='/' || lstat(path,&s) || !S_ISDIR(s.st_mode) ||
        s.st_uid!=getuid() || (s.st_mode&077)!=0) return 0;
    DIR *d=opendir(path);
    if (!d) return 0;
    struct dirent *entry;
    int good=1;
    errno=0;
    while ((entry=readdir(d))) {
        if (strcmp(entry->d_name,".") && strcmp(entry->d_name,"..")) {
            good=0; break;
        }
    }
    if (errno) good=0;
    if (closedir(d)) good=0;
    return good;
}

static int read_pinned(unsigned char **data,size_t *size) {
    unsigned char header[8], digest[SHA256_DIGEST_LENGTH];
    char hex[65];
    uint64_t len=0;
    if (fread(header,1,8,stdin)!=8) return 0;
    for (unsigned i=0;i<8;++i) len|=(uint64_t)header[i]<<(8*i);
    if (!len || len>(64u<<20)) return 0;
    *size=(size_t)len;
    *data=malloc(*size);
    if (!*data || fread(*data,1,*size,stdin)!=*size || !SHA256(*data,*size,digest)) return 0;
    for (unsigned i=0;i<SHA256_DIGEST_LENGTH;++i)
        snprintf(hex+2*i,3,"%02x",(unsigned)digest[i]);
    return !strcmp(hex,pinned);
}

static int abi(const OrtApi *api,const OrtSession *s,int output,size_t index,
               const char *want,int channels,OrtAllocator *allocator) {
    OrtTypeInfo *type=NULL;
    const OrtTensorTypeAndShapeInfo *tensor=NULL;
    ONNXTensorElementDataType dtype;
    size_t rank=0;
    int64_t dims[4];
    char *name=NULL;
    int good=0;
    if (!ok(api,output?api->SessionGetOutputName(s,index,allocator,&name):
                        api->SessionGetInputName(s,index,allocator,&name)) ||
        !name || strcmp(name,want)) goto done;
    if (!ok(api,output?api->SessionGetOutputTypeInfo(s,index,&type):
                        api->SessionGetInputTypeInfo(s,index,&type)) || !type) goto done;
    if (!ok(api,api->CastTypeInfoToTensorInfo(type,&tensor)) || !tensor ||
        !ok(api,api->GetTensorElementType(tensor,&dtype)) ||
        dtype!=ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT ||
        !ok(api,api->GetDimensionsCount(tensor,&rank)) || rank!=4 ||
        !ok(api,api->GetDimensions(tensor,dims,4))) goto done;
    good=dims[0]==1 && dims[1]==channels && dims[2]==256 && dims[3]==384;
done:
    if (type) api->ReleaseTypeInfo(type);
    if (name && !ok(api,api->AllocatorFree(allocator,name))) good=0;
    return good;
}

static int assigned(const OrtApi *api,const OrtSession *s) {
    const OrtEpAssignedSubgraph *const *groups=NULL;
    size_t count=0;
    if (!ok(api,api->Session_GetEpGraphAssignmentInfo(s,&groups,&count)) ||
        !groups || !count || count>4096) return 0;
    for (size_t i=0;i<count;++i) {
        const char *name=NULL;
        const OrtEpAssignedNode *const *nodes=NULL;
        size_t n=0;
        if (!groups[i] || !ok(api,api->EpAssignedSubgraph_GetEpName(groups[i],&name)) ||
            !name || strcmp(name,ep) ||
            !ok(api,api->EpAssignedSubgraph_GetNodes(groups[i],&nodes,&n)) ||
            !nodes || !n || n>4096) return 0;
        for (size_t j=0;j<n;++j) if (!nodes[j]) return 0;
    }
    return 1;
}

static int admit(const char *path,const char *cache,int streaming,int level) {
#ifndef ALLY_NATIVE_RIFE_STREAM_DIAGNOSTIC
    (void)streaming;
#endif
    char *resolved=NULL;
    void *lib=NULL,*symbol=NULL;
    Dl_info owner;
    struct stat s,owner_s;
    GetApiBaseFn get_base=NULL;
    const OrtApiBase *base=NULL;
    const OrtApi *api=NULL;
    OrtEnv *env=NULL;
    OrtSessionOptions *opts=NULL;
    OrtSession *session=NULL;
    OrtAllocator *allocator=NULL;
    unsigned char *model=NULL;
    size_t length=0,ni=0,no=0;
    char **providers=NULL;
    int count=0,owns=0,vitis=0,result=1;
    const char *phase="trusted library/private fresh cache";
    char config_path[4096]={0};
    const char *keys[]={"cache_dir","cache_key","enable_cache_file_io_in_mem","config_file"};
    const char *values[]={cache,"rife422_native","0",config_path};
    char response[8];
    if (geteuid()==0 || getuid()!=geteuid() || path[0]!='/' || !(resolved=realpath(path,NULL)) || stat(resolved,&s) ||
        !S_ISREG(s.st_mode) || !private_empty_dir(cache)) goto done;
    phase="environment";
    const char *report=getenv("XLNX_ONNX_EP_REPORT_FILE");
    const char *config=getenv("ORT_LOAD_CONFIG_FROM_MODEL");
    if ((report && strcmp(report,"vitisai_ep_report.json")) ||
        (config && strcmp(config,"0")) ||
        setenv("XLNX_ONNX_EP_REPORT_FILE","vitisai_ep_report.json",1) ||
        setenv("ORT_LOAD_CONFIG_FROM_MODEL","0",1)) goto done;
    phase="OrtGetApiBase";
    lib=dlopen(resolved,RTLD_NOW|RTLD_LOCAL);
    if (!lib) goto done;
    symbol=dlsym(lib,"OrtGetApiBase");
    if (!symbol || !dladdr(symbol,&owner) || !owner.dli_fname ||
        stat(owner.dli_fname,&owner_s) || s.st_dev!=owner_s.st_dev || s.st_ino!=owner_s.st_ino) goto done;
    _Static_assert(sizeof(get_base)==sizeof(symbol),"POSIX function pointer size");
    memcpy(&get_base,&symbol,sizeof(get_base));
    base=get_base();
    if (!base || !base->GetApi || !(api=base->GetApi(25))) goto done;
    phase="required native API";
    if (!api->ReleaseStatus || !api->GetAvailableProviders || !api->ReleaseAvailableProviders ||
        !api->SessionOptionsAppendExecutionProvider_VitisAI || !api->Session_GetEpGraphAssignmentInfo ||
        !api->EpAssignedSubgraph_GetEpName || !api->EpAssignedSubgraph_GetNodes ||
        !api->CreateSessionOptions || !api->DisableProfiling || !api->AddSessionConfigEntry ||
        !api->CreateEnv || !api->CreateSessionFromArray || !api->SessionGetInputCount ||
        !api->SessionGetOutputCount || !api->GetAllocatorWithDefaultOptions ||
        !api->SessionGetInputName || !api->SessionGetOutputName || !api->SessionGetInputTypeInfo ||
        !api->SessionGetOutputTypeInfo || !api->CastTypeInfoToTensorInfo ||
        !api->GetTensorElementType || !api->GetDimensionsCount || !api->GetDimensions ||
        !api->ReleaseTypeInfo || !api->AllocatorFree || !api->ReleaseSession ||
        !api->ReleaseSessionOptions || !api->ReleaseEnv) goto done;
    CHECK(api->GetAvailableProviders(&providers,&count));
    phase="VitisAI provider unavailable or ambiguous";
    if (!providers || count<=0 || count>128) goto done;
    owns=1;
    for (int i=0;i<count;++i) {
        if (!providers[i]) goto done;
        if (!strcmp(providers[i],ep)) ++vitis;
    }
    if (vitis!=1) goto done;

    /* Only the actual AMD provider is appended. No generic fallback.
       READY is emitted after the VitisAI attachment succeeds, so no pinned
       model bytes need be sent when the provider is absent or unusable. */
    CHECK(api->CreateSessionOptions(&opts));
    CHECK(api->DisableProfiling(opts));
    CHECK(api->AddSessionConfigEntry(opts,"session.disable_cpu_ep_fallback","1"));
    CHECK(api->AddSessionConfigEntry(opts,"session.record_ep_graph_assignment_info","1"));
    phase="fresh VAIML BF16 profile";
    if (level && !rife_config(cache,level,config_path,sizeof(config_path))) goto done;
    CHECK(api->SessionOptionsAppendExecutionProvider_VitisAI(opts,keys,values,level ? 4 : 3));
    if (level) printf("VAIML%d\n",level);
    puts("READY"); fflush(stdout);
    phase="pinned model transport";
    if (!read_pinned(&model,&length)) goto done;
    CHECK(api->CreateEnv(ORT_LOGGING_LEVEL_WARNING,"allyfg-native-admission",&env));
    CHECK(api->CreateSessionFromArray(env,model,length,opts,&session));
    CHECK(api->SessionGetInputCount(session,&ni));
    CHECK(api->SessionGetOutputCount(session,&no));
    CHECK(api->GetAllocatorWithDefaultOptions(&allocator));
    phase="fixed RIFE ABI";
    if (ni!=2 || no!=2 || !allocator ||
        !abi(api,session,0,0,"a",3,allocator) || !abi(api,session,0,1,"b",3,allocator) ||
        !abi(api,session,1,0,"flow",4,allocator) || !abi(api,session,1,1,"mask",1,allocator))
        goto done;
    phase="all-VitisAI graph assignment";
    if (!assigned(api,session)) goto done;
    puts("ADMITTED"); fflush(stdout);
    /* Parent validates the fresh compiler report while the session is alive.
       This admission-only prototype never accepts frame input or calls Run. */
#ifdef ALLY_NATIVE_RIFE_STREAM_DIAGNOSTIC
    if (streaming) {
        phase="bounded native stream";
        if (!native_rife_stream(api,session,cache)) goto done;
    } else
#endif
    {
        phase="parent compiler evidence";
        if (!fgets(response,sizeof(response),stdin) || strcmp(response,"stop\n") || fgetc(stdin)!=EOF)
            goto done;
    }
    result=0;
done:
    if (api) {
        if (session) api->ReleaseSession(session);
        if (opts) api->ReleaseSessionOptions(opts);
        if (env) api->ReleaseEnv(env);
        if (owns && !ok(api,api->ReleaseAvailableProviders(providers,count))) result=1;
    }
    free(model);
    if (lib && dlclose(lib)) result=1;
    free(resolved);
    if (result) fprintf(stderr,"HOLD: %s\n",phase);
    else { puts("DONE"); fflush(stdout); }
    return result;
}

int main(int argc,char **argv) {
    int level=argc==5 ? rife_level(argv[4]) : 0;
    if (level<0) return 2;
    if ((argc==4 || argc==5) && !strcmp(argv[1],"--admit-trusted-vitisai-only"))
        return admit(argv[2],argv[3],0,level);
#ifdef ALLY_NATIVE_RIFE_STREAM_DIAGNOSTIC
    if ((argc==4 || argc==5) && !strcmp(argv[1],"--stream-trusted-vitisai-only"))
        return admit(argv[2],argv[3],1,level);
#endif
    fputs("Usage: native_rife_admit --admit-trusted-vitisai-only /absolute/runtime.so /private/cache [--vaiml-level=1|2|3]\n",stderr);
    return 2;
}
