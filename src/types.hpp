#pragma once
#if defined(__APPLE__)
#include <CommonCrypto/CommonDigest.h>
#elif defined(__linux__) && defined(__aarch64__)
#include <time.h>
#include <dlfcn.h>
#else
#error "This implementation needs Apple silicon or ARM64 Linux"
#endif
#include <algorithm>
#include <array>
#include <bit>
#include <cassert>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <numeric>
#include <stdexcept>
#include <string>
#include <string_view>
#include <type_traits>
#include <unordered_map>
#include <utility>
#include <vector>
#include <sstream>

namespace lexical {

using u8 = std::uint8_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using Clock = std::chrono::steady_clock;
using Text = std::string_view;
using std::string;
using std::vector;
static_assert(std::endian::native == std::endian::little);
static_assert(sizeof(double) == 8 && std::numeric_limits<double>::is_iec559);
static_assert(Clock::is_steady);
inline u64 monotonic_ns() {
#if defined(__APPLE__)
    return clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
#else
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) throw std::runtime_error("monotonic clock unavailable");
    return u64(ts.tv_sec) * 1'000'000'000 + ts.tv_nsec;
#endif
}
using Hash = std::array<u8,32>;
inline Hash sha(Text bytes) {
    Hash h;
    assert(bytes.size() <= UINT32_MAX);
#if defined(__APPLE__)
    CC_SHA256(bytes.data(), static_cast<CC_LONG>(bytes.size()), h.data());
#else
    // Digest the completed postings once, outside all query measurements.
    using Sha256 = unsigned char* (*)(const unsigned char*, size_t, unsigned char*);
    void *lib = dlopen("libcrypto.so.3", RTLD_NOW | RTLD_LOCAL);
    if (!lib) throw std::runtime_error("libcrypto.so.3 is required to check postings");
    auto fn = reinterpret_cast<Sha256>(dlsym(lib, "SHA256"));
    if (!fn || !fn(reinterpret_cast<const unsigned char*>(bytes.data()), bytes.size(), h.data()))
        throw std::runtime_error("SHA256 failed");
    dlclose(lib);
#endif
    return h;
}
inline string hex(const Hash& h) {
    const char* d = "0123456789abcdef";
    string s;
    for (auto c:h) {
        s += d[c>>4];
        s += d[c&15];
    }
    return s;
}
template<class T> inline void pack(string& out, const T& value) {
    static_assert(std::is_trivially_copyable_v<T>);
    out.append(reinterpret_cast<const char*>(&value), sizeof(T));
}
struct Reader {
    Text left;
    Text take(std::size_t n) {
        if (n > left.size()) throw std::logic_error("truncated input");
        const auto prefix = left.substr(0,n);
        left.remove_prefix(n);
        return prefix;
    }
    template<class T> T get() {
        T t;
        std::memcpy(&t, take(sizeof(T)).data(), sizeof(T));
        return t;
    }
    Text token() {
        return take(get<u32>());
    }
};
struct Posting {
    u32 doc;
    u16 tf, length;
};
struct Query {
    u32 slot,q,branch,tier,hybrid,width;
    vector<Text> tokens;
    explicit Query(Reader& in) {
        slot=in.get<u32>(); q=in.get<u32>(); branch=in.get<u32>();
        tier=in.get<u32>(); hybrid=in.get<u32>(); width=in.get<u32>();
        assert(q<600 && slot<160 && branch<4 && hybrid<=1 && (width==1 || width==4));
        const u32 count=in.get<u32>();
        tokens.reserve(count);
        for(u32 i=0;i<count;++i) tokens.push_back(in.token());
    }
};

// All one million documents are eligible. The timed loop retains its checks.
struct Version { vector<u8> tomb; };
struct Store { vector<u8> acl; Version base; u32 n=0; };

struct Traffic {
    u64 sequential=0, isolated=0, runs=0, points=0;
    void run(u64 bytes) {
        if(bytes) { sequential+=bytes; ++runs; }
    }
    void point(u64 bytes) { isolated+=bytes; ++points; }
    void list(u32 width,u32 n) {
        if(n==1) point(width);
        else if(n) run(u64(width)*n);
    }
};
struct Hit {
    double score;
    u32 id,revision;
};
static_assert(sizeof(Hit)==16);
inline bool better(const Hit& x,const Hit& y) {
    return x.score>y.score || (x.score==y.score && x.id<y.id);
}
struct Winners {
    std::array<Hit,20> values{};
    u32 n=0;
};
} // namespace lexical

namespace pg {
using namespace lexical;
inline void must(bool ok,const char* message) {
    if(!ok) throw std::logic_error(message);
}
template<class T>
inline Text payload(const vector<T>& values) {
    return {reinterpret_cast<const char*>(values.data()),values.size()*sizeof(T)};
}
template<class T>
inline T load(const char* where) {
    T result;
    std::memcpy(&result,where,sizeof(T));
    return result;
}
template<class T>
inline void put(char* where,const T& value) {
    std::memcpy(where,&value,sizeof(T));
}
} // namespace pg
