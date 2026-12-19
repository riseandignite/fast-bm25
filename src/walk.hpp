#pragma once
#include "format.hpp"

namespace ip {
struct Threshold {
    u32 first;
    double kth,anchor;
};
struct Trace {
    vector<Threshold> tiles;
    vector<u32> column_escapes;
    std::ostringstream addresses;
    vector<u8> states, sums, final_states, final_sums;
    vector<double> scores, truth;
    u64 base_exact=0,rejected=0,retired=0,final_rejected=0,rebuilds=0;
    u64 dense_bounds=0,sparse_bounds=0,dense_probes=0,sparse_probes=0;
    u64 escapes=0,contribution_count=0,sparse_reads=0,dense_replay_bytes=0;
    u64 sparse_escapes=0,dense_escapes=0,staged_escapes=0;
    u64 overlay_rows=0,overlay_matches=0,overlay_terms=0,overlay_hits=0,overlay_gains=0;
    u64 scratch_bytes=0,pre_mask=0,exact_witness=0,delivered_bytes=0;
    std::map<Text,std::array<u64,2>> scratch;
    Traffic pin,grant,buckets,directory,delta_crc,delta_meta,refs,bodies,packed,sparse;
    Traffic lengths,code,prefix,replay,exception,decode,tomb,acl;
    explicit Trace(u32 n):states(n),sums(n),final_states(n),final_sums(n),scores(n),truth(n) {}
    void part(Text name,u64 count,u64 width) {
        must(scratch.emplace(name,std::array<u64,2>{count,width}).second,"duplicate ledger item");
        scratch_bytes+=count*width;
    }
};

struct Leaders {
    Winners& target;
    double cut() const {return target.n<10?0.:target.values[9].score;}
    void offer(u32 id,u32 revision,double score) {
        if(score<=0.) return;
        const Hit candidate{score,id,revision};
        if(target.n==10 && !better(candidate,target.values[9])) return;
        const u32 last=std::min(9u,target.n);
        if(target.n<10) ++target.n;
        u32 at=last;
        while(at && better(candidate,target.values[at-1])) {
            target.values[at]=target.values[at-1];
            --at;
        }
        target.values[at]=candidate;
    }
};

inline double gain(double idf,u32 tf,double norm) {
    return idf*(tf*2.2)/(tf+norm);
}
inline double norm_for(u32 length,double mean) {
    return 1.2*(.25+.75*length/mean);
}

// The stored fraction uses M0. At M the denominator is at least
// tf + min(1,M0/M)*(.3+.9*L/M0), giving this monotone upper curve.
// The IDF is the same finite binary64 value used by exact scoring.
// With positive terms and <=1024 occurrences, relative summation error
// is <=1024*2^-53/(1-1024*2^-53). 2^-38 also covers rounding in
// normalization, the curve and scaling. Fail open outside this domain.
inline bool byte_table(u8* dst,double idf,u32 multiplicity,double ratio,double cut) {
    if(!(ratio>0. && ratio<=1. && cut>=0x1p-500 && cut<=0x1p500 &&
         idf>0. && std::isfinite(idf) && multiplicity && multiplicity<=1024))
        return false;
    dst[0]=0;
    for(u32 c=1; c<=15; ++c) {
        const double upper=(2.2*idf*c)/(15.*ratio+(1.-ratio)*c);
        const double raw=((255.*upper)/cut)*(1.+0x1p-38);
        if(!(raw>=std::numeric_limits<double>::min() && std::isfinite(raw))) return false;
        const u32 one=raw>=255.?255u:u32(std::ceil(raw));
        dst[c]=u8(std::min(255u,one*multiplicity));
    }
    return true;
}
inline u8 plus_sat(u8 a,u8 b) {return u8(std::min(255u,u32(a)+b));}

// Every record carries its own 24-bit document stamp. A collision with a
// preceding tile cannot fabricate a TF. Empty slot zero is also code zero.
struct Staging {
    u32 record[tile]{};
    u32 escape[tile]{};
};
struct Cursor {
    const char* src=nullptr;
    const char* extra=nullptr;
    const char* prefix=nullptr;
    Staging* scratch=nullptr;
    u32 df=0,repeat=0,pos=0,next=UINT32_MAX,ordinal=0;
    double idf=0.;
    alignas(16) u8 table[16]{};
    void start(const Image& image,u64 offset,u32 count,u32 copies,double weight,Staging* temp) {
        must(count && offset+code_bytes(image.n,count)<=image.data.size(),"list address");
        src=image.data.data()+offset;
        extra=src+code_bytes(image.n,count);
        df=count; repeat=copies; idf=weight;
        if(whole(image.n,count)) prefix=src+block_count(image.n)*128;
        else {
            must(temp!=nullptr,"missing sparse workspace");
            scratch=temp;
            next=load<u32>(src);
        }
    }
    bool dense() const {return prefix!=nullptr;}
    inline void add_packed(u32 first,u8* totals) const {
        const auto* ptr=reinterpret_cast<const u8*>(src)+first/2;
        const auto lut=vld1q_u8(table);
        const auto mask=vdupq_n_u8(15);
        for(u32 j=0;j<tile;j+=32) {
            const auto pair=vld1q_u8(ptr+j/2);
            const auto lo=vqtbl1q_u8(lut,vandq_u8(pair,mask));
            const auto hi=vqtbl1q_u8(lut,vshrq_n_u8(pair,4));
            const auto a=vqaddq_u8(vld1q_u8(totals+j),vzip1q_u8(lo,hi));
            const auto b=vqaddq_u8(vld1q_u8(totals+j+16),vzip2q_u8(lo,hi));
            vst1q_u8(totals+j,a); vst1q_u8(totals+j+16,b);
        }
    }
    template<bool Audit>
    inline void add_sparse(u32 end,bool bounded,u8* totals,Trace* tr) {
        const auto before=pos;
        while(pos<df && (next&doc_mask)<end) {
            const u32 slot=next&255;
            const u32 c=next>>24;
            scratch->record[slot]=next;
            if(c==marker) scratch->escape[slot]=ordinal++;
            if(bounded) totals[slot]=plus_sat(totals[slot],table[c]);
            if(++pos!=df) next=load<u32>(src+4*pos);
        }
        if constexpr(Audit) {
            tr->sparse_reads+=pos-before;
            if(bounded) tr->sparse_bounds+=pos-before;
        }
    }

    // Prefix plus a strict local rank. An odd row shares its source byte
    // with the preceding even row, so count that nibble without a reread.
    inline u32 dense_rank(u32 id,u8 pair) const {
        const auto* block=reinterpret_cast<const u8*>(src)+(id/tile)*128;
        u32 rank=load<u32>(prefix+4*(id/tile));
        const u32 stop=(id%tile)/2;
        const auto mark=vdupq_n_u8(15);
        u32 i=0;
        for(; i+16<=stop; i+=16) {
            const auto raw=vld1q_u8(block+i);
            const auto a=vceqq_u8(vandq_u8(raw,mark),mark);
            const auto b=vceqq_u8(vshrq_n_u8(raw,4),mark);
            rank+=vaddvq_u8(vaddq_u8(vshrq_n_u8(a,7),vshrq_n_u8(b,7)));
        }
        for(;i<stop;++i) rank+=((block[i]&15)==marker)+((block[i]>>4)==marker);
        return rank+((id&1) && (pair&15)==marker);
    }
    template<bool Audit>
    inline u32 frequency(u32 id,const u8* decode,Trace* tr) const {
        u8 pair=0;
        u32 c;
        if(dense()) {
            pair=u8(src[id/2]);
            c=(pair>>((id&1)*4))&15;
            if constexpr(Audit) {++tr->dense_probes; tr->code.point(1);}
        } else {
            const u32 record=scratch->record[id&255];
            c=(record&doc_mask)==id?record>>24:0;
            if constexpr(Audit) ++tr->sparse_probes;
        }
        if(!c) return 0;
        if constexpr(Audit) ++tr->contribution_count;
        if(c<marker) {
            if constexpr(Audit) tr->decode.point(1);
            return decode[c];
        }
        const u32 rank=dense()?dense_rank(id,pair):scratch->escape[id&255];
        if constexpr(Audit) {
            ++tr->escapes;
            tr->exception.point(2);
            if(dense()) {
                ++tr->dense_escapes;
                tr->dense_replay_bytes+=(id&255)/2;
                tr->prefix.point(4);
                tr->replay.run((id&255)/2);
            } else ++tr->sparse_escapes;
        }
        return load<u16>(extra+2*rank);
    }
};

struct Walk {
    vector<Staging> buffers;
    vector<Cursor> lists;
    vector<u32> sequence;
    double mean=0.;
    bool force_exact=false;
    void bill(Trace& t) const {
        t.part("walk",1,sizeof(*this));
        t.part("staging",buffers.capacity(),sizeof(Staging));
        t.part("columns",lists.capacity(),sizeof(Cursor));
        t.part("sequence",sequence.capacity(),sizeof(u32));
        t.part("sums",tile,1);
    }
    bool refresh(double ratio,double threshold) {
        for(auto& col:lists)
            if(!byte_table(col.table,col.idf,col.repeat,ratio,threshold)) return false;
        return true;
    }
    template<bool Audit>
    inline void exact(const Image& image,const vector<u8>& tomb,const vector<u8>& acl,
                      u32 id,Leaders& top,Trace* tr,bool first) const {
        if constexpr(Audit) {
            ++tr->pre_mask;
            tr->tomb.point(1);
        }
        if(tomb[id/8]&(1u<<(id%8))) return;
        must(acl[id]<=100,"unauthorized row");
        const auto length=image.lengths[id];
        const double norm=norm_for(length,mean);
        const u8* inverse=image.ladder.dec.data()+16*length;
        double value=0.;
        for(u32 idx:sequence) {
            const auto& col=lists[idx];
            const u32 tf=col.frequency<Audit>(id,inverse,tr);
            if(tf) value+=gain(col.idf,tf,norm);
        }
        if constexpr(Audit) {
            ++tr->base_exact;
            tr->exact_witness+=first;
            tr->acl.point(1);
            tr->lengths.point(2);
            tr->scores[id]=value;
            tr->states[id]=0;
        }
        top.offer(id,1,value);
    }

    template<bool Audit>
    void run(const Image& image,const vector<u8>& tomb,const vector<u8>& acl,
             Leaders& top,Trace* tr) {
        const u32 n=image.n;
        const double ratio=std::min(1.,(double(image.total0)/n)/mean);
        double anchor=0.;
        bool safe=!force_exact && sequence.size()<=1024 && std::fegetround()==FE_TONEAREST;
        alignas(16) u8 totals[tile];
        if constexpr(Audit) {
            bill(*tr);
            for(auto& c:lists) if(!c.dense()) tr->sparse.list(4,c.df);
            for(u32 id=0;id<n;++id) {
                const bool changed=tomb[id/8]&(1u<<(id%8));
                tr->states[id]=changed?2:1;
                tr->retired+=changed;
            }
        }
        for(u32 first=0;first<n;first+=tile) {
            const u32 stop=std::min(first+tile,n);
            const double kth=top.cut();
            if(first && safe && kth>0. && (!anchor || kth>=anchor*1.125)) {
                safe=refresh(ratio,kth);
                anchor=safe?kth:0.;
                if constexpr(Audit) tr->rebuilds+=safe;
            }
            if(anchor) std::memset(totals,0,tile);
            for(auto& col:lists) {
                if(col.dense()) {
                    if(!anchor) continue;
                    col.add_packed(first,totals);
                    if constexpr(Audit) {
                        tr->dense_bounds+=stop-first;
                        tr->packed.run(tile/2);
                    }
                } else col.add_sparse<Audit>(stop,anchor!=0.,totals,tr);
            }
            if constexpr(Audit) {
                tr->tiles.push_back({first,kth,anchor});
                if(anchor) std::memcpy(tr->sums.data()+first,totals,stop-first);
            }
            if(!anchor) {
                for(u32 id=first; id<stop; ++id) exact<Audit>(image,tomb,acl,id,top,tr,true);
                continue;
            }
            // Each surviving lane contributes a four-bit group to the mask.
            // Padded lanes have zero codes and cannot be selected.
            for(u32 j=0;j<tile;j+=16) {
                const auto match=vceqq_u8(vld1q_u8(totals+j),vdupq_n_u8(255));
                u64 mask=vget_lane_u64(vreinterpret_u64_u8(vshrn_n_u16(vreinterpretq_u16_u8(match),4)),0);
                while(mask) {
                    const auto shift=std::countr_zero(mask)&~3;
                    mask&=~(15ull<<shift);
                    const auto id=first+j+u32(shift/4);
                    must(id<stop,"nonempty tail padding");
                    exact<Audit>(image,tomb,acl,id,top,tr,false);
                }
            }
        }
        if constexpr(Audit) {
            for(const auto& col:lists) if(!col.dense()) {
                must(col.pos==col.df,"sparse cursor short");
                tr->staged_escapes+=col.ordinal;
            }
            tr->rejected=n-tr->retired-tr->base_exact;
            must(std::count(tr->states.begin(),tr->states.end(),u8(1))==std::ptrdiff_t(tr->rejected),
                 "state accounting");
        }
    }
};
} // namespace ip
