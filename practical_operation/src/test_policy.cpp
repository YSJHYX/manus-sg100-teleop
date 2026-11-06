#define main controller_main
#include "sg100_right_ik.cpp"
#undef main
#include <cassert>
int main(int argc,char**argv){
 Json j;auto c=read_settings(argv[1],j);assert(c.joints[0].high==125);assert(c.joints[1].low==-150&&c.joints[1].high==-65);
 Input in;for(double angle:{-65.,-80.,-100.,-150.}){in.ik={100,angle,10};auto goal=mapped(in,c);assert(goal[1]==angle);}
 float q[11]{};Settings b=c;b.joints[1].high=0;b.joints[1].speed=c.joints[1].speed;std::array<double,11> g{};g[1]=-65;
 int steps=0;while(std::abs(q[1]+65)>=.01&&steps++<2000){auto prev=q[1];advance(q,g,b,.01);assert(std::abs(q[1]-prev)<=c.joints[1].speed*.010001);for(int i=0;i<11;i++)if(i!=1)assert(q[i]==0);}
 assert(steps>39&&steps<2000);q[1]=-65;in.ik={100,-150,10};g=mapped(in,c);
 for(int n=0;n<1000;n++){auto prev=q[1];advance(q,g,c,.01);assert(q[1]>=-150&&q[1]<=-65&&std::abs(q[1]-prev)<=c.joints[1].speed*.010001);}
 assert(std::abs(q[1]+150)<.001);assert(q[0]>99.9);
 std::array<double,11>a{};CurrentGuard guard;a[0]=.8;guard.update(0,a,true);assert(!guard.tripped);a[0]=1;guard.update(1,a,true);assert(guard.tripped);
 std::cout<<"PASS: J1=125; unchanged IK command at -65/-80/-100/-150; configured startup/following slew; no snap; current1A\n";
}
