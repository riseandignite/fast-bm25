// Single-caller ranking on a compacted snapshot. Prepared words enter both timers.
#include "walk.hpp"
#include <time.h>
#include <random>
#include <cfenv>
#include <filesystem>
using namespace ip;
namespace review {
constexpr u32 N=1000000;
constexpr u8 identity[16]={0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15};
string readfile(const char *file) {
    std::ifstream input(file,std::ios::binary);
    must(input.good(),"file");
    return string(std::istreambuf_iterator<char>(input),{});
}

struct Word {vector<Posting> src; u32 df=0;u64 split=0;};
struct Index {
    Image orig,split; Store db;
    std::unordered_map<Text,Word> dict;
    string raw;
    u64 packed=0,overflows=0;
    void storePair(Word &w) {
        auto &raw=split.data;
        u32 df=u32(w.src.size()), n=0, p=0;
        bool dense=whole(N,df);
        u64 offset=raw.size(), span=code_bytes(N,df);
        u64 plane=dense?block_count(N)*128:0;
        raw.resize(offset+span+plane,0);
        packed+=plane;
        w.split=offset+plane;
        for(auto [id,tf,length]:w.src) {
            u64 numerator=150ull*tf*orig.total0;
            u64 denominator=(10ull*tf+3)*orig.total0+9ull*length*N;
            u32 bound=(numerator+denominator-1)/denominator;
            u32 freq=std::min(15u,u32(tf));
            must(bound>=1&&bound<=15,"ceiling");
            if(dense) {
                while(p<=id/256) put(raw.data()+offset+2*plane+4*p++,n);
                // In each group of 32 documents, pair d with d+16. One
                // vector lookup now emits documents 0..15 and one 16..31.
                // The frequency block and escape ranks keep document order.
                const u32 byte=(id/32)*16+(id&15);
                raw[offset+byte]|=char(bound<<(4*((id>>4)&1)));
                raw[w.split+id/2]|=char(freq<<(4*(id%2)));
            } else {
                // Only the document occupies 24 bits. Two independent fields fit.
                put(raw.data()+offset,id|(freq<<24)|(bound<<28));
                offset+=4;
            }
            if(freq==15) {pack(raw,u16(tf)); n++;}
        }
        if(dense) while(p<block_count(N)) put(raw.data()+offset+2*plane+4*p++,n);
        overflows+=n;
    }
    void ingest(const char* filename,bool pair){
        std::ifstream f(filename,std::ios::binary|std::ios::ate);
        must(f.good(),"file open");
        raw.resize(f.tellg());f.seekg(0);f.read(raw.data(),raw.size());must(f.good(),"file read");
        Reader cur{raw};must(cur.get<u32>()==N,"doc count");
        db.n=N;db.acl.assign(N,100);db.base.tomb.assign((N+7)/8,0);
        dict.reserve(1400000);
        u64 tokens=0,pairs=0;
        orig.lengths.reserve(N);
        for(u32 d=0;d<N;++d){
            Text text=cur.token();u32 length=text.empty()?0:1+std::count(text.begin(),text.end(),' ');
            must(length<=UINT16_MAX,"length");
            orig.lengths.push_back(u16(length)); tokens+=length;
            u32 count=0;
            while(!text.empty()){
                auto pos=text.find(' ');auto w=text.substr(0,pos);must(!w.empty(),"word");
                auto &word=dict[w];
                if(word.src.empty()||word.src.back().doc!=d){
                    word.src.push_back({d,1,u16(length)});++pairs;
                }else ++word.src.back().tf;
                ++count;
                if(pos==Text::npos)break;
                text.remove_prefix(pos+1);
            }
            must(length==count,"token length");
        }
        must(cur.left.empty() && tokens==60550778,"corpus mismatch");
        orig.prepare(N,tokens);
        if(pair){split.n=N;split.total0=tokens;split.lengths=orig.lengths;}
        auto &im=pair?split:orig;
        im.data.reserve(4*pairs+64ull*1024*1024);
        vector<Text> ordered;ordered.reserve(dict.size());
        for(auto& w:dict)ordered.push_back(w.first);
        std::sort(ordered.begin(),ordered.end());
        for(auto w:ordered){
            auto &word=dict.at(w);word.df=u32(word.src.size());
            if(pair)storePair(word);
            else {word.split=orig.data.size();orig.append(word.src);}
            vector<Posting>().swap(word.src);
        }
        std::cout<<"N="<<N<<" tokens="<<tokens<<" vocab="<<dict.size()<<" postings="<<pairs<<" posting_bytes="<<im.data.size()<<" sha256="<<hex(sha(im.data))<<"\n";
    }
};
struct Counts {u32 before=0,after=0,tables=0;};
template<bool Pair, bool Early, bool Stale, bool Saturate, bool Track>
[[gnu::noinline]] void screen(const Store& db,const Image &im, const Version& v, Walk &w, Leaders &leader, Counts& cnt){
    constexpr bool Mask=false;
    auto &q=w;
    if(w.lists.empty())return;
    if constexpr(Track)cnt.tables++;
    const double r=std::min(1.,(double(im.total0)/N)/q.mean);
    double cap=0.;
    for(auto &c:w.lists)cap+=c.repeat*c.idf*2.2;
    must(q.sequence.size()<250 && cap>0,"domain");
    const double scale=(254.-q.sequence.size())/cap;
    u32 total=0;
    for(auto &c:w.lists){
        c.table[0]=0;
        for(u32 z=1;z<=15;++z) {
            const double mx=Pair?2.2*c.idf*std::min(1.,z/(15.*r)):2.2*c.idf*z/(15.*r+(1.-r)*z);
            u32 b=Mask?1u:u32(std::ceil(mx*scale*(1.+0x1p-38)))*c.repeat;
            must(b>0&&b<=255,"bounds");
            c.table[z]=b;
        }
        total+=c.table[15];
    }
    must(total<=255,"possible wrap");
    double anchor=0.;
    for(u32 first=0;first<N;first+=256){
        alignas(16) u8 sum[256]={};
        const auto end=std::min(N,first+256);
        const auto kth=leader.cut();
        if constexpr(!Early) {
            static_assert(!Pair);
            if(first==0 || kth<=0.){
                for(auto& c:w.lists)if(!c.dense())c.add_sparse<false>(end,false,sum,nullptr);
                for(auto d=first;d<end;++d){
                    if constexpr(Track) if(!(v.tomb[d>>3]&(1u<<(d%8)))) ++cnt.before;
                    w.exact<false>(im,v.tomb,db.acl,d,leader,nullptr,true);
                }
                continue;
            }
        }
        if constexpr(Stale) {if(kth>=anchor*1.125)anchor=kth;}
        const auto t=Stale?anchor:kth;
        // A large overlay score can exceed even a u32 after scaling. Check before narrowing.
        const double safe=std::ceil((t*scale)*(1.-0x1p-38));
        if(safe>double(total))break;
        const u32 target=std::max(1u,u32(safe));
        for(auto &c:w.lists){
            if(c.dense()){
                const auto *p=reinterpret_cast<const u8*>(c.src)-(Pair?block_count(N)*128:0)+first/2;
                const auto lut=vld1q_u8(c.table);
                for(u32 j=0;j<256;j+=32) {
                    const auto raw=vld1q_u8(p+j/2);
                    const auto x=vqtbl1q_u8(lut,vandq_u8(raw,vdupq_n_u8(15)));
                    const auto y=vqtbl1q_u8(lut,vshrq_n_u8(raw,4));
                    vst1q_u8(sum+j,Saturate?vqaddq_u8(vld1q_u8(sum+j),x):vaddq_u8(vld1q_u8(sum+j),x));
                    vst1q_u8(sum+j+16,Saturate?vqaddq_u8(vld1q_u8(sum+j+16),y):vaddq_u8(vld1q_u8(sum+j+16),y));
                }
            }else if constexpr(!Pair){
                c.add_sparse<false>(end,true,sum,nullptr);
            }else{
                while(c.pos<c.df && (c.next&doc_mask)<end){
                    auto d=c.next&255;
                    c.scratch->record[d]=c.next&0xfffffff;
                    if(((c.next>>24)&15)==15)c.scratch->escape[d]=c.ordinal++;
                    sum[d]+=c.table[c.next>>28];
                    if(++c.pos<c.df)c.next=load<u32>(c.src+4*c.pos);
                }
            }
        }
        for(u32 j=0;j<256;j+=16){
            const auto eq=vcgeq_u8(vld1q_u8(sum+j),vdupq_n_u8(target));
            u64 bits=vget_lane_u64(vreinterpret_u64_u8(vshrn_n_u16(vreinterpretq_u16_u8(eq),4)),0);
            while(bits){
                const auto k=std::countr_zero(bits)/4;
                bits&=~(15ull<<(4*k));
                const u32 d=first+j+k;
                must(d<end,"tail");
                if(v.tomb[d>>3]&(1u<<(d%8)))continue;
                must(db.acl[d]<=100,"permission");
                
                if constexpr(Track) {if(kth>0.)++cnt.after;else ++cnt.before;}
                const auto factor=norm_for(im.lengths[d],q.mean);
                double value=0.;
                for(auto i:w.sequence) {
                    const auto &c=w.lists[i];
                    const auto tf=c.frequency<false>(d,Pair?identity:im.ladder.dec.data()+16*im.lengths[d],nullptr);
                    if(tf)value+=gain(c.idf,tf,factor);
                }
                leader.offer(d,1,value);
            }
        }
    }
    return;
}
// Matched control with the old dynamic scale and optional early suppression.
template<bool Early,bool Every,bool Track>
[[gnu::noinline]] void dynamic(const Store& db,const Image& im,const Version& v,Walk& w,Leaders& leader,Counts& cnt) {
    if(Early && w.lists.empty())return;
    const double ratio=std::min(1.,(double(im.total0)/N)/w.mean);
    double anchor=0.;
    alignas(16) u8 sums[256];
    for(u32 first=0;first<N;first+=256){
        const u32 end=std::min(N,first+256);
        const double kth=leader.cut();
        if((first || Early) && kth>0. && (Every?kth>anchor:(!anchor || kth>=anchor*1.125))){
            must(w.refresh(ratio,kth),"dynamic domain");anchor=kth;
            if constexpr(Track)++cnt.tables;
        }
        if(Early && !first && !anchor)for(auto& c:w.lists) {
            c.table[0]=0;std::memset(c.table+1,255,15);
        }
        bool bounded=Early||anchor!=0.;
        if(bounded)std::memset(sums,0,256);
        for(auto &c:w.lists){
            if(c.dense()){if(bounded)c.add_packed(first,sums);}
            else c.add_sparse<false>(end,bounded,sums,nullptr);
        }
        if(!bounded){
            for(u32 d=first;d<end;++d){
                if constexpr(Track) if(!(v.tomb[d>>3]&(1u<<(d%8))))++cnt.before;
                w.exact<false>(im,v.tomb,db.acl,d,leader,nullptr,true);
            }
            continue;
        }
        for(u32 j=0;j<256;j+=16){
            const auto match=vceqq_u8(vld1q_u8(sums+j),vdupq_n_u8(255));
            u64 mask=vget_lane_u64(vreinterpret_u64_u8(vshrn_n_u16(vreinterpretq_u16_u8(match),4)),0);
            while(mask){
                const auto shift=std::countr_zero(mask)&~3;mask&=~(15ull<<shift);
                const u32 d=first+j+u32(shift/4);
                must(d<end,"dynamic padding");
                if constexpr(Track) if(!(v.tomb[d>>3]&(1u<<(d%8)))){if(anchor)++cnt.after;else ++cnt.before;}
                w.exact<false>(im,v.tomb,db.acl,d,leader,nullptr,false);
            }
        }
    }
}

enum Variant{One,Pair,Stock,Early};
template<Variant M>
[[gnu::noinline]] Winners run(const Index& index,const Query& query) {
    const auto &im=M==Pair?index.split:index.orig;
    const auto &db=index.db;
    // Input is prepared words. Dictionary lookup, deduplication, IDF, table generation and exact rescoring are timed.
    Walk w;w.mean=double(im.total0)/N;
    struct Key{Text text;const Word* entry;u32 copies;};
    vector<Key> uniq;uniq.reserve(query.tokens.size());
    w.sequence.reserve(query.tokens.size());u32 sparse=0;
    for(auto word:query.tokens){
        u32 i=0;
        while(i<uniq.size()&&uniq[i].text!=word)++i;
        if(i==uniq.size()){
            auto at=index.dict.find(word);if(at==index.dict.end())continue;
            auto &entry=at->second;
            uniq.push_back({word,&entry,0});sparse+=!whole(N,entry.df);
        }
        ++uniq[i].copies;w.sequence.push_back(i);
    }
    w.lists.resize(uniq.size());w.buffers.resize(sparse);
    u32 j=0;
    for(u32 i=0;i<uniq.size();++i) {
        const auto &key=uniq[i];const auto& ent=*key.entry;
        const double idf=std::log((N+1.)/(ent.df+.5));
        auto *b=whole(N,ent.df)?nullptr:&w.buffers[j++];
        w.lists[i].start(im,ent.split,ent.df,key.copies,idf,b);
    }
    Winners results{};Leaders best{results};Counts cnt{};
    if constexpr(M==Stock) w.run<false>(im,db.base.tomb,db.acl,best,nullptr);
    else if constexpr(M==Early) dynamic<true,false,false>(db,im,db.base,w,best,cnt);
    else screen<M==Pair,true,false,false,false>(db,im,db.base,w,best,cnt);
    return results;
}
template<Variant M>
void collect(const Index& idx,char** argv) {
    const string words=readfile(argv[2]); Reader req{words};vector<Query> qs;
    while(!req.left.empty())qs.emplace_back(req);
    string schedule=readfile(argv[3]);Reader order{schedule};
    const u32 n=order.get<u32>(),warm=order.get<u32>(),reps=order.get<u32>();
    must(n==qs.size()&&warm&&reps,"schedule");
    std::vector<Winners> refs(n);
    string log;log.reserve(n*reps*140);
    for(u32 p=0;p<warm+reps;++p){
        vector<u8> have(n);
        for(u32 s=0;s<n;++s){
            auto q=order.get<u32>();must(q<n&&!have[q]++,"ordering");
            const auto now=monotonic_ns();
            auto result=run<M>(idx,qs[q]);
            const u64 ns=monotonic_ns()-now;
            if(!p)refs[q]=result;
            else {
                must(result.n==refs[q].n,"size");
                for(u32 i=0;i<result.n;++i)must(result.values[i].id==refs[q].values[i].id&&result.values[i].score==refs[q].values[i].score,"repeated answers");
            }
            if(p<warm)continue;
            pack(log,q);pack(log,u32(p-warm));pack(log,ns);pack(log,result.n);
            for(u32 i=0;i<10;++i){pack(log,i<result.n?u32(result.values[i].id):0u); pack(log,i<result.n?result.values[i].score:0.);}
        }
    }
    must(order.left.empty()&&log.size()==n*reps*140,"output");
    std::ofstream(argv[5],std::ios::binary).write(log.data(),log.size());
}
}
int main(int argc,char **argv){
    if(argc!=6||!std::getenv("TENTH_DRIVER"))return 1;
    try{
        using namespace review;
        must(std::fegetround()==FE_TONEAREST && !std::filesystem::exists(argv[5]),"environment or existing file");
        Index index;string name=argv[4];
        auto t0=monotonic_ns();index.ingest(argv[1],name=="pair");
        std::cout<<name<<" build_ns="<<monotonic_ns()-t0<<"\n";
        if(name=="one")collect<One>(index,argv);
        else if(name=="pair")collect<Pair>(index,argv);
        else if(name=="stock")collect<Stock>(index,argv);
        else if(name=="early")collect<Early>(index,argv);
        else throw std::logic_error("unknown mode");
    }catch(std::exception const& e){std::cerr<<e.what()<<"\n";return 1;}
}
