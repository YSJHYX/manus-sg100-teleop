// Bounded right-hand MODE_JOINT_POSITION bench test; default is preview only.
#include "sg100_device.h"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <csignal>
#include <iostream>
#include <iomanip>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <sstream>
#include <cstdint>
#include <fstream>
#include <cstring>
#include <array>
#include <vector>
#include "json.hpp"
#include <sys/stat.h>
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <mmsystem.h>
#include <conio.h>
#else
#include <sys/socket.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <fcntl.h>
#endif
#include "control_timing.h"
using Clock=std::chrono::steady_clock;
static std::atomic<bool> interrupted{false};
struct JointMap {std::vector<int> channels;std::vector<double> weights;double gain=1,low=0,high=0,speed=10,tau=.06,threshold=0,boost=1;};
struct Settings {uint64_t glove=1805207501;std::array<JointMap,11> joints;double tau=.06;std::string fingerprint;};
static std::string file_fingerprint(const std::string& bytes){uint64_t h=14695981039346656037ULL;for(unsigned char b:bytes){h^=b;h*=1099511628211ULL;}std::ostringstream out;out<<std::hex<<std::setfill('0')<<std::setw(16)<<h;return out.str();}
static const double sdk_low[11]={0,-150,-60,-90,0,-60,0,-60,0,0,-60};
static const double sdk_high[11]={125,0,90,0,125,90,125,90,180,125,90};
static const double sdk_a[11]={1,1,-1,-1,1,-1,1,-1,-1,1,-1};
static void signal_stop(int){interrupted=true;}
#ifdef _WIN32
static BOOL WINAPI handler(DWORD t){if(t==CTRL_C_EVENT||t==CTRL_BREAK_EVENT||t==CTRL_CLOSE_EVENT){interrupted=true;return TRUE;}return FALSE;}
#endif
static bool requested_stop(){
#ifdef _WIN32
 while(_kbhit()){int key=_getch();if(key=='q'||key=='Q'||key==27)interrupted=true;}
#endif
 return interrupted.load();
}
struct Feedback {Joint_Status_t joints[11]{};uint64_t seq=0;Clock::time_point when{};double wall_s=0;int phase=0;};
#include "feedback_diagnostics.h"
static double age(const Feedback& f){return f.seq?std::chrono::duration<double>(Clock::now()-f.when).count():1e9;}
static Hand_Control_t frame(const float* q,bool stop=false){
 Hand_Control_t c{};
 for(int i=0;i<11;i++){auto& j=c.joints[i];j.id=i+1;j.mode=(!stop)?MODE_JOINT_POSITION:MODE_NULL;
 j.position=j.mode==7?q[i]:0;j.p=SG100_Quant::encodePid(j.mode==7?10:0);j.output_limit=SG100_Quant::encodeOutLim(j.mode==7?.5f:0);}
 return c;
}
// Whole-hand arrival timestamps do not establish that the palm refreshed every joint.
static bool complete_nonzero(const Feedback& f){
 for(int i=0;i<11;i++){
  const auto& j=f.joints[i];
  if(!std::isfinite(j.position)||(j.position==0&&j.cur_q==0&&j.cur_d==0))return false;
 }
 return true;
}
static void direct_preflight(SG100Device& hand,std::ofstream& result){
 // A fresh SG100Device instance; caches must change after each first query.
 for(int id=1;id<=11;id++){
  if(requested_stop())throw std::runtime_error("Interrupted during direct preflight");
  RuntimeStatusFrame_t rb{},r{};RawSnapshotFrame_t sb{},raw{};
  hand.GetJointRuntimeStatus(id,rb);hand.GetJointRawSnapshot(id,sb);
  if(!hand.GetRuntimeStatus(id)||!hand.GetRawSnapshot(id))throw std::runtime_error("Direct query enqueue failed");
  auto until=Clock::now()+std::chrono::milliseconds(900);bool runtime=false,snapshot=false;
  while(!requested_stop()&&Clock::now()<until){
   runtime=hand.GetJointRuntimeStatus(id,r)&&std::memcmp(&r,&rb,sizeof(r))!=0;
   snapshot=hand.GetJointRawSnapshot(id,raw)&&std::memcmp(&raw,&sb,sizeof(raw))!=0;
   if(runtime&&snapshot)break;
   std::this_thread::sleep_for(std::chrono::milliseconds(5));
  }
  std::ostringstream line;
  line<<"DIRECT J"<<id<<" runtime_reply="<<runtime<<" raw_reply="<<snapshot
      <<" id="<<int(r.id)<<" mode="<<int(r.control_mode)<<" foc_ready="<<int(r.foc_ready)
      <<" runtime_fault="<<int(r.runtime_fault)<<" driver_fault="<<int(r.driver_fault_active)
      <<" raw_encoder="<<raw.encoder_angle<<" raw_iq="<<raw.iq;
  std::cout<<line.str()<<"\n"<<std::flush;result<<line.str()<<"\n"<<std::flush;
  if(requested_stop()||!runtime||!snapshot||r.id!=id)
   throw std::runtime_error("J"+std::to_string(id)+" direct response missing/unconfirmed; no realtime resume");
  if(r.control_mode!=0||!r.foc_ready||r.runtime_fault||r.driver_fault_active)
   throw std::runtime_error("J"+std::to_string(id)+" requires direct mode0, foc_ready and no reported fault; no realtime resume");
  if(!std::isfinite(raw.encoder_angle)||!std::isfinite(raw.joint_angle)||!std::isfinite(raw.logic_angle)||!std::isfinite(raw.iq)||!std::isfinite(raw.id))
   throw std::runtime_error("Nonfinite raw snapshot; no realtime resume");
 }
 std::cout<<"DIRECT CHECK COMPLETE: all 11 replied in mode0; raw angles are NOT joint targets.\n"<<std::flush;
}
static bool stop_motors(SG100Device& hand,Shared& shared){
 shared.set_phase(3);
 auto null=frame(nullptr,true);auto before=shared.get().seq;
 unsigned stop_count=0;uint64_t stop_seq=before;auto stable_since=Clock::now();
 bool queued=hand.SetHandControl(null);
 // A failed switch may leave the host dispatcher in passthrough while the palm is real-time.
 if(hand.GetWorkMode()==WORK_MODE_PASSTHROUGH)
  queued=hand.SendPassthroughCommand(ADDR_PALM,CMD_REALTIME_CTRL,reinterpret_cast<const uint8_t*>(&null),sizeof(null))||queued;
 auto began=Clock::now();auto deadline=began+std::chrono::seconds(1);auto next=began;auto direct_next=began+std::chrono::milliseconds(200);
 while(Clock::now()<deadline){
  // Cache stop first; if feedback is missing, bypass queued dispatch for STOP only.
  if(Clock::now()>=direct_next){
   hand.SendDirectCommand(ADDR_PALM,CMD_REALTIME_CTRL,reinterpret_cast<const uint8_t*>(&null),sizeof(null));
   direct_next=Clock::now()+std::chrono::milliseconds(100);
  }
  if(Clock::now()>=next){hand.RequestHandStatus();next=Clock::now()+std::chrono::milliseconds(50);}
  auto f=shared.get();bool all=f.seq>before&&age(f)<.25&&complete_nonzero(f);
  for(int i=0;i<11;i++)all=all&&f.joints[i].mode==MODE_NULL;
  if(f.seq>stop_seq){stop_seq=f.seq;if(all){if(!stop_count)stable_since=Clock::now();++stop_count;}else stop_count=0;}
  if(all&&stop_count>=3&&std::chrono::duration<double>(Clock::now()-stable_since).count()>=.1){std::cout<<"STOP CONFIRMED: fresh feedback mode=0 on all 11 joints.\nSTOP_POS_DEG";for(int i=0;i<11;i++)std::cout<<" J"<<i+1<<"="<<f.joints[i].position;std::cout<<"\n"<<std::flush;return true;}
  std::this_thread::sleep_for(std::chrono::milliseconds(10));
 }
 std::cerr<<"STOP NOT CONFIRMED: remove actuator power with the physical power/stop control.\n";return false;
}
struct Session {SG100Device& hand;Shared& shared;std::ofstream* result=nullptr;bool touched=false,closed=false;bool finish(){if(closed)return true;closed=true;bool ok=true;if(touched)ok=stop_motors(hand,shared);hand.Stop();shared.dump(touched,ok);std::ofstream final_result(shared.path+"_result.txt",std::ios::app);if(shared.end_reason.find("ABORT: ")==0)final_result<<shared.end_reason<<"\n";final_result<<(touched?(ok?"STOP CONFIRMED: all 11 mode0\n":"STOP NOT CONFIRMED: remove actuator power\n"):"NO CONTROL SUBMITTED\n")<<std::flush;return ok;}~Session(){if(!closed){try{finish();}catch(...){hand.Stop();}}}};
static bool digits(const std::string& s){return !s.empty()&&s.size()<=20&&std::all_of(s.begin(),s.end(),[](char c){return c>='0'&&c<='9';});}
struct Input {
 std::string session;uint64_t seq=0,gid=0;double stamp=0;std::array<double,20> angles{};std::array<double,3> ik{};double skeleton_stamp=0,fit_mm=0;uint64_t skeleton_seq=0;Clock::time_point when{};
 bool fresh()const{
  double wall=std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
  return seq&&std::chrono::duration<double>(Clock::now()-when).count()<.25&&wall-stamp<.25&&wall-stamp>=-.1&&wall-skeleton_stamp<.25&&wall-skeleton_stamp>=-.1;
 }
};
struct Udp {
#ifdef _WIN32
 SOCKET fd=INVALID_SOCKET;
#else
 int fd=-1;
#endif
 uint64_t rejected=0,accepted=0;uint64_t expected;std::string fingerprint;std::array<double,3> ik_low{},ik_high{};
 explicit Udp(int port,uint64_t glove,const Settings& settings):expected(glove),fingerprint(settings.fingerprint){for(int j=0;j<3;j++){ik_low[j]=settings.joints[j].low;ik_high[j]=settings.joints[j].high;}
#ifdef _WIN32
  WSADATA w{};if(WSAStartup(MAKEWORD(2,2),&w))throw std::runtime_error("WSAStartup failed");
#endif
  fd=socket(AF_INET,SOCK_DGRAM,0);if(fd==decltype(fd)(-1))throw std::runtime_error("UDP socket failed");
  sockaddr_in a{};a.sin_family=AF_INET;a.sin_addr.s_addr=htonl(INADDR_LOOPBACK);a.sin_port=htons(port);
  if(bind(fd,reinterpret_cast<sockaddr*>(&a),sizeof(a)))throw std::runtime_error("Local UDP port occupied; close the other receiver");
#ifdef _WIN32
  u_long nb=1;ioctlsocket(fd,FIONBIO,&nb);
#else
  fcntl(fd,F_SETFL,O_NONBLOCK);
#endif
 }
 void poll(Input& in){for(int k=0;k<512;k++){
  char b[2048];int n=recv(fd,b,sizeof(b)-1,0);if(n<0)break;b[n]=0;
  std::istringstream s(std::string(b,n));std::string magic,profile,session,seqstr,gidstr,side,extra;double stamp;std::array<double,20> values{};bool good=true;
  if(!(s>>magic>>profile>>session>>seqstr>>stamp>>gidstr>>side)){++rejected;continue;}
  for(double& x:values)if(!(s>>x)||!std::isfinite(x)||x< -180||x>180)good=false;
  double sk_stamp=0,fit=0;std::string sk_seqstr;std::array<double,3> ik{};
  if(!(s>>sk_stamp>>sk_seqstr>>ik[0]>>ik[1]>>ik[2]>>fit))good=false;
  for(int j=0;j<3;j++)if(!std::isfinite(ik[j])||ik[j]<ik_low[j]-1e-5||ik[j]>ik_high[j]+1e-5)good=false;
  if(!std::isfinite(fit)||fit<0||fit>1000)good=false;
  if(s>>extra)good=false;
  double wall=std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
  if(!good||magic!="SGRIGHTCON4"||profile!=fingerprint||side!="R"||session.size()!=32||!std::all_of(session.begin(),session.end(),[](char c){return (c>='0'&&c<='9')||(c>='a'&&c<='f');})||!digits(seqstr)||!digits(gidstr)||!std::isfinite(stamp)||wall-stamp>.2||wall-stamp<-.1||!std::isfinite(sk_stamp)||wall-sk_stamp>.2||wall-sk_stamp<-.1||std::abs(sk_stamp-stamp)>.1||!digits(sk_seqstr)){++rejected;continue;}
  uint64_t seq,gid,sk_seq;try{seq=std::stoull(seqstr);gid=std::stoull(gidstr);sk_seq=std::stoull(sk_seqstr);}catch(...){++rejected;continue;}
  if(!seq||!sk_seq||gid!=expected||(in.seq&&(session!=in.session||gid!=in.gid||seq<=in.seq||stamp<in.stamp||sk_seq<=in.skeleton_seq||sk_stamp<in.skeleton_stamp))){++rejected;continue;}
  in.session=session;in.seq=seq;in.gid=gid;in.stamp=stamp;in.angles=values;in.ik=ik;in.fit_mm=fit;in.skeleton_stamp=sk_stamp;in.skeleton_seq=sk_seq;in.when=Clock::now();++accepted;
 }}
 ~Udp(){
#ifdef _WIN32
 if(fd!=INVALID_SOCKET)closesocket(fd);WSACleanup();
#else
 if(fd>=0)close(fd);
#endif
 }
};
using Json=nlohmann::json;
struct ControlRateReport {
 ControlRateStats stats;
 std::string path,reason="NOT_STARTED";
 uint64_t skipped_slots=0;
 explicit ControlRateReport(const std::string& p):path(p){}
 ~ControlRateReport(){
  try{
   Json j={{"target_hz",100},{"successful_calls",stats.calls},{"intervals",stats.positive_intervals},
           {"span_s",stats.span_s()},{"mean_hz",stats.mean_hz()},{"peak_hz",stats.peak_hz()},
           {"min_interval_ms",stats.positive_intervals?stats.min_interval_s*1000:0},
           {"max_interval_ms",stats.max_interval_s*1000},{"skipped_slots",skipped_slots},
           {"end_reason",reason},{"sample_sufficient",stats.positive_intervals>0},
           {"measurement","steady_clock entry timestamps of successful main-loop SetHandControl calls; excludes arming/enable/STOP calls; includes initial hold and J2 baseline"},
           {"peak_definition","1 / shortest positive adjacent-call interval; not serial frame rate or motor servo rate"}};
   std::cout<<std::fixed<<std::setprecision(3)<<"CONTROL_RATE target_hz=100 mean_hz="<<stats.mean_hz()
            <<" peak_hz="<<stats.peak_hz()<<" calls="<<stats.calls
            <<" min_interval_ms="<<(stats.positive_intervals?stats.min_interval_s*1000:0)
            <<" max_interval_ms="<<stats.max_interval_s*1000<<" skipped_slots="<<skipped_slots
            <<" sample_sufficient="<<(stats.positive_intervals?"true":"false")<<"\n"<<std::flush;
   std::ofstream out(path+"_rate.json");out<<j.dump(2)<<"\n";out.flush();
   if(!out)std::cerr<<"Could not save control rate report: "<<path<<"_rate.json\n";
  }catch(...){std::cerr<<"Could not finish control rate report\n";}
 }
};
static Settings read_settings(const std::string& path,Json& original){
 std::ifstream file(path,std::ios::binary);if(!file)throw std::runtime_error("Cannot read mapping config: "+path);std::string bytes((std::istreambuf_iterator<char>(file)),std::istreambuf_iterator<char>());original=Json::parse(bytes);Settings c;c.fingerprint=file_fingerprint(bytes);
 if(original.at("schema")!="SG100_RIGHT_CONSTRAINED_V4"||!original.at("glove_id").is_number_unsigned())throw std::runtime_error("Invalid config schema/glove_id");
 c.glove=original.at("glove_id").get<uint64_t>();if(!c.glove||c.glove>0xffffffffULL)throw std::runtime_error("Invalid glove ID");
 if(original.at("kp")!=10||original.at("ki")!=0||original.at("kd")!=0||original.at("output")!=.5||original.at("current_abort_A")!=1.0)throw std::runtime_error("This build fixes gains 10/0/0, output0.5 and config current_abort_A=1.0; effective policy 1A");
 c.tau=original.at("smoothing_tau_s").get<double>();if(!std::isfinite(c.tau)||c.tau<.02||c.tau>.2)throw std::runtime_error("Invalid smoothing tau");
 const auto& entries=original.at("joints");if(!entries.is_array()||entries.size()!=11)throw std::runtime_error("Need exactly 11 joints");
 for(int i=0;i<11;i++){
  const auto& j=entries[i];auto& m=c.joints[i];
  if(j.at("id")!=i+1)throw std::runtime_error("Invalid joint order");
  m.channels=j.at("channels").get<std::vector<int>>();m.weights=j.at("weights").get<std::vector<double>>();
  m.gain=j.at("gain").get<double>();m.low=j.at("min_deg").get<double>();m.high=j.at("max_deg").get<double>();m.speed=j.at("speed_deg_s").get<double>();m.tau=j.value("smoothing_tau_s",c.tau);m.threshold=j.at("boost_threshold_deg").get<double>();m.boost=j.at("boost_factor").get<double>();
  if(m.channels.empty()||m.channels.size()!=m.weights.size()||m.channels.size()>4||!std::isfinite(m.gain)||m.gain==0||std::abs(m.gain)>4||!std::isfinite(m.low)||!std::isfinite(m.high)||!std::isfinite(m.speed)||m.low<sdk_low[i]||m.high>sdk_high[i]||m.low>=m.high||m.low>0||(m.high<0&&i!=1)||m.speed<=0||m.speed>100||!std::isfinite(m.tau)||m.tau<.02||m.tau>.2||!std::isfinite(m.threshold)||!std::isfinite(m.boost)||m.boost<1||m.boost>2)throw std::runtime_error("Invalid fixed mapping J"+std::to_string(i+1));
  double sum=0;for(size_t k=0;k<m.channels.size();k++){if(m.channels[k]<20||m.channels[k]>=36||!std::isfinite(m.weights[k])||m.weights[k]<0)throw std::runtime_error("Invalid channels/weights");m.channels[k]-=20;sum+=m.weights[k];}if(std::abs(sum-1)>1e-9)throw std::runtime_error("Weights must sum to one");
 }

 if(c.joints[1].low!=-150||(c.joints[1].high!=-65&&c.joints[1].high!=-40))throw std::runtime_error("V4 requires J2 low=-150, high=-65 (or -40 for rollback)");
 return c;
}
static std::array<double,11> mapped(const Input& in,const Settings& c){
 std::array<double,11> out{};for(int i=0;i<11;i++){const auto& m=c.joints[i];double raw=0;for(size_t k=0;k<m.channels.size();k++)raw+=m.weights[k]*in.angles[m.channels[k]];double value=raw*m.gain*(raw>m.threshold?m.boost:1);out[i]=std::max(m.low,std::min(m.high,value));}for(int i=0;i<3;i++)out[i]=in.ik[i];return out;
}
static void advance(float* q,const std::array<double,11>& goal,const Settings& c,double dt){
 dt=std::max(0.,std::min(.05,dt));
 for(int i=0;i<11;i++){double alpha=1-std::exp(-dt/c.joints[i].tau);double delta=alpha*(goal[i]-q[i]),limit=c.joints[i].speed*dt;q[i]=float(std::max(c.joints[i].low,std::min(c.joints[i].high,q[i]+std::max(-limit,std::min(limit,delta)))));}
}
static std::string prefix(){
#ifdef _WIN32
 CreateDirectoryA("logs",nullptr);
#else
 mkdir("logs",0755);
#endif
 return "logs/right_constrained_"+std::to_string(std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::system_clock::now().time_since_epoch()).count());
}
int main(int argc,char** argv){
#ifdef _WIN32
 SetConsoleOutputCP(CP_UTF8);SetConsoleCtrlHandler(handler,TRUE);
#endif
 std::signal(SIGINT,signal_stop);std::signal(SIGTERM,signal_stop);
 ControlTimerResolution timer_resolution;
 try{
  std::string root,port="COM3",cfg="right_hand_constrained.json";bool execute=false,near_neutral=false;int udp_port=5019;double seconds=0;
  for(int i=1;i<argc;i++){std::string a=argv[i];if(a=="--sdk-root"&&i+1<argc)root=argv[++i];else if(a=="--port"&&i+1<argc)port=argv[++i];else if(a=="--config"&&i+1<argc)cfg=argv[++i];else if(a=="--udp-port"&&i+1<argc)udp_port=std::stoi(argv[++i]);else if(a=="--seconds"&&i+1<argc)seconds=std::stod(argv[++i]);else if(a=="--execute")execute=true;else if(a=="--near-neutral")near_neutral=true;else throw std::runtime_error("Unknown/incomplete argument: "+a);}
  if(udp_port<1024||udp_port>65535||!std::isfinite(seconds)||seconds<0||(seconds>0&&seconds<1)||seconds>600)throw std::runtime_error("Invalid port/duration (seconds0=unlimited or 1..600)");
  if(execute&&(!near_neutral||root.empty()))throw std::runtime_error("Execute requires --near-neutral and --sdk-root; no serial opened");
  Json config_json;Settings c=read_settings(cfg,config_json);
  if(execute){SG100AngleMapParams m{};auto l=LoadJointAngleMapFromSearchDir(root,SG100AngleMapHand::RIGHT,m);if(!l.success||l.source!=SG100AngleMapSource::V3||l.hand!=SG100AngleMapHand::RIGHT||l.joint_count!=11)throw std::runtime_error("Reviewed RIGHT v3 SDK map required");for(int i=0;i<11;i++)if(m[i].a!=sdk_a[i]||m[i].b!=0||m[i].min_angle!=sdk_low[i]||m[i].max_angle!=sdk_high[i])throw std::runtime_error("Unexpected SDK map J"+std::to_string(i+1));}
  std::cout<<(execute?"EXECUTE":"PREVIEW")<<": RIGHT fixed anatomical thumb IK + fixed finger mapping; kp10 ki0 kd0 output0.5; duration="<<seconds<<"s (0=UNLIMITED; Q=STOP); tracking error LOG ONLY; feedback envelope=SDK limits +/-5deg (J2 IK CONSTRAINT [-150,"<<c.joints[1].high<<"]; NO POST-IK OFFSET; per-joint current trip >=1A; NO current hold).\n";
  std::cout<<"CONTROL_SCHEDULE target_hz=100 period_ms=10; overrun=skip_slots; Windows_timer_1ms="<<timer_resolution.active<<"\n";
  for(int i=0;i<11;i++){const auto& m=c.joints[i];std::cout<<"J"<<i+1<<(i<3?" ANATOMICAL_IK":" FIXED_MAP")<<" command=["<<m.low<<","<<m.high<<"] slew="<<m.speed<<"deg/s\n";}
  std::cout<<"NO USER CALIBRATION / J2 STARTUP "<<c.joints[1].high<<"deg; POST-IK OFFSET 0deg; config="<<c.fingerprint<<"\n"<<std::flush;
  Udp udp(udp_port,c.glove,c);Input input;auto deadline=Clock::now()+std::chrono::seconds(20);
  std::cout<<"Waiting for RIGHT glove "<<c.glove<<" on 127.0.0.1:"<<udp_port<<"; no serial opened yet.\n"<<std::flush;
  while(!requested_stop()&&!input.fresh()&&Clock::now()<deadline){udp.poll(input);std::this_thread::sleep_for(std::chrono::milliseconds(5));}
  if(requested_stop()||!input.fresh())throw std::runtime_error("No fresh MANUS input; no serial opened");

  std::cout<<"STARTUP IK TARGET (not an enable command): "<<input.ik[0]<<" "<<input.ik[1]<<" "<<input.ik[2]<<" deg; following starts from zero through configured slew limits.\n"<<std::flush;auto path=prefix();std::ofstream csv(path+".csv"),result(path+"_result.txt"),metadata(path+".json");
  if(!csv||!result||!metadata)throw std::runtime_error("Cannot create logs; no serial opened");
  config_json["control_target_hz"]=100;config_json["control_period_ms"]=10;config_json["timing_clock"]="steady_clock";config_json["input_offset_deg"]=std::array<double,20>{};config_json["config_fingerprint"]=c.fingerprint;config_json["execute"]=execute;config_json["startup_ik_deg"]=input.ik;config_json["startup_skeleton_stamp"]=input.skeleton_stamp;config_json["source_session"]=input.session;config_json["duration_s"]=seconds;config_json["duration_unlimited"]=(seconds==0);config_json["initial_robot_targets_deg"]=std::array<double,11>{};config_json["effective_current_trip_A"]=1.0;config_json["effective_j2_offset_deg"]=0.0;config_json["j2_startup_baseline_deg"]=c.joints[1].high;config_json["j2_baseline_slew_deg_s"]=c.joints[1].speed;config_json["ik_fit_semantics"]="sender IK goal model fit; use report_constrained.py for final smoothed command model fit; neither is measured physical tip error";metadata<<config_json.dump(2);metadata.flush();if(!metadata)throw std::runtime_error("Metadata write failed");
  csv<<"elapsed_s,input_seq,input_age_ms,feedback_age_ms";
  for(int k=20;k<40;k++)csv<<",native40_"<<k;
  for(int i=1;i<=11;i++)csv<<",J"<<i<<"_goal,J"<<i<<"_target,J"<<i<<"_actual_mode7,J"<<i<<"_iq_A,J"<<i<<"_mode";csv<<",ik_q1_deg,ik_q2_deg,ik_q3_deg,ik_fit_mm,skeleton_seq,skeleton_age_ms,angle_source_s,skeleton_source_s,receiver_wall_s,phase,baseline_ready,control_call_monotonic_s,control_call_seq\n"<<std::setprecision(9);
  result<<(execute?"EXECUTE":"PREVIEW")<<" STARTED; no completion or stop confirmation yet\n"<<std::flush;
  std::cout<<"FILES: "<<path<<".csv / .json / _result.txt\n"<<std::flush;
  float q[11]{};
  if(!execute){
   q[1]=c.joints[1].high; // Preview starts at the completed baseline, not a physical enable.
   std::cout<<"PREVIEW ONLY: serial NOT opened; starts at J2="<<c.joints[1].high<<" completed baseline. Move fingers; targets shown in J1..J11 order.\n"<<std::flush;
   auto start=Clock::now(),last=start,report=start;ControlTicker ticker(start);
   while(!requested_stop()&&(seconds==0||std::chrono::duration<double>(Clock::now()-start).count()<seconds)){
    udp.poll(input);if(!input.fresh())throw std::runtime_error("MANUS stale during preview; restart receiver after restoring sender");
    auto now=Clock::now();auto goal=mapped(input,c);advance(q,goal,c,std::chrono::duration<double>(now-last).count());last=now;
    csv<<std::chrono::duration<double>(now-start).count()<<","<<input.seq<<","<<std::chrono::duration<double,std::milli>(now-input.when).count()<<",nan";for(double x:input.angles)csv<<","<<x;for(int i=0;i<11;i++)csv<<","<<goal[i]<<","<<q[i]<<",nan,nan,-1";for(double v:input.ik)csv<<","<<v;csv<<","<<input.fit_mm<<","<<input.skeleton_seq<<","<<(std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count()-input.skeleton_stamp)*1000<<","<<std::setprecision(17)<<input.stamp<<","<<input.skeleton_stamp<<","<<std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count()<<std::setprecision(9)<<",preview,1,nan,0\n";
    if(std::chrono::duration<double>(now-report).count()>=.2){std::cout<<"PREVIEW targets=";for(float v:q)std::cout<<v<<" ";std::cout<<"\n"<<std::flush;report=now;}
    ticker.wait();
   }
   result<<"PREVIEW ENDED; no serial opened\n";return 0;
  }
  ControlRateReport rates(path);
  Shared shared;shared.path=path;shared.profile=c.fingerprint;SG100Device hand("SG100_J2_CONSTRAINED_1A");SG100Config hcfg;hcfg.port=port;hcfg.baudrate=1000000;
  if(!hand.SetConfig(hcfg)||!hand.SetAngleMapHand(SG100AngleMapHand::RIGHT))throw std::runtime_error("Device config failed");
  hand.SetConfigSearchDir(root);if(!hand.ValidateAngleMap()||hand.GetWorkMode()!=WORK_MODE_PASSTHROUGH)throw std::runtime_error("Unexpected dispatcher/map");
  hand.RegisterHandStatusCallback([&](const Hand_Status_t& s){for(int i=0;i<11;i++)if(s.joints[i].id!=i+1||s.joints[i].mode>9){++shared.rejected;return;}std::lock_guard<std::mutex> lock(shared.mutex);for(int i=0;i<11;i++)shared.value.joints[i]=s.joints[i];++shared.value.seq;shared.value.when=Clock::now();shared.append_locked();});
  if(!hand.Init()||!hand.Start())throw std::runtime_error("Serial start failed");Session session{hand,shared,&result};
  try{
   if(!hand.SwitchToPassthroughMode())throw std::runtime_error("Palm pause ACK missing; no control sent");
   result<<"PALM PAUSED; direct queries must report all mode0 before resume\n"<<std::flush;
   direct_preflight(hand,result);udp.poll(input);if(requested_stop()||!input.fresh())throw std::runtime_error("MANUS stale/interrupted before STOP cache/resume");
   session.touched=true;auto before=shared.get().seq;auto stop=frame(nullptr,true);
   if(!hand.SetHandControl(stop)||!hand.SendPassthroughCommand(ADDR_PALM,CMD_REALTIME_CTRL,reinterpret_cast<const uint8_t*>(&stop),sizeof(stop))||!hand.SwitchToRealtimeMode())throw std::runtime_error("STOP cache/send or realtime resume failed");
   deadline=Clock::now()+std::chrono::seconds(3);unsigned count=0;uint64_t seen=before;auto since=Clock::now(),next=Clock::now();bool stopped=false;
   while(!requested_stop()&&Clock::now()<deadline){
    udp.poll(input);if(!input.fresh())throw std::runtime_error("MANUS stale while arming");
    if(Clock::now()>=next){hand.RequestHandStatus();next=Clock::now()+std::chrono::milliseconds(50);}
    auto f=shared.get();bool good=f.seq>before&&age(f)<.25&&complete_nonzero(f);for(int i=0;i<11;i++)good=good&&f.joints[i].mode==0&&std::abs(SG100_Quant::decodeCurQ(f.joints[i].cur_q))<1.0;
    if(f.seq>seen){seen=f.seq;if(good){if(!count)since=Clock::now();++count;}else count=0;}
    if(good&&count>=3&&std::chrono::duration<double>(Clock::now()-since).count()>=.1){stopped=true;break;}
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
   }
   if(requested_stop()||!stopped)throw std::runtime_error("All-STOP refreshed feedback not confirmed");
   udp.poll(input);if(!input.fresh())throw std::runtime_error("MANUS stale before enabling");result<<"PRE_ENABLE_IK_TARGET_DEG "<<input.ik[0]<<" "<<input.ik[1]<<" "<<input.ik[2]<<"; initial command stays zero, then rate-limited following\n"<<std::flush;
   std::cout<<"STARTUP STOP CONFIRMED. Enabling 11 joints at absolute zero; hold 2s, then J2-only ramp to "<<c.joints[1].high<<"deg at <="<<c.joints[1].speed<<"deg/s, then MANUS control. Q=STOP.\n"<<std::flush;
   shared.set_phase(1,true);before=shared.get().seq;if(!hand.SetHandControl(frame(q)))throw std::runtime_error("Enable rejected");
   auto start=Clock::now(),last=start,report=start;ControlTicker ticker(start);rates.reason="RUNNING";bool mode_seen=false,baseline_ready=false;uint64_t rows=0;Settings baseline_settings=c;baseline_settings.joints[1].high=0; // Startup path 0 -> configured J2 upper bound is separate from following bounds.
   while(!requested_stop()&&(seconds==0||std::chrono::duration<double>(Clock::now()-start).count()<seconds)){
    udp.poll(input);if(!input.fresh())throw std::runtime_error("MANUS timeout >250ms; STOP, no auto resume");
    auto now=Clock::now();double elapsed=std::chrono::duration<double>(now-start).count();auto f=shared.get();if(age(f)>.25)throw std::runtime_error("Hand feedback timeout >250ms");
    bool all7=f.seq>before;for(int i=0;i<11;i++)all7=all7&&f.joints[i].mode==7;
    if(all7)mode_seen=true;if((mode_seen&&!all7)||(!mode_seen&&elapsed>.25))throw std::runtime_error("All-mode7 confirmation missing/lost");
    auto protection=shared.guard_view();
    if(protection.trip){shared.remember_current(protection.frame,q,elapsed,input.seq,protection.joint);throw std::runtime_error("Current guard "+protection.reason+" J"+std::to_string(protection.joint));}
    for(int i=0;i<11;i++){
     if(f.joints[i].mode!=0&&f.joints[i].mode!=7)throw std::runtime_error("Unexpected mode J"+std::to_string(i+1));
     if(f.joints[i].mode==7&&(!std::isfinite(f.joints[i].position)||f.joints[i].position<sdk_low[i]-5||f.joints[i].position>sdk_high[i]+5)){
      std::ostringstream detail;detail<<std::setprecision(9)<<"ENVELOPE_TRIGGER J"<<i+1<<" elapsed_s="<<elapsed<<" actual_mode7_deg="<<f.joints[i].position<<" target_deg="<<q[i]<<" allowed_min="<<sdk_low[i]-5<<" allowed_max="<<sdk_high[i]+5<<" iq_A="<<SG100_Quant::decodeCurQ(f.joints[i].cur_q)<<" feedback_age_ms="<<age(f)*1000<<" feedback_seq="<<f.seq<<" enable_before_seq="<<before;
      std::cout<<detail.str()<<"\n"<<std::flush;result<<detail.str()<<"\n";
      for(int k=0;k<11;k++)result<<"TRIGGER_FRAME J"<<k+1<<" mode="<<int(f.joints[k].mode)<<" SDK_position_deg="<<std::setprecision(9)<<f.joints[k].position<<" target_deg="<<q[k]<<" iq_A="<<SG100_Quant::decodeCurQ(f.joints[k].cur_q)<<"\n";
      result.flush();throw std::runtime_error(detail.str());
     }
    }
    auto goal=mapped(input,c);double dt=std::chrono::duration<double>(now-last).count();last=now;
    int command_phase=1;
    if(mode_seen&&elapsed>=2){
     if(!baseline_ready){command_phase=4;shared.set_phase(4);std::array<double,11> baseline{};baseline[1]=c.joints[1].high;advance(q,baseline,baseline_settings,dt);if(std::abs(q[1]-c.joints[1].high)<.01){q[1]=c.joints[1].high;baseline_ready=true;std::cout<<"J2 BASELINE COMMAND READY: "<<q[1]<<" deg; following next cycle (not a feedback-settled assertion).\n";}}
     else{command_phase=2;shared.set_phase(2);advance(q,goal,c,dt);}
    }
    auto control_call=Clock::now();
    if(!hand.SetHandControl(frame(q)))throw std::runtime_error("Control enqueue failed");
    rates.stats.record(control_call);
    csv<<elapsed<<","<<input.seq<<","<<std::chrono::duration<double,std::milli>(now-input.when).count()<<","<<age(f)*1000;for(double v:input.angles)csv<<","<<v;
    for(int i=0;i<11;i++){csv<<","<<goal[i]<<","<<q[i]<<",";if(f.joints[i].mode==7)csv<<f.joints[i].position;else csv<<"nan";csv<<","<<SG100_Quant::decodeCurQ(f.joints[i].cur_q)<<","<<int(f.joints[i].mode);}for(double v:input.ik)csv<<","<<v;csv<<","<<input.fit_mm<<","<<input.skeleton_seq<<","<<(std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count()-input.skeleton_stamp)*1000<<","<<std::setprecision(17)<<input.stamp<<","<<input.skeleton_stamp<<","<<std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count()<<std::setprecision(9)<<","<<phase_name(command_phase)<<","<<baseline_ready<<","<<std::setprecision(17)<<std::chrono::duration<double>(control_call.time_since_epoch()).count()<<","<<rates.stats.calls<<std::setprecision(9)<<"\n";csv.flush();if(!csv)throw std::runtime_error("CSV write failed");++rows;
    if(std::chrono::duration<double>(now-report).count()>=.5){std::cout<<"LIVE t="<<elapsed<<" targets=";for(float v:q)std::cout<<std::fixed<<std::setprecision(1)<<v<<" ";std::cout<<" feedback_age_ms="<<age(f)*1000<<" ik_fit_mm="<<input.fit_mm<<" input_seq="<<input.seq<<" J4_goal/target/actual="<<goal[3]<<"/"<<q[3]<<"/"<<f.joints[3].position<<" J2_IK/goal/target="<<input.ik[1]<<"/"<<goal[1]<<"/"<<q[1]<<" baseline_ready="<<baseline_ready<<" angle_source_age_ms="<<(std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count()-input.stamp)*1000<<"\n"<<std::flush;report=now;}
    ticker.wait();rates.skipped_slots=ticker.skipped_slots;
   }
   std::cout<<"END_REASON: "<<(requested_stop()?"USER_STOP":"DURATION_COMPLETED")<<" configured_seconds="<<seconds<<"\n"<<std::flush;
   result<<(requested_stop()?"USER_STOP":"DURATION_COMPLETED")<<" rows="<<rows<<" accepted="<<udp.accepted<<" rejected="<<udp.rejected<<"\n"<<std::flush;
   shared.end_reason=requested_stop()?"USER_STOP":"DURATION_COMPLETED";rates.reason=shared.end_reason;if(!session.finish())return 8;std::cout<<"RIGHT HAND SESSION ENDED: all STOP; movement fidelity requires physical observation.\n";return 0;
  }catch(const std::exception& e){shared.end_reason=std::string("ABORT: ")+e.what();rates.reason=shared.end_reason;session.finish();throw;}
 }catch(const std::exception& e){std::cerr<<"ABORT: "<<e.what()<<"\n";return requested_stop()?130:10;}
}
