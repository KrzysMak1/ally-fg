#include "viewport_geometry.hpp"
#include <cassert>
#include <limits>
using namespace allyfg::gamescope_integration;
struct State {uint32_t seq=1;int width=0,height=0,buffer_width=0,buffer_height=0,scale=1,transform=0;struct{bool has_src=false,has_dst=false;ViewportBox src{};int dst_width=0,dst_height=0;}viewport;};
// Independent box oracle matching pinned wlroots inverse fbox transform.
static ViewportBox oracle(int tr,ViewportBox a,double w,double h){switch(tr){case 0:return a;case 1:return {a.y,w-a.x-a.width,a.height,a.width};case 2:return {w-a.x-a.width,h-a.y-a.height,a.width,a.height};case 3:return {h-a.y-a.height,a.x,a.height,a.width};case 4:return {w-a.x-a.width,a.y,a.width,a.height};case 5:return {a.y,a.x,a.height,a.width};case 6:return {a.x,h-a.y-a.height,a.width,a.height};default:return {h-a.y-a.height,w-a.x-a.width,a.height,a.width};}}
static bool eq(ViewportPoint a,ViewportPoint b){return a.x==b.x&&a.y==b.y;}
int main(){unsigned cases=0;for(int tr=0;tr<8;++tr)for(int scale=1;scale<=4;++scale)for(int n=1;n<=12;++n)for(bool crop:{false,true})for(bool dst:{false,true}){
 State s;s.transform=tr;s.scale=scale;s.buffer_width=scale*(40+n*2);s.buffer_height=scale*(30+n*4);int tw=tr&1?s.buffer_height:s.buffer_width,th=tr&1?s.buffer_width:s.buffer_height;
 s.viewport.has_src=crop;s.viewport.has_dst=dst;s.viewport.src={1.25,2.5,double(8+n)+(dst?0.25:0),double(6+n)+(dst?0.5:0)};
 if(dst){s.width=19+n;s.height=13+n;s.viewport.dst_width=s.width;s.viewport.dst_height=s.height;}
 else{s.width=crop?8+n:tw/scale;s.height=crop?6+n:th/scale;}
 ViewportBox src=crop?ViewportBox{s.viewport.src.x*scale,s.viewport.src.y*scale,s.viewport.src.width*scale,s.viewport.src.height*scale}:ViewportBox{0,0,double(tw),double(th)};
 auto raw=oracle(tr,src,tw,th);auto meta=snapshot_viewport(s,s.buffer_width,s.buffer_height,[&]{return raw;});auto g=viewport_geometry(meta);assert(g);
 ViewportPoint expected[8]={{raw.x,raw.y},{raw.x,raw.y+raw.height},{raw.x+raw.width,raw.y+raw.height},{raw.x+raw.width,raw.y},{raw.x+raw.width,raw.y},{raw.x,raw.y},{raw.x,raw.y+raw.height},{raw.x+raw.width,raw.y+raw.height}};
 ViewportPoint tl{raw.x,raw.y},trp{raw.x+raw.width,raw.y},bl{raw.x,raw.y+raw.height},br{raw.x+raw.width,raw.y+raw.height};
 ViewportPoint ex[8]={trp,tl,bl,br,tl,bl,br,trp},ey[8]={bl,br,trp,tl,br,trp,tl,bl};
 assert(eq(*viewport_surface_edge(*g,0,0),expected[tr]));assert(eq(*viewport_surface_edge(*g,s.width,0),ex[tr]));assert(eq(*viewport_surface_edge(*g,0,s.height),ey[tr]));assert(eq(*viewport_surface_edge(*g,s.width/2.0,s.height/2.0),{raw.x+raw.width/2,raw.y+raw.height/2}));
 assert(eq(*viewport_output_sample(*g,{-2,3,200,100},98,53),{raw.x+raw.width/2,raw.y+raw.height/2}));assert(!viewport_output_sample(*g,{-2,3,200,100},198,53));assert(!viewport_surface_edge(*g,std::numeric_limits<double>::quiet_NaN(),0));
 auto wrong=raw;wrong.width/=2;auto invalid=snapshot_viewport(s,s.buffer_width,s.buffer_height,[&]{return wrong;});assert(invalid.valid()&&!viewport_geometry(invalid));++cases;
 }assert(cases==1536);assert(!viewport_geometry({}));}
