#include "control_timing.h"
#include <cassert>
#include <cmath>
#include <iostream>
int main(){
 using C=std::chrono::steady_clock;
 auto zero=C::time_point{};
 ControlRateStats s;
 assert(s.mean_hz()==0 && s.peak_hz()==0);
 s.record(zero);assert(s.mean_hz()==0 && s.peak_hz()==0);
 s.record(zero+std::chrono::milliseconds(10));
 s.record(zero+std::chrono::milliseconds(30));
 s.record(zero+std::chrono::milliseconds(35));
 assert(s.calls==4 && s.positive_intervals==3);
 assert(std::abs(s.mean_hz()-3/.035)<1e-9 && std::abs(s.peak_hz()-200)<1e-9);
 assert(std::abs(s.max_interval_s-.020)<1e-12);
 ControlTicker t(zero);
 assert(t.next_deadline(zero+std::chrono::milliseconds(2))==zero+std::chrono::milliseconds(10));
 assert(t.next_deadline(zero+std::chrono::milliseconds(35))==zero+std::chrono::milliseconds(40));
 assert(t.skipped_slots==2); // 20 and 30 ms slots are skipped, never replayed.
 assert(t.next_deadline(zero+std::chrono::milliseconds(41))==zero+std::chrono::milliseconds(50));
 std::cout<<"PASS: rate formulas, insufficient samples, overrun skips without burst catch-up\n";
}
