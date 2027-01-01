#include "present_identity.hpp"
#include <cassert>
using namespace allyfg::gamescope_integration;
int main(){
    IdentitySlots slots;
    int a,b,c;
    PresentIdentity one{1,2,3},two{1,2,4};
    assert(!slots.add(nullptr,one,1));
    assert(!slots.add(&a,{},1));
    assert(slots.add(&a,one,1));
    assert(!slots.add(&a,two,1));
    assert(slots.add(&b,two,7));
    assert(!slots.take(&c));
    auto second=slots.take(&b);assert(second&&second->identity.commit==4&&second->clock_id==7);
    auto first=slots.take(&a);assert(first&&first->identity.commit==3&&first->clock_id==1&&first->serial<second->serial);
    assert(!slots.take(&a));
    int keys[17];
    for(int i=0;i<16;++i)assert(slots.add(&keys[i],one,1));
    assert(!slots.add(&keys[16],two,1));
    assert(slots.take(&keys[0]));
    assert(slots.add(&keys[16],two,1));
    assert(slots.take(&keys[16])->identity.commit==4);
    slots.clear();assert(!slots.take(&keys[1]));
    IdentitySlots recreated;
    assert(recreated.add(&a,one,1));
    assert(recreated.take(&a)->serial>second->serial);
    // Stock feedback can exceed bounded diagnostic tag capacity.
    FeedbackOwners<int> owners;
    int stock[40];
    for(auto& k:stock)assert(owners.add(&k));
    assert(!owners.add(nullptr));assert(!owners.add(&stock[0]));
    assert(owners.remove(&stock[0]));assert(!owners.remove(&stock[0]));
    int destroyed=0;
    owners.destroy_all([&](int* proxy){assert(proxy!=&stock[0]);++destroyed;});
    assert(destroyed==39);
    owners.destroy_all([&](int*){assert(false);});
    assert(!owners.remove(&stock[1]));
}
