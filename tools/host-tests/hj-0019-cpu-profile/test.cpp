// hj-0019 host test: the sampler's writer on a real host thread, with short windows (one scenario per process,
// since the writer starts once). SCENARIO 1 sampling to the window's end, 2 no render thread, 3 the file full,
// 4 no folder, 5 a build without the sampler.
#define getprogname kebab_test_progname
#include <cstdlib>
extern "C" const char *kebab_test_progname(void) {return "backboardd";}
#include "NativeMetalCpuProfile.h"
#include <cassert>
#include <string>
#include <vector>
using namespace houji_cpu_profile;

static std::atomic<bool> stop{false};
static void spin(uint64_t us) {const uint64_t end=micros()+us;volatile uint64_t x=0;while(micros()<end)x++;}
static void *render(void *) {
 pthread_setname_np("com.apple.coreanimation.render-server");
 windowOpen();
 while(!stop.load()) {
  {Scope draw(Draw);spin(3000);}
  usleep(2000);                           // encoding phase, waiting
 }
 return nullptr;
}
static std::string slurp(const std::string &p) {
 std::string s;FILE *f=fopen(p.c_str(),"rb");if(!f)return s;char b[4096];size_t n;
 while((n=fread(b,1,sizeof b,f))>0)s.append(b,n);fclose(f);return s;
}
static void wait_state(uint32_t want,int seconds) {
 for(int i=0;i<seconds*100 && state.load()!=want;i++)usleep(10000);
 if(state.load()!=want){fprintf(stderr,"state %u, wanted %u\n",state.load(),want);abort();}
}
static std::vector<std::string> split_rows() {
 char text[512];const size_t n=rows(text,sizeof text);assert(n==strlen(text));
 std::vector<std::string> out;std::string cur;
 for(size_t i=0;i<n;i++){if(text[i]=='\n'){out.push_back(cur);cur.clear();}else cur+=text[i];}
 assert(cur.empty());
 for(auto &r:out)assert(r.size()<=90);
 return out;
}
int main(int argc,char **argv) {
 assert(argc==2);std::string dir=argv[1];
#if SCENARIO==1
 // a long folder: five pieces would be needed past 320 characters; this one takes three
 std::string deep=dir+"/"+std::string(90,'a')+"/"+std::string(60,'b')+"/m2v";
 assert(deep.size()>160 && deep.size()<=240);
 assert(system(("mkdir -p '"+deep+"'").c_str())==0);
 assert(split_rows().size()==1 && split_rows()[0]=="PF st0 n0 d0 dr0 b0k");
 start(deep.c_str());
 wait_state(Waiting,2);
 pthread_t t;assert(!pthread_create(&t,nullptr,render,nullptr));
 wait_state(Sampling,2);
 wait_state(Done,5);
 stop.store(true);pthread_join(t,nullptr);
 const std::string file=slurp(deep+"/cpu-profile.log");
 assert(file.rfind("HOUJI_CPU_PROFILE_V1\tperiod-us=10000\tduration-us=400000\t",0)==0);
 size_t s_lines=0,draw=0;
 for(size_t at=0;(at=file.find("\nS\t",at))!=std::string::npos;at++) {
  s_lines++;
  // the phase is the fifth field
  size_t f=at+1;for(int k=0;k<4;k++)f=file.find('\t',f)+1;
  if(file[f]=='3' && file[f+1]=='\t')draw++;
 }
 const auto r=split_rows();
 unsigned st;unsigned long long n,d,dr,b;
 assert(sscanf(r[0].c_str(),"PF st%u n%llu d%llu dr%llu b%lluk",&st,&n,&d,&dr,&b)==5);
 fprintf(stderr,"samples %llu draw %llu running %llu kB %llu; file %zu bytes, %zu S lines, %zu draw\n",n,d,dr,b,file.size(),s_lines,draw);
 assert(st==Done && n==s_lines && d==draw && n>=20 && n<=60);
 assert(d>0 && d<n && dr<=d && dr*2>d);
 assert(bytesWritten.load()==file.size() && b==file.size()>>10);
 std::string back;
 assert(r.size()==1+(deep.size()+79)/80);
 for(size_t i=1;i<r.size();i++){std::string head="PD"+std::to_string(i-1)+" ";assert(r[i].rfind(head,0)==0);back+=r[i].substr(head.size());}
 assert(back==deep);
#elif SCENARIO==2
 start(dir.c_str());
 wait_state(Waiting,2);
 wait_state(NoThread,5);
 const auto r=split_rows();
 assert(r[0]=="PF st6 n0 d0 dr0 b0k" || r[0].rfind("PF st6 n0 d0 dr0 b",0)==0);
 assert(r.size()==2 && r[1]=="PD0 "+dir);
#elif SCENARIO==3
 start(dir.c_str());
 pthread_t t;assert(!pthread_create(&t,nullptr,render,nullptr));
 wait_state(Full,5);
 stop.store(true);pthread_join(t,nullptr);
 assert(bytesWritten.load()<=HOUJI_CPU_PROFILE_BYTES && slurp(dir+"/cpu-profile.log").size()==bytesWritten.load());
#elif SCENARIO==4
 start((dir+"/not-there").c_str());
 wait_state(NoFile,2);
 assert(split_rows()[0]=="PF st7 n0 d0 dr0 b0k");
#elif SCENARIO==5
 char text[64]="x";assert(rows(text,sizeof text)==0 && text[0]==0);
 start(dir.c_str());usleep(100000);assert(state.load()==Off && !enabled.load());
#endif
 printf("scenario %d passed\n",SCENARIO);
 return 0;
}
