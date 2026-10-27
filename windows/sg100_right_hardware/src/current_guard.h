#pragma once
#include <array>
#include <cmath>
// User-requested experimental software threshold, not a manufacturer rating.
struct CurrentGuard {
 bool tripped=false;int joint=0;const char* reason="none";unsigned hold_events=0;double last_time=-1;
 void trip(int j,const char* why){if(!tripped){tripped=true;joint=j+1;reason=why;}}
 bool holding()const{return false;}
 void update(double t,const std::array<double,11>& iq,bool){
  if(tripped)return;
  if(!std::isfinite(t)||(last_time>=0&&t<last_time)){trip(0,"invalid_clock");return;}last_time=t;
  for(int j=0;j<11;j++){if(!std::isfinite(iq[j])){trip(j,"nonfinite_current");return;}if(std::abs(iq[j])>=1.0){trip(j,"at_or_above_1A");return;}}
 }
};
