#pragma once
#include "viewport_sample_bounds.hpp"
#include <cassert>
#include <cmath>
#include <vector>
namespace allyfg::gamescope_integration::sample_fixture {
constexpr uint32_t W=17,H=13,BW=19,BH=13,N=16;
using Pixel=std::array<uint8_t,4>;
struct State{uint32_t seq=1;int width=17,height=13,buffer_width=BW,buffer_height=BH,scale=1,transform=0;struct{bool has_src=true,has_dst=true;ViewportBox src{1.25,2.5,8.75,6.25};int dst_width=17,dst_height=13;}viewport;};
inline ViewportBox oracle(int tr,ViewportBox a,double w,double h){switch(tr){case 0:return a;case 1:return {a.y,w-a.x-a.width,a.height,a.width};case 2:return {w-a.x-a.width,h-a.y-a.height,a.width,a.height};case 3:return {h-a.y-a.height,a.x,a.height,a.width};case 4:return {w-a.x-a.width,a.y,a.width,a.height};case 5:return {a.y,a.x,a.height,a.width};case 6:return {a.x,h-a.y-a.height,a.width,a.height};default:return {h-a.y-a.height,w-a.x-a.width,a.height,a.width};}}
struct Fixture{std::array<ViewportSampleBounds,N> records{};std::array<ViewportGeometry,N> refs{};std::array<ViewportBox,N> dsts{};std::array<Pixel,N*BW*BH> pixels{};};
inline Fixture fixture(){Fixture f;for(uint32_t i=0;i<N;++i){State s;s.transform=i/2;int tw=s.transform&1?BH:BW,th=s.transform&1?BW:BH;auto raw=oracle(s.transform,s.viewport.src,tw,th);auto meta=snapshot_viewport(s,BW,BH,[&]{return raw;});auto g=viewport_geometry(meta);assert(g);f.refs[i]=*g;f.dsts[i]={-0.75+0.25*double(i/2),1.5,13.25,8.5};auto bounds=make_viewport_sample_bounds(meta,f.dsts[i],W,H);assert(bounds);f.records[i]=*bounds;
 for(uint32_t y=0;y<BH;++y)for(uint32_t x=0;x<BW;++x){uint32_t a=(x*31+y*43+11)%256;Pixel p{uint8_t(a*((x*19+y*3)%256)/255),uint8_t(a*((x*5+y*29)%256)/255),uint8_t(a*((x*7+y*13+81)%256)/255),uint8_t(a)};
   if(i%2&&(x+0.5<raw.x||x+0.5>=raw.x+raw.width||y+0.5<raw.y||y+0.5>=raw.y+raw.height))p={255,0,255,255};
   f.pixels[(i*BH+y)*BW+x]=p;}
 }return f;}
inline std::array<double,4> reference(const Fixture& f,uint32_t i,uint32_t x,uint32_t y){auto point=viewport_output_sample(f.refs[i],f.dsts[i],x+0.5,y+0.5);if(!point)return {};const auto& raw=f.refs[i].buffer_source;
 int lo_x=0,lo_y=0,hi_x=int(BW)-1,hi_y=int(BH)-1;while(lo_x+0.5<raw.x)++lo_x;while(lo_y+0.5<raw.y)++lo_y;while(hi_x+0.5>=raw.x+raw.width)--hi_x;while(hi_y+0.5>=raw.y+raw.height)--hi_y;assert(lo_x<=hi_x&&lo_y<=hi_y);
 double px=std::clamp(point->x-0.5,double(lo_x),double(hi_x)),py=std::clamp(point->y-0.5,double(lo_y),double(hi_y));int x0=int(std::floor(px)),y0=int(std::floor(py)),x1=std::min(x0+1,hi_x),y1=std::min(y0+1,hi_y);double fx=px-x0,fy=py-y0;
 auto at=[&](int a,int b)->const Pixel&{assert(a>=lo_x&&a<=hi_x&&b>=lo_y&&b<=hi_y);return f.pixels[(i*BH+uint32_t(b))*BW+uint32_t(a)];};
 std::array<double,4> color{};for(unsigned c=0;c<4;++c)color[c]=((1-fy)*((1-fx)*at(x0,y0)[c]+fx*at(x1,y0)[c])+fy*((1-fx)*at(x0,y1)[c]+fx*at(x1,y1)[c]))/255.0;return color;}
}
