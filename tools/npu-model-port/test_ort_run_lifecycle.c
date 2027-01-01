/* Test-only generic CPU synthetic ORT run-profiling lifecycle fixture.
 * No trained model, frame input, AMD runtime or production fallback. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include "onnxruntime_c_api.h"

#if ORT_API_VERSION != 25
#error "Use exact upstream ORT v1.25.0 C headers"
#endif

typedef const OrtApiBase* (ORT_API_CALL *GetApiBaseFn)(void);

/* ONNX IR8 opset17, one Add(x,b)->y, each float32[1,4], no weights.
   SHA256 77201db175478291d0504b39a1ba263dfbeda742636552cddedf277125fbd62e */
static const unsigned char synthetic_model[] = {
    0x08,0x08,0x12,0x10,0x61,0x6c,0x6c,0x79,0x66,0x67,0x2d,0x74,0x65,0x73,0x74,0x2d,
    0x6f,0x6e,0x6c,0x79,0x3a,0x78,0x0a,0x1c,0x0a,0x01,0x78,0x0a,0x01,0x62,0x12,0x01,
    0x79,0x1a,0x0c,0x53,0x79,0x6e,0x74,0x68,0x65,0x74,0x69,0x63,0x41,0x64,0x64,0x22,
    0x03,0x41,0x64,0x64,0x12,0x19,0x73,0x79,0x6e,0x74,0x68,0x65,0x74,0x69,0x63,0x5f,
    0x70,0x72,0x6f,0x66,0x69,0x6c,0x65,0x5f,0x66,0x69,0x78,0x74,0x75,0x72,0x65,0x5a,
    0x13,0x0a,0x01,0x78,0x12,0x0e,0x0a,0x0c,0x08,0x01,0x12,0x08,0x0a,0x02,0x08,0x01,
    0x0a,0x02,0x08,0x04,0x5a,0x13,0x0a,0x01,0x62,0x12,0x0e,0x0a,0x0c,0x08,0x01,0x12,
    0x08,0x0a,0x02,0x08,0x01,0x0a,0x02,0x08,0x04,0x62,0x13,0x0a,0x01,0x79,0x12,0x0e,
    0x0a,0x0c,0x08,0x01,0x12,0x08,0x0a,0x02,0x08,0x01,0x0a,0x02,0x08,0x04,0x42,0x04,
    0x0a,0x00,0x10,0x11
};

static int ok(const OrtApi *api, OrtStatus *status)
{
    if (!status) return 1;
    api->ReleaseStatus(status);
    return 0;
}
#define CHECK(call) do { if (!ok(api, (call))) { phase = #call; goto done; } } while (0)

static int test(const char *libpath, const char *profiledir)
{
    void *lib = NULL, *symbol = NULL;
    GetApiBaseFn get_base = NULL;
    const OrtApiBase *base = NULL;
    const OrtApi *api = NULL;
    char *resolved = NULL;
    struct stat st, owner_st, dir_st;
    Dl_info owner;
    OrtEnv *env = NULL;
    OrtSessionOptions *options = NULL;
    OrtSession *session = NULL;
    OrtRunOptions *run = NULL;
    OrtMemoryInfo *memory = NULL;
    OrtValue *x = NULL, *b = NULL, *y = NULL;
    char **providers = NULL;
    int count = 0, owns_providers = 0, cpu = 0, result = 1;
    const char *phase = "trusted generic library and private profile directory";
    float xv[4]={1.0f,-2.0f,3.0f,4.0f}, bv[4]={2.0f,4.0f,-3.0f,1.0f}, yv[4]={0};
    int64_t dims[2]={1,4};
    const char *input_names[2]={"x","b"}, *output_names[1]={"y"};
    const OrtValue *inputs[2];
    OrtValue *outputs[1];
    if (libpath[0]!='/' || profiledir[0]!='/' ||
        !(resolved=realpath(libpath,NULL)) || stat(resolved,&st) || !S_ISREG(st.st_mode) ||
        stat(profiledir,&dir_st) || !S_ISDIR(dir_st.st_mode))
        goto done;
    lib=dlopen(resolved,RTLD_NOW|RTLD_LOCAL);
    phase="OrtGetApiBase";
    if (!lib) goto done;
    symbol=dlsym(lib,"OrtGetApiBase");
    if (!symbol || !dladdr(symbol,&owner) || !owner.dli_fname ||
        stat(owner.dli_fname,&owner_st) || st.st_dev!=owner_st.st_dev || st.st_ino!=owner_st.st_ino)
        goto done;
    _Static_assert(sizeof(get_base)==sizeof(symbol),"POSIX function pointer size");
    memcpy(&get_base,&symbol,sizeof(get_base));
    base=get_base();
    if (!base || !base->GetApi || !(api=base->GetApi(25))) goto done;

    /* Only neutral generic reference libraries with CPU (and optional Azure)
       are allowed. Never admit a vendor/VitisAI provider to this fixture. */
    CHECK(api->GetAvailableProviders(&providers,&count));
    phase="generic CPU-only reference provider inventory";
    if (!providers || count<=0 || count>128) goto done;
    owns_providers=1;
    for (int i=0;i<count;++i) {
        if (!providers[i]) goto done;
        if (!strcmp(providers[i],"CPUExecutionProvider")) ++cpu;
        else if (strcmp(providers[i],"AzureExecutionProvider")) goto done;
    }
    if (cpu!=1) goto done;

    CHECK(api->CreateEnv(ORT_LOGGING_LEVEL_WARNING,"allyfg-test-only",&env));
    CHECK(api->CreateSessionOptions(&options));
    CHECK(api->DisableProfiling(options)); /* Session-level profiling OFF. */
    CHECK(api->SetSessionGraphOptimizationLevel(options,ORT_DISABLE_ALL));
    CHECK(api->SetIntraOpNumThreads(options,1));
    CHECK(api->CreateSessionFromArray(env,synthetic_model,sizeof(synthetic_model),options,&session));
    CHECK(api->CreateCpuMemoryInfo(OrtArenaAllocator,OrtMemTypeDefault,&memory));
    CHECK(api->CreateTensorWithDataAsOrtValue(memory,xv,sizeof(xv),dims,2,ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT,&x));
    CHECK(api->CreateTensorWithDataAsOrtValue(memory,bv,sizeof(bv),dims,2,ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT,&b));
    CHECK(api->CreateTensorWithDataAsOrtValue(memory,yv,sizeof(yv),dims,2,ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT,&y));
    inputs[0]=x; inputs[1]=b; outputs[0]=y;

    for (int i=1;i<=2;++i) {
        char prefix[4096], response[8];
        phase="profile prefix";
        int n=snprintf(prefix,sizeof(prefix),"%s/run%d",profiledir,i);
        if (n<0 || (size_t)n>=sizeof(prefix)) goto done;
        xv[0]=(float)i;
        for (size_t j=0;j<4;++j) yv[j]=0.0f;
        CHECK(api->CreateRunOptions(&run));
        CHECK(api->RunOptionsEnableProfiling(run,prefix));
        CHECK(api->Run(session,run,input_names,inputs,2,output_names,1,outputs));
        phase="synthetic output";
        if (outputs[0]!=y || yv[0]!=xv[0]+bv[0] || yv[1]!=2.0f || yv[2]!=0.0f || yv[3]!=5.0f)
            goto done;
        /* Parent verifies a complete trace NOW, while session and run options
           remain alive; no EndProfiling/session teardown has happened. */
        printf("RUN %d\n",i);
        fflush(stdout);
        phase="parent profile validation";
        if (!fgets(response,sizeof(response),stdin) || strcmp(response,"ok\n")) goto done;
        CHECK(api->RunOptionsDisableProfiling(run));
        api->ReleaseRunOptions(run); run=NULL;
    }
    puts("DONE");
    fflush(stdout);
    result=0;
done:
    if (api) {
        if (run) api->ReleaseRunOptions(run);
        if (y) api->ReleaseValue(y);
        if (b) api->ReleaseValue(b);
        if (x) api->ReleaseValue(x);
        if (memory) api->ReleaseMemoryInfo(memory);
        if (session) api->ReleaseSession(session);
        if (options) api->ReleaseSessionOptions(options);
        if (env) api->ReleaseEnv(env);
        if (owns_providers) {
            if (!ok(api,api->ReleaseAvailableProviders(providers,count))) result=1;
        }
    }
    if (lib && dlclose(lib)) result=1;
    free(resolved);
    if (result) fprintf(stderr,"HOLD: %s\n",phase);
    return result;
}

int main(int argc,char **argv)
{
    if (argc!=4 || strcmp(argv[1],"--test-trusted-generic-cpu-reference")) {
        fputs("Usage: fixture --test-trusted-generic-cpu-reference /absolute/libonnxruntime.so /private/profiledir\n",stderr);
        return 2;
    }
    return test(argv[2],argv[3]);
}
