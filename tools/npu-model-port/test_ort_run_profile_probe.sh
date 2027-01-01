#!/usr/bin/env bash
# Requires the exact official ORT v1.25.0 C headers supplied locally.
set -euo pipefail
headers="${1:?Usage: bash test_ort_run_profile_probe.sh /trusted/ORT-1.25-headers [trusted-generic-liboptional]}"
case "$headers" in /*) ;; *) echo "absolute trusted header directory required" >&2; exit 2;; esac
test "$(git hash-object "$headers/onnxruntime_c_api.h")" = 98a716ed30df062799677246888281770becb2c3
test "$(git hash-object "$headers/onnxruntime_ep_c_api.h")" = 07d9ca19e766dba1765ad7bbf907b845e58499e3
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
cc -std=c11 -Wall -Wextra -Werror -pedantic -isystem "$headers" \
    "$here/ort_run_profile_probe.c" -ldl -o "$work/probe"
cat > "$work/mock.c" <<'EOF'
#define _POSIX_C_SOURCE 200809L
#include <stdlib.h>
#include <string.h>
#include "onnxruntime_c_api.h"

struct OrtRunOptions { int profiling; };
static int failure;
static OrtStatus *error(void) { return (OrtStatus*)&failure; }
static void ORT_API_CALL release_status(OrtStatus *s) { (void)s; }
static OrtStatus *ORT_API_CALL create_options(OrtRunOptions **out)
{
    *out = calloc(1,sizeof(**out));
    return *out ? NULL : error();
}
static void ORT_API_CALL release_options(OrtRunOptions *o) { free(o); }
static OrtStatus *ORT_API_CALL enable(OrtRunOptions *o, const ORTCHAR_T *prefix)
{
    if (!o || o->profiling || strcmp(prefix,"allyfg-diagnostic-no-run")) return error();
    o->profiling=1;
    return NULL;
}
static OrtStatus *ORT_API_CALL disable(OrtRunOptions *o)
{
    if (!o || !o->profiling) return error();
    o->profiling=0;
    return NULL;
}
static OrtStatus *ORT_API_CALL providers(char ***out, int *n)
{
    static const char *names[] = {"VitisAIExecutionProvider", "CPUExecutionProvider", "VitisAIExecutionProvider"};
    const char *mode = getenv("ALLY_MOCK_PROVIDER_MODE");
    int first = mode && !strcmp(mode,"missing") ? 1 : 0;
    *n = mode && !strcmp(mode,"duplicate") ? 3 : (first ? 1 : 2);
    *out = calloc((size_t)*n,sizeof(**out));
    if (!*out) return error();
    for (int i=0; i<*n; ++i) {
        (*out)[i]=strdup(names[i+first]);
        if (!(*out)[i]) {
            for (int j=0;j<i;++j) free((*out)[j]);
            free(*out);
            *out=NULL;
            return error();
        }
    }
    return NULL;
}
static OrtStatus *ORT_API_CALL release_providers(char **p, int n)
{
    for (int i=0;i<n;++i) free(p[i]);
    free(p);
    return NULL;
}
static const OrtApi api = {
    .ReleaseStatus=release_status,
    .CreateRunOptions=create_options,
    .ReleaseRunOptions=release_options,
    .RunOptionsEnableProfiling=enable,
    .RunOptionsDisableProfiling=disable,
    .GetAvailableProviders=providers,
    .ReleaseAvailableProviders=release_providers
};
static const OrtApi *ORT_API_CALL get_api(uint32_t version)
{
    return version == 25 && !getenv("ALLY_MOCK_NO_API25") ? &api : NULL;
}
static const char *ORT_API_CALL version(void) { return "mock-1.25.0"; }
static const OrtApiBase base = {.GetApi=get_api,.GetVersionString=version};
const OrtApiBase *ORT_API_CALL OrtGetApiBase(void) { return &base; }
EOF
cc -std=c11 -Wall -Wextra -Werror -pedantic -isystem "$headers" \
    -shared -fPIC "$work/mock.c" -o "$work/mock.so"
# Positive API fixture is not vendor or hardware evidence.
"$work/probe" --probe-trusted-library "$work/mock.so" > "$work/yes"
grep -Fx 'status=api_surface_only' "$work/yes"
grep -Fx 'hardware_verified=false' "$work/yes"
grep -Fx 'streaming_qualified=false' "$work/yes"
for mode in missing duplicate; do
    if ALLY_MOCK_PROVIDER_MODE="$mode" "$work/probe" --probe-trusted-library "$work/mock.so" >"$work/no" 2>"$work/err"; then
        echo "Unexpected acceptance of $mode" >&2; exit 1
    fi
    grep -Fx 'HOLD: VitisAI provider unavailable or ambiguous' "$work/err"
done
if ALLY_MOCK_NO_API25=1 "$work/probe" --probe-trusted-library "$work/mock.so" >"$work/no" 2>"$work/err"; then
    echo "Unexpected older-API acceptance" >&2; exit 1
fi
grep -Fx 'HOLD: GetApi(25)' "$work/err"
if "$work/probe" "$work/mock.so" > "$work/no" 2>"$work/err"; then
    echo "Unexpected implicit native code execution" >&2; exit 1
fi
if [[ $# == 2 ]]; then
    # Caller explicitly chooses a known trusted generic CPU-only runtime.
    if "$work/probe" --probe-trusted-library "$2" >"$work/no" 2>"$work/err"; then
        echo "Unexpected generic runtime acceptance" >&2; exit 1
    fi
    cat "$work/no" "$work/err"
    grep -Fx 'vitisai_available=false' "$work/no"
fi
echo 'PASS: ORT C API diagnostic mock tests'
