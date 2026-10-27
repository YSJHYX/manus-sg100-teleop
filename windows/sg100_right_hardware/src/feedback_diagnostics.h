#include "current_guard.h"
// Diagnostic-only storage: fixed-size callback ring; disk writes after STOP/SDK shutdown.
static const char* phase_name(int p){return p==1?"startup_hold":p==2?"following":p==3?"stopping":p==4?"j2_baseline":"preflight";}
struct Shared {
 CurrentGuard guard;Feedback trip_frame;
 std::mutex mutex;Feedback value;std::atomic<unsigned> rejected{0};
 std::array<Feedback,2048> history{};size_t total=0;int phase=0;
 Clock::time_point enabled{},stop_requested{};bool was_enabled=false;
 std::string path,profile,end_reason="UNSPECIFIED";
 struct Trigger {bool present=false;Feedback feedback;std::array<float,11> target{};int joint=0;double elapsed=0,age_ms=0;uint64_t input_seq=0;Clock::time_point detected{};} trigger;
 Feedback get(){std::lock_guard<std::mutex> lock(mutex);return value;}
 void set_phase(int p,bool enable=false){std::lock_guard<std::mutex> lock(mutex);phase=p;if(enable){was_enabled=true;enabled=Clock::now();}if(p==3)stop_requested=Clock::now();}
 struct GuardView {bool hold,trip;int joint;std::string reason;Feedback frame;};
 GuardView guard_view(){std::lock_guard<std::mutex> lock(mutex);return {guard.holding(),guard.tripped,guard.joint,guard.reason,trip_frame};}
 void append_locked(){value.phase=phase;value.wall_s=std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();history[total%history.size()]=value;++total;
 if(phase==1||phase==2||phase==4){std::array<double,11> iq{};for(int i=0;i<11;i++)iq[i]=SG100_Quant::decodeCurQ(value.joints[i].cur_q);bool was=guard.tripped;guard.update(std::chrono::duration<double>(value.when-enabled).count(),iq,phase==2);if(!was&&guard.tripped)trip_frame=value;}}
 void remember_current(const Feedback& f,const float* q,double elapsed,uint64_t input_seq,int joint){
  std::lock_guard<std::mutex> lock(mutex);if(trigger.present)return;
  trigger.present=true;trigger.feedback=f;trigger.joint=joint;trigger.elapsed=elapsed;trigger.input_seq=input_seq;trigger.detected=Clock::now();trigger.age_ms=std::chrono::duration<double,std::milli>(trigger.detected-f.when).count();
  for(int i=0;i<11;i++)trigger.target[i]=q[i];
 }
 void dump(bool touched,bool stop_ok)noexcept{
  try{
   using J=nlohmann::json;std::lock_guard<std::mutex> lock(mutex);
   std::ofstream trace(path+"_feedback_trace.csv"),event(path+"_diagnostic.json");
   if(!trace||!event)throw std::runtime_error("Cannot open diagnostic output");
   trace<<"feedback_seq,callback_wall_s,enable_elapsed_s,phase";
   for(int i=1;i<=11;i++)trace<<",J"<<i<<"_mode,J"<<i<<"_sdk_position_mode_dependent,J"<<i<<"_actual_mode7,J"<<i<<"_iq_A";
   trace<<"\n"<<std::setprecision(17);
   size_t first=total>history.size()?total-history.size():0;
   for(size_t k=first;k<total;k++){
    const auto& f=history[k%history.size()];trace<<f.seq<<","<<f.wall_s<<",";
    if(was_enabled)trace<<std::chrono::duration<double>(f.when-enabled).count();else trace<<"nan";
    trace<<","<<phase_name(f.phase);
    for(const auto& j:f.joints){trace<<","<<int(j.mode)<<","<<j.position<<",";if(j.mode==7)trace<<j.position;else trace<<"nan";trace<<","<<SG100_Quant::decodeCurQ(j.cur_q);}
    trace<<"\n";
   }
   J d;d["schema"]="SG100_J2_CONSTRAINED_1A";d["config_fingerprint"]=profile;d["end_reason"]=end_reason;d["stop_requested"]=touched;d["stop_confirmed"]=touched?J(stop_ok):J(nullptr);d["current_limit_A"]=1.0;d["current_policy"]={{"all_active_phases_trip_A",1.0},{"soft_hold_enabled",false}};d["j2_offset_deg"]=0;d["guard_reason"]=guard.reason;d["hold_events"]=guard.hold_events;
   d["callbacks_total"]=total;d["callbacks_retained"]=total-first;d["callbacks_overwritten"]=first;d["rejected_callbacks"]=rejected.load();d["timestamp_semantics"]="SDK whole-hand callback arrival, not per-motor sampling time";
   d["mode0_position_is_joint_target"]=false;d["trigger"]=nullptr;
   if(trigger.present){
    const auto& f=trigger.feedback;J v;v["kind"]="current";v["joint"]=trigger.joint;v["elapsed_s"]=trigger.elapsed;v["phase"]=phase_name(f.phase);v["feedback_seq"]=f.seq;v["feedback_age_ms"]=trigger.age_ms;v["callback_wall_s"]=f.wall_s;v["input_seq"]=trigger.input_seq;
    v["iq_A"]=SG100_Quant::decodeCurQ(f.joints[trigger.joint-1].cur_q);v["target_semantics"]="last SDK-accepted active target before the triggering check; no new active command submitted for this check";
    if(touched)v["detection_to_stop_request_ms"]=std::chrono::duration<double,std::milli>(stop_requested-trigger.detected).count();
    v["joints"]=J::array();for(int i=0;i<11;i++){const auto& j=f.joints[i];J row;row["id"]=i+1;row["mode"]=int(j.mode);row["sdk_position_mode_dependent"]=j.position;row["actual_mode7_deg"]=j.mode==7?J(j.position):J(nullptr);row["iq_A"]=SG100_Quant::decodeCurQ(j.cur_q);row["target_deg"]=trigger.target[i];v["joints"].push_back(row);}d["trigger"]=v;
   }
   event<<d.dump(2)<<"\n";event.flush();trace.flush();if(!trace||!event)throw std::runtime_error("Diagnostic write failed");
   std::cout<<"DIAGNOSTICS SAVED: "<<path<<"_diagnostic.json and _feedback_trace.csv\n";
  }catch(const std::exception& e){std::cerr<<"DIAGNOSTIC SAVE FAILED (STOP already attempted): "<<e.what()<<"\n";}
 }
};
