// kebab hj-0021: the encoding thread's queue alone, under load, on the Mac. queue_test.py builds it with the frontend's queue part
// (between "kebab hj-0021 queue begin" and "end") as queue.inc. Exit status 0 only if every check holds; a hang ends in SIGALRM.
#import <Foundation/Foundation.h>
#include <array>
#include <atomic>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <mach/mach.h>
#include <memory>
#include <mutex>
#include <pthread.h>
#include <random>
#include <thread>
#include <time.h>
#include <unistd.h>
#include <vector>
#include "queue.inc"
namespace encode_thread {
static bool enabled() {return true;}
}

static const int kProducers=4;
static const uint64_t kCalls=200000;
static uint64_t gNext[kProducers];          // written only by the encoding thread
static std::atomic<uint64_t> gRan[kProducers];
static std::atomic<uint64_t> gQueued{0};      // calls handed to later() from callers
static std::atomic<int> gFailures{0};
static std::atomic<int> gOutOfOrder{0},gOffThread{0},gOverfull{0};

static void fail(const char *what) {
 if(gFailures++<8)fprintf(stderr,"FAIL: %s\n",what);
}

static void call(dispatch_block_t block) {gQueued++;encode_thread::later(block);}

// One caller: numbered calls, hand-overs at random, command buffers waited on, and whole-queue waits.
static void producer(int id,unsigned seed) {
 std::mt19937 rng(seed);
 for(uint64_t seq=0;seq<kCalls;seq++) {
  call(^{
   if(!encode_thread::tOnThread)gOffThread++;
   if(gNext[id]!=seq)gOutOfOrder++;
   gNext[id]=seq+1;gRan[id]++;
  });
  if(encode_thread::tBatch && encode_thread::tBatch->calls.size()>=64)gOverfull++;
  const unsigned r=rng()%1000;
  if(r<20)encode_thread::handOver(encode_thread::End);
  else if(r<25) {
   auto submitted=std::make_shared<std::atomic<bool>>(false);
   call(^{submitted->store(true);});
   encode_thread::handOver(encode_thread::Commit);
   encode_thread::wait(^bool{return submitted->load();});
   if(!submitted->load())fail("a command buffer's wait returned before its submission ran");
  } else if(r<27) {
   encode_thread::wait(nil);
   if(gRan[id].load()!=seq+1)fail("a whole-queue wait returned before this caller's calls ran");
  }
 }
 encode_thread::wait(nil);
 if(gRan[id].load()!=kCalls)fail("a caller's calls did not all run once");
}

int main() {
 alarm(60);
 @autoreleasepool {
  // 1. Four callers at once.
  std::vector<std::thread> threads;
  for(int i=0;i<kProducers;i++)threads.emplace_back(producer,i,1234u+i);
  for(auto &t:threads)t.join();
  if(gOutOfOrder)fail("a caller's calls ran out of order");
  if(gOffThread)fail("a call ran off the encoding thread");
  if(gOverfull)fail("a batch held 64 calls without being handed over");

  // 2. A wait on a command buffer whose submission another thread hands over later.
  for(int i=0;i<2000;i++) {
   auto submitted=std::make_shared<std::atomic<bool>>(false);
   std::thread other([submitted]{
    if(rand()%2)usleep(rand()%200);
    call(^{submitted->store(true);});
    encode_thread::handOver(encode_thread::Commit);
   });
   encode_thread::wait(^bool{return submitted->load();});
   if(!submitted->load())fail("a wait on another thread's command buffer returned early");
   other.join();
  }

  // 3. On the thread itself: a call runs at once, and a wait returns at once.
  __block bool nestedRan=false,nestedAtOnce=false;
  call(^{
   __block bool inner=false;
   encode_thread::later(^{inner=true;});
   nestedAtOnce=inner;
   encode_thread::wait(nil);
   encode_thread::wait(^bool{return false;});
   nestedRan=true;
  });
  encode_thread::wait(nil);
  if(!nestedRan || !nestedAtOnce)fail("a call made on the thread did not run at once");

  // 4. Every call handed over ran once.
  encode_thread::wait(nil);
  const auto &c=encode_thread::gCounts;
  if(c.calls.load()!=gQueued.load())fail("the thread ran a different number of calls than were handed over");
  if(c.cpuUs.load()==0 || c.cpuUs.load()>c.wallUs.load()+c.batches.load())fail("the thread's CPU time is not counted, or exceeds its wall time");

  // 5. The priority: a fixed-priority caller's policy is taken, or the refusal counted (macOS may refuse it to us).
  const char *priority="not tried";
  std::thread fixed([&]{
   sched_param param{};param.sched_priority=31;
   if(pthread_setschedparam(pthread_self(),SCHED_RR,&param)){priority="SCHED_RR refused to this test by the host";return;}
   call(^{});
   encode_thread::handOver(encode_thread::End);
   encode_thread::wait(nil);
   if(c.policy.load()==SCHED_RR && c.priority.load()==31)priority="SCHED_RR 31 taken";
   else if(c.refused.load())priority="SCHED_RR 31 refused to the thread (counted)";
   else {priority="neither taken nor counted";fail("a fixed-priority caller's policy was neither taken nor refused");}
  });
  fixed.join();

  printf("cpu %llu of wall %llu ms; calls %llu, batches %llu (at 64: %llu, at an end: %llu, at a commit: %llu), waits %llu (waited %llu, longest %llu us), deepest %llu; priority: %s\n",
         (unsigned long long)(c.cpuUs.load()/1000),(unsigned long long)(c.wallUs.load()/1000),
         (unsigned long long)c.calls.load(),(unsigned long long)c.batches.load(),(unsigned long long)c.full.load(),(unsigned long long)c.ends.load(),
         (unsigned long long)c.commits.load(),(unsigned long long)c.drains.load(),(unsigned long long)c.waited.load(),
         (unsigned long long)c.longestWaitUs.load(),(unsigned long long)c.deepest.load(),priority);
 }
 if(gFailures){printf("FAIL (%d)\n",gFailures.load());return 1;}
 printf("PASS\n");
 return 0;
}
