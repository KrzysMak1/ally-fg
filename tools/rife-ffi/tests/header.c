#include "ally_rife_neutral.h"
#include <stddef.h>
_Static_assert(ALLY_RIFE_PANIC_CONSUMED != ALLY_RIFE_PANIC,"distinct consuming status");
_Static_assert(sizeof(ally_rife_pair_v1)==64,"pair");
_Static_assert(offsetof(ally_rife_pair_v1,deadline)==56,"deadline");
_Static_assert(sizeof(ally_rife_neutral_config)==24,"config");
_Static_assert(sizeof(ally_rife_neutral_state)==80,"state");
_Static_assert(sizeof(ally_rife_neutral_result)==272,"result");
_Static_assert(offsetof(ally_rife_neutral_result,source_a)==192,"source digest");
_Static_assert(offsetof(ally_rife_neutral_result,flow_bytes)==256,"flow bytes");
int main(void){
#ifdef ALLY_RIFE_NEUTRAL_LINK_TEST
    return ally_rife_neutral_api_version()!=ALLY_RIFE_NEUTRAL_API_VERSION;
#else
    return 0;
#endif
}
