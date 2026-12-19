#include <thread>
#include <barrier>
#include <atomic>
namespace review {
void collect(const Index& idx,char** argv) {
    const string words=readfile(argv[2]); Reader req{words}; vector<Query> qs;
    while(!req.left.empty()) qs.emplace_back(req);
    const string bytes=readfile("plan.bin"); Reader plan{bytes};
    const u32 n=plan.get<u32>(); must(n==qs.size(),"panel");
    vector<Winners> refs(n);
    for(auto& r:refs) {
        r.n=plan.get<u32>();
        for(u32 j=0;j<10;j++) { r.values[j].id=plan.get<u32>(); r.values[j].score=plan.get<double>(); }
    }
    auto call=[&](u32 q,bool real) {
        auto t=monotonic_ns();
        auto out=real?search(idx,qs[q]):refs[q];
        u64 ns=monotonic_ns()-t;
        const auto& ref=refs[q];
        must(out.n==ref.n,"result count");
        for(u32 j=0;j<ref.n;++j)
            must(out.values[j].id==ref.values[j].id && out.values[j].score==ref.values[j].score,"answer");
        return ns;
    };
    auto barrier=[](const char* name) {
        std::cout<<"SAMPLE "<<name<<std::endl;
        string line;
        must(bool(std::getline(std::cin,line))&&line=="go","barrier");
    };
    for(u32 i=0;i<3*n;i++) call(plan.get<u32>(),true);
    for(u32 w=0;w<12;w++) {
        u32 c=plan.get<u32>(),real=plan.get<u32>(),m=plan.get<u32>();
        vector<u32> ids(m); for(auto& q:ids)q=plan.get<u32>();
        vector<u64> times(m);
        std::atomic<u32> next{0}; std::barrier gate(c+1); vector<std::thread> workers;
        for(u32 k=0;k<c;k++) workers.emplace_back([&,k] {
            for(u32 i=k;i<n;i+=c)call(ids[i],true);
            gate.arrive_and_wait(); gate.arrive_and_wait();
            for(;;) {
                u32 i=next.fetch_add(1,std::memory_order_relaxed);
                if(i>=m)break;
                times[i]=call(ids[i],real);
            }
            gate.arrive_and_wait();
        });
        gate.arrive_and_wait(); barrier("start");
        auto t=monotonic_ns();
        gate.arrive_and_wait(); gate.arrive_and_wait();
        auto elapsed=monotonic_ns()-t;
        barrier("end");
        for(auto& th:workers)th.join();
        std::ofstream f("w"+std::to_string(w)+".bin",std::ios::binary);
        f.write((const char*)&elapsed,8); f.write((const char*)times.data(),8*m);
        f.close(); must(f.good(),"write");
    }
    must(plan.left.empty(),"trailing plan");
}
}
