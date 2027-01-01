#include "ally_afgp.h"
#include <assert.h>
#include <stddef.h>
int main(void) {
    _Static_assert(sizeof(ally_afgp_result)==40,"size");
    _Static_assert(offsetof(ally_afgp_result,kind)==32,"kind");
    assert(ally_afgp_api_version()==1);
    ally_afgp_handle *h=NULL;
    const uint8_t x[]="/not/a/worker";
    assert(ally_afgp_create(x,sizeof(x)-1,x,sizeof(x)-1,x,sizeof(x)-1,0,50,&h)==ALLY_AFGP_INVALID);
    assert(!h);
    assert(ally_afgp_submit(NULL,1,1,1,NULL,0)==ALLY_AFGP_INVALID);
    assert(ally_afgp_poll(NULL,NULL,NULL,0)==ALLY_AFGP_INVALID);
    assert(ally_afgp_stop(NULL)==ALLY_AFGP_INVALID);
}
