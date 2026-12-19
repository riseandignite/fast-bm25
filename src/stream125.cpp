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

// Up to 20 document bits at this benchmark scale. Eight bits for raw
// frequency in a sparse row. A secondary list preserves larger values.
static_assert(N<=(1u<<20));
constexpr u32 idmask=(1u<<20)-1;
constexpr u32 cutoff=125001u;
struct Word {vector<Posting> src; u32 df=0;u64 split=0;};
struct Index {
    Image orig,split; Store db;
    std::unordered_map<Text,Word> dict;
    string raw;
    u64 packed=0,overflows=0;
    void storePair(Word &w) {
        auto &raw=split.data;
        u32 df=u32(w.src.size());
        bool dense=df>=cutoff;
        const size_t bytes=dense?size_t(block_count(N))*128:0;
        while (dense && raw.size()%64) raw.push_back(0);
        const size_t offset=raw.size();
        w.split=offset;
        raw.resize(offset+(dense?bytes*2:4ull*df),0);
        u32 pos=0,n=0;
        const auto ext=raw.size();
        pack(raw,u32(0));
        for(auto [id,tf,length]:w.src){
            u64 numerator=150ull*tf*orig.total0;
            u64 denominator=(10ull*tf+3)*orig.total0+9ull*length*N;
            u32 bound=(numerator+denominator-1)/denominator;
            must(bound>=1 && bound<=15 && tf,"range");
            if(dense){
                raw[offset+(id>>5)*16+(id&15)]|=char(bound<<(4*((id>>4)&1)));
                raw[offset+bytes+id/2]|=char(std::min(15u,u32(tf))<<(4*(id&1)));
            }else{
                put(raw.data()+offset+4*pos++,id|(std::min(255u,u32(tf))<<20)|(bound<<28));
            }
            if(tf>=(dense?15u:255u)) {pack(raw,id);pack(raw,tf);++n;}
        }
        put(raw.data()+ext,n);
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
        im.data.reserve(4*pairs+240ull*1024*1024);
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
template<typename T> inline T fetch(const u8* p){T x;std::memcpy(&x,p,sizeof(x));return x;}
// Hit reconstruction uses the same order of floating operations as the oracle.
// Each query owns its buffers. The top-10 cutoff is sampled once per group.
constexpr u32 group_size = 1024;
static_assert(group_size%256==0 && N%32==0);
struct Stamp { u32 values[group_size]{}; };
struct Term {
    const u8 *p=nullptr,*end=nullptr,*ext=nullptr;
    u32 df=0,copies=0;
    double weight=0;
    Stamp *stamps=nullptr;
    alignas(16) u8 table[16]{};
    [[gnu::noinline]] u32 overflow(u32 d) const {
        auto lo=0u,hi=fetch<u32>(ext);
        while(lo<hi) {
            u32 mid=(lo+hi)/2;
            if(fetch<u32>(ext+4+6*mid)<d)lo=mid+1;else hi=mid;
        }
        must(lo < fetch<u32>(ext)&&fetch<u32>(ext+4+6*lo)==d,"exception");
        return fetch<u16>(ext+8+6*lo);
    }
    inline u32 frequency(u32 d) const {
        if(stamps) {
            u32 v=stamps->values[d&(group_size-1)];
            if((v&idmask)!=d)return 0;
            const auto tf=(v>>20)&255;
            return tf==255?overflow(d):tf;
        }
        u32 tf=(p[block_count(N)*128+d/2]>>((d&1)*4))&15;
        return tf==15?overflow(d):tf;
    }
};
struct Dense {const u8* p;uint8x16_t lut;};
// Eight sums stay in vector registers while data for the next term is read.
inline void fill_sums(u8* sums,u32 first,u32 len,const Dense* terms,u32 nd) {
    if(!nd) {std::memset(sums,0,len);return;}
    auto mask=vdupq_n_u8(15);
    for(u32 j=0;j<len;j+=128){
        uint8x16_t a[8]={};
        for(u32 t=0;t<nd;++t){
            const u8 *ptr=terms[t].p+(first+j)/2;
            const auto lut=terms[t].lut;
            #pragma clang loop unroll(full)
            for(int k=0;k<4;++k){
                auto codes=vld1q_u8(ptr+16*k);
                a[2*k]=vaddq_u8(a[2*k],vqtbl1q_u8(lut,vandq_u8(codes,mask)));
                a[2*k+1]=vaddq_u8(a[2*k+1],vqtbl1q_u8(lut,vshrq_n_u8(codes,4)));
            }
        }
        #pragma clang loop unroll(full)
        for(int k=0;k<8;++k)vst1q_u8(sums+j+16*k,a[k]);
    }
}
inline void exact(const Index& idx, Leaders& top, u32 d,double mean,const Term* const* seq,u32 words) {
    if(idx.db.base.tomb[d>>3]&(1u<<(d&7)))return;
    must(idx.db.acl[d]<=100,"permission");
    const double factor=norm_for(idx.split.lengths[d],mean);
    double value=0.;
    for(u32 i=0;i<words;++i){
        auto& t=*seq[i];
        const auto tf=t.frequency(d);
        if(tf)value+=gain(t.weight,tf,factor);
    }
    top.offer(d,1,value);
}
[[gnu::noinline]] Winners search(const Index& idx,const Query& query){
    const auto& im=idx.split;
    const double mean=double(im.total0)/N;
    const auto words=query.tokens.size();
    must(words>0 && words<250,"query domain");
    vector<Text> keys;keys.reserve(words);
    vector<Term> terms;terms.reserve(words);
    vector<const Term*> seq;seq.reserve(words);
    u32 ns=0;
    for(auto word:query.tokens) {
        u32 at=0;
        while(at<keys.size() && keys[at]!=word)++at;
        if(at==keys.size()) {
            auto lookup=idx.dict.find(word);
            if(lookup==idx.dict.end())continue;
            const auto& entry=lookup->second;
            keys.push_back(word);
            auto& t=terms.emplace_back();
            t.df=entry.df;
            t.weight=std::log((N+1.)/(t.df+.5));
            t.p=reinterpret_cast<const u8*>(im.data.data())+entry.split;
            t.ext=t.end=t.p+(t.df>=cutoff?block_count(N)*256:t.df*4);
            ns+=t.df<cutoff;
        }
        ++terms[at].copies;
        seq.push_back(&terms[at]);
    }
    Winners result{}; Leaders leader{result};
    if(terms.empty())return result;
    double cap=0;
    for(auto& t:terms)cap+=t.copies*t.weight*2.2;
    const double scale=(254.-seq.size())/cap;
    vector<Stamp> scratch(ns);
    vector<Dense> columns;columns.reserve(terms.size()-ns);
    vector<Term*> sparse;sparse.reserve(ns);
    u32 total=0;
    for(auto &t:terms){
        for(u32 z=1;z<=15;++z){
            const double mx=2.2*t.weight*(z/15.);
            u32 bound=u32(std::ceil(mx*scale*(1.+0x1p-38)))*t.copies;
            must(bound>0 && bound<=255,"scale");
            t.table[z]=u8(bound);
        }
        total+=t.table[15];
        if(t.df>=cutoff) columns.push_back({t.p,vld1q_u8(t.table)});
        else {t.stamps=&scratch[sparse.size()];sparse.push_back(&t);}
    }
    must(total<=255,"possible wrap");
    alignas(64) u8 sums[group_size];
    for(u32 first=0;first<N;){
        // Keep the first group short to establish a competitive threshold early.
        u32 len=first<group_size?256:group_size;
        u32 end=std::min(first+len,N);
        u32 padded=(end-first+127)&~127u;
        auto cut=std::ceil((leader.cut()*scale)*(1.-0x1p-38));
        if(cut>total)break;
        auto target=std::max(1u,u32(cut));
        fill_sums(sums,first,padded,columns.data(),u32(columns.size()));
        for(auto t:sparse){
            const u8* p=t->p;
            while(p<t->end){
                const u32 val=fetch<u32>(p);
                u32 doc=val&idmask;
                if(doc>=end)break;
                t->stamps->values[doc&(group_size-1)]=val;
                sums[doc-first]+=t->table[val>>28];
                p+=4;
            }
            t->p=p;
        }
        auto threshold=vdupq_n_u8(u8(target));
        for(u32 j=0;j<padded;j+=64){
            auto a=vld1q_u8(sums+j), b=vld1q_u8(sums+j+16);
            auto c=vld1q_u8(sums+j+32), d=vld1q_u8(sums+j+48);
            if(vmaxvq_u8(vmaxq_u8(vmaxq_u8(a,b),vmaxq_u8(c,d)))<target) continue;
            for(u32 k=j;k<j+64;k+=16){
                auto pass=vcgeq_u8(vld1q_u8(sums+k),threshold);
                u64 bits=vget_lane_u64(vreinterpret_u64_u8(vshrn_n_u16(vreinterpretq_u16_u8(pass),4)),0);
                while(bits){
                    auto bit=std::countr_zero(bits)&~3;
                    bits&=~(15ull<<bit);
                    const auto id=first+k+bit/4;
                    must(id<end,"padding");
                    exact(idx,leader,id,mean,seq.data(),u32(seq.size()));
                }
            }
        }
        first=end;
    }
    return result;
}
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
            auto result=search(idx,qs[q]);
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
        must(name=="pair","variant");
        collect(index,argv);
    }catch(std::exception const& e){std::cerr<<e.what()<<"\n";return 1;}
}
