#include "observer.hpp"
#include <cassert>
#include <iostream>

using namespace allyfg::gamescope_integration;

int main() {
    assert(parse_observe_app_id(nullptr)==0);
    for (const char* invalid:{"","0","-1","+1"," 42","42 ","42junk","4294967296"})
        assert(parse_observe_app_id(invalid)==0);
    assert(parse_observe_app_id("42")==42);
    assert(parse_observe_app_id("4294967295")==UINT32_MAX);
    Observation o{42,1280,720,1,2,3};
    assert(eligible_observation(42,o));
    assert(!eligible_observation(0,o));
    assert(!eligible_observation(43,o));
    o.width=1;
    assert(!eligible_observation(42,o));
    std::cout<<"PASS observer explicit-AppID and geometry admission\n";
}
