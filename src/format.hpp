#pragma once
#include "types.hpp"
#include <arm_neon.h>
#include <cfenv>

namespace ip {
using namespace lexical;
using pg::must;
using pg::load;
using pg::put;
using pg::payload;
constexpr u32 tile = 256;
constexpr u32 marker = 15;
constexpr u32 lanes = 16;
constexpr u32 doc_mask = (1u << 24) - 1;
static_assert(sizeof(u16) == 2 && sizeof(u32) == 4);

// Make the ladder on rational numbers. For n <= 2^24, total <= n*65535,
// t <= 14 the numerator and denominator (and their sum) fit in uint64.
struct Alphabet {
    vector<u8> enc, dec;
    void build(u32 n, u64 total, u32 longest) {
        must(n && n <= doc_mask+1 && total && total <= u64(n)*UINT16_MAX &&
             longest <= UINT16_MAX, "alphabet domain");
        enc.assign((longest+1)*16, 0);
        dec.assign(enc.size(), 0);
        for(u32 length=1; length<=longest; ++length) {
            u32 previous=0;
            for(u32 tf=1; tf<=std::min(14u,length); ++tf) {
                const u64 num=150ull*tf*total;
                const u64 den=(10ull*tf+3)*total + 9ull*length*n;
                const u32 value=std::min(marker,std::max(previous+1,u32((num+den-1)/den)));
                enc[16*length+tf]=u8(value);
                if(value<marker) {
                    auto& inverse=dec[16*length+value];
                    must(!inverse,"non-invertible code");
                    inverse=u8(tf);
                }
                previous=value;
            }
        }
    }
    u8 code(u32 length,u32 tf) const {
        must(tf && tf<=length && length<=UINT16_MAX,"unrepresentable TF");
        return tf>=marker ? marker : enc.at(16*length+tf);
    }
};

struct Count {
    u64 rows=0,dense_lists=0,dense_rows=0,sparse_lists=0,sparse_rows=0;
    u64 packed_bytes=0,prefix_bytes=0,sparse_bytes=0,exceptions=0;
    void write(std::ostream& out) const {
#define COUNT(x) out<<",\"" #x "\":"<<x
        COUNT(rows); COUNT(dense_lists); COUNT(dense_rows); COUNT(sparse_lists);
        COUNT(sparse_rows); COUNT(packed_bytes); COUNT(prefix_bytes);
        COUNT(sparse_bytes); COUNT(exceptions);
#undef COUNT
        out<<",\"exception_bytes\":"<<2*exceptions;
    }
};

inline u32 block_count(u32 n) {return (n+tile-1)/tile;}
inline bool whole(u32 n,u32 freq) {return freq>n/8;}
inline u64 code_bytes(u32 n,u32 freq) {
    return whole(n,freq) ? block_count(n)*(tile/2+sizeof(u32)) : 4ull*freq;
}

struct Image {
    u32 n=0;
    u64 total0=0;
    vector<u16> lengths;
    Alphabet ladder;
    Count cost;
    string data;
    void prepare(u32 count,u64 tokens) {
        must(lengths.size()==count && count>0,"length dimension");
        n=count;
        total0=tokens;
        ladder.build(n,total0,*std::max_element(lengths.begin(),lengths.end()));
    }

    // Ascending document order, independent of grant band. Only complete,
    // all-authorized queries are supported by this format.
    void append(const vector<Posting>& source) {
        const u32 df=u32(source.size());
        must(df<=n,"frequency overflow");
        const auto start=data.size();
        const bool dense=whole(n,df);
        const auto extent=code_bytes(n,df);
        data.resize(start+extent,0);
        const auto prefix=start+block_count(n)*128;
        cost.rows+=df;
        if(dense) {
            ++cost.dense_lists;
            cost.dense_rows+=df;
            cost.packed_bytes+=block_count(n)*128;
            cost.prefix_bytes+=block_count(n)*4;
        } else {
            ++cost.sparse_lists;
            cost.sparse_rows+=df;
            cost.sparse_bytes+=extent;
        }
        u32 next_prefix=0,exceptions=0,next_id=0;
        for(u32 j=0; j<df; ++j) {
            const auto p=source[j];
            must(p.doc<n && p.doc>=next_id && p.length==lengths[p.doc],"source order or length");
            next_id=p.doc+1;
            const u32 c=ladder.code(p.length,p.tf);
            if(dense) {
                while(next_prefix<=p.doc/tile)
                    put(data.data()+prefix+4*next_prefix++,exceptions);
                data[start+p.doc/2] |= char(c<<((p.doc&1)*4));
            } else {
                put(data.data()+start+4*j,p.doc | (c<<24));
            }
            if(c==marker) {
                pack(data,p.tf);
                ++exceptions;
            }
        }
        if(dense)
            while(next_prefix<block_count(n))
                put(data.data()+prefix+4*next_prefix++,exceptions);
        cost.exceptions+=exceptions;
        must(data.size()==start+extent+2*exceptions,"section size");
    }

    // Verify every positive and every escape against the parsed document,
    // including non-query terms. Check boundary ranks and zero padding too.
    void verify(Text section,const vector<Posting>& source) const {
        const u32 df=u32(source.size());
        const auto extent=code_bytes(n,df);
        must(section.size()>=extent,"truncated codes");
        Reader extra{section.substr(extent)};
        u32 j=0,esc=0;
        auto verify_one=[&](u32 id,u32 c) {
            must(c && c<=marker && j<df,"invalid code");
            const auto& row=source[j++];
            must(id==row.doc && id<n && row.length==lengths[id],"wrong code address");
            const u16 tf=c<marker ? ladder.dec.at(16*row.length+c) : extra.get<u16>();
            esc+=c==marker;
            must(tf && tf==row.tf && c==ladder.code(row.length,tf),"TF mismatch");
        };
        if(whole(n,df)) {
            const u32 end=block_count(n)*tile;
            for(u32 id=0; id<end; ++id) {
                if(!(id%tile))
                    must(load<u32>(section.data()+end/2+4*(id/tile))==esc,"escape prefix");
                const u32 c=(u8(section[id/2])>>((id&1)*4))&15;
                if(c) verify_one(id,c);
            }
        } else {
            for(u32 k=0; k<df; ++k) {
                const auto v=load<u32>(section.data()+4*k);
                verify_one(v&doc_mask,v>>24);
            }
        }
        must(j==df && extra.left.empty(),"record or escape count");
    }
};

} // namespace ip
