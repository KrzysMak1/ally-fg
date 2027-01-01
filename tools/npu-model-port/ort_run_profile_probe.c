/* Trusted-library diagnostic only. No OrtSession/model/inference. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include "onnxruntime_c_api.h"

#if ORT_API_VERSION != 25
#error "Build against the reviewed official ORT v1.25.0 C API header"
#endif

typedef const OrtApiBase* (ORT_API_CALL *GetApiBaseFn)(void);

static int version_ok(const char *s)
{
    size_t i;
    if (!s || !s[0]) return 0;
    for (i = 0; i < 128 && s[i]; ++i) {
        char c = s[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') ||
              (c >= 'A' && c <= 'Z') || c == '.' || c == '-' ||
              c == '_' || c == '+')) return 0;
    }
    return i > 0 && i < 128;
}

static int ok(const OrtApi *api, OrtStatus *status)
{
    if (!status) return 1;
    api->ReleaseStatus(status);
    return 0;
}

static int probe(const char *path)
{
    struct stat st, symbol_st;
    Dl_info owner;
    char *resolved = NULL;
    void *lib = NULL;
    void *symbol = NULL;
    GetApiBaseFn get_base = NULL;
    const OrtApiBase *base = NULL;
    const OrtApi *api = NULL;
    const char *version = NULL;
    OrtRunOptions *run = NULL;
    char **providers = NULL;
    int count = 0, vitis = 0, result = 1, owns_providers = 0;
    const char *phase = "trusted library path";

    if (path[0] != '/' || !(resolved = realpath(path, NULL)) ||
        stat(resolved, &st) || !S_ISREG(st.st_mode))
        goto done;
    phase = "load trusted runtime";
    lib = dlopen(resolved, RTLD_NOW | RTLD_LOCAL);
    if (!lib) goto done;
    phase = "OrtGetApiBase";
    symbol = dlsym(lib, "OrtGetApiBase");
    if (!symbol || !dladdr(symbol, &owner) || !owner.dli_fname ||
        stat(owner.dli_fname, &symbol_st) || st.st_dev != symbol_st.st_dev ||
        st.st_ino != symbol_st.st_ino) goto done;
    /* POSIX dlsym conversion; use the actual declared function signature. */
    _Static_assert(sizeof(get_base) == sizeof(symbol), "POSIX function pointer size");
    memcpy(&get_base, &symbol, sizeof(get_base));
    base = get_base();
    if (!base || !base->GetApi || !base->GetVersionString) goto done;
    version = base->GetVersionString();
    if (!version_ok(version)) goto done;
    printf("ort_version=%s\n", version);

    phase = "GetApi(25)";
    api = base->GetApi(25);
    if (!api) goto done;
    if (!api->ReleaseStatus || !api->CreateRunOptions || !api->ReleaseRunOptions ||
        !api->RunOptionsEnableProfiling || !api->RunOptionsDisableProfiling ||
        !api->GetAvailableProviders || !api->ReleaseAvailableProviders)
        goto done;
    puts("ort_c_api_25_available=true");

    /* This only modifies an unattached options object; no session is created.
       A profile file is not generated without Run. */
    phase = "run-options profiling API";
    if (!ok(api, api->CreateRunOptions(&run)) || !run) goto done;
    if (!ok(api, api->RunOptionsEnableProfiling(run, "allyfg-diagnostic-no-run"))) goto done;
    if (!ok(api, api->RunOptionsDisableProfiling(run))) goto done;
    puts("run_options_profiling_api_callable=true");

    phase = "available provider enumeration";
    if (!ok(api, api->GetAvailableProviders(&providers, &count))) goto done;
    if (!providers || count <= 0 || count > 128) goto done;
    owns_providers = 1;
    for (int i = 0; i < count; ++i) {
        if (!providers[i]) goto done;
        if (!strcmp(providers[i], "VitisAIExecutionProvider")) ++vitis;
    }
    printf("registered_provider_count=%d\n", count);
    printf("vitisai_available=%s\n", vitis == 1 ? "true" : "false");
    phase = "VitisAI provider unavailable or ambiguous";
    if (vitis != 1) goto done;
    result = 0;
done:
    if (api && owns_providers) {
        /* Only the runtime can release its own provider list. */
        if (!ok(api, api->ReleaseAvailableProviders(providers, count))) {
            phase = "provider list cleanup";
            result = 1;
        }
    }
    if (api && run) api->ReleaseRunOptions(run);
    if (lib && dlclose(lib)) {
        phase = "runtime cleanup";
        result = 1;
    }
    free(resolved);
    if (result)
        fprintf(stderr, "HOLD: %s\n", phase);
    else
        puts("status=api_surface_only");
    puts("session_created=false\nmodel_inference_run=false\nhardware_verified=false\nstreaming_qualified=false");
    return result;
}

int main(int argc, char **argv)
{
    if (argc != 3 || strcmp(argv[1], "--probe-trusted-library")) {
        fputs("Usage: ort_run_profile_probe --probe-trusted-library /absolute/path/libonnxruntime.so\n", stderr);
        return 2;
    }
    return probe(argv[2]);
}
