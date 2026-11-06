#pragma once
#include <chrono>
#include <algorithm>
#include <cstdint>
#include <limits>
#include <thread>

// Fixed-memory statistics, so unlimited runs do not accumulate timing samples.
struct ControlRateStats {
 using Clock=std::chrono::steady_clock;
 uint64_t calls=0,positive_intervals=0;
 Clock::time_point first{},last{};
 double min_interval_s=std::numeric_limits<double>::infinity(),max_interval_s=0;
 void record(Clock::time_point entry){
  if(calls==0)first=entry;
  else{
   double dt=std::chrono::duration<double>(entry-last).count();
   if(dt>0){++positive_intervals;min_interval_s=std::min(min_interval_s,dt);max_interval_s=std::max(max_interval_s,dt);}
  }
  last=entry;++calls;
 }
 double span_s()const{return calls>1?std::chrono::duration<double>(last-first).count():0;}
 double mean_hz()const{return span_s()>0?double(calls-1)/span_s():0;}
 double peak_hz()const{return positive_intervals?1/min_interval_s:0;}
};

// Advance an absolute 10 ms schedule. Skip elapsed slots instead of burst catch-up.
struct ControlTicker {
 using Clock=std::chrono::steady_clock;
 static constexpr int target_hz=100;
 Clock::time_point next;
 uint64_t skipped_slots=0;
 explicit ControlTicker(Clock::time_point start):next(start){}
 Clock::time_point next_deadline(Clock::time_point now){
  auto period=std::chrono::milliseconds(10);
  next+=period;
  if(now>=next){auto missed=(now-next)/period+1;skipped_slots+=uint64_t(missed);next+=period*missed;}
  return next;
 }
 void wait(){std::this_thread::sleep_until(next_deadline(Clock::now()));}
};

// Windows sleep scheduling can otherwise quantize a 10 ms request coarsely.
// Scope the resolution request to this process lifetime and restore it on exit.
struct ControlTimerResolution {
#ifdef _WIN32
 bool active=false;
 ControlTimerResolution(){active=timeBeginPeriod(1)==TIMERR_NOERROR;}
 ~ControlTimerResolution(){if(active)timeEndPeriod(1);}
#else
 bool active=false;
#endif
};
