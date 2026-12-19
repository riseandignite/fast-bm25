// Independent exhaustive reference. This executable does not use ranker headers,
// quantization, candidate selection, result tables or the ranker's heap.
#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

namespace {
using U = uint32_t;
constexpr U n = 1'000'000;
static_assert(std::endian::native == std::endian::little && sizeof(double) == 8);

void check(bool ok, const char* msg) {
    if (!ok) throw std::runtime_error(msg);
}
U integer(std::istream &in) {
    U result;
    check(bool(in.read(reinterpret_cast<char*>(&result), sizeof result)), "invalid length");
    return result;
}
std::string word(std::istream &in) {
    U size = integer(in);
    check(size < (1 << 20), "unexpected token or document size");
    std::string result(size, '\0');
    check(bool(in.read(result.data(), size)), "truncated text");
    return result;
}
template<typename T>
void emit(std::ostream &out, const T& x) {
    check(bool(out.write(reinterpret_cast<const char*>(&x), sizeof x)), "write error");
}

struct Entry { U doc, count; };
struct Term { std::vector<Entry> list; double idf = 0; };

void run(const char* documents, const char* questions, const char* destination) {
    std::ifstream queries(questions, std::ios::binary);
    check(queries.good(), "query file missing");
    std::unordered_map<std::string,U> ids;
    std::vector<std::vector<U>> requests;
    while (queries.peek() != EOF) {
        for (int field=0; field<6; ++field) integer(queries);
        const U length = integer(queries);
        check(length > 0 && length < 250, "bad number of terms");
        auto& request = requests.emplace_back();
        for (U j=0; j<length; ++j) {
            const auto index = ids.try_emplace(word(queries), U(ids.size())).first->second;
            request.push_back(index);
        }
    }
    std::vector<Term> terms(ids.size());
    std::unordered_map<std::string_view,U> lookup;
    for (const auto& [text,id]: ids) lookup.emplace(text,id);
    std::ifstream docs(documents, std::ios::binary);
    check(integer(docs)==n, "wrong corpus");
    std::vector<double> norm(n);
    uint64_t total = 0;
    for (U d=0; d<n; ++d) {
        auto body = word(docs);
        std::string_view text(body);
        U length = 0;
        while (!text.empty()) {
            ++length;
            const auto end = text.find(' ');
            const auto it = lookup.find(text.substr(0,end));
            if (it != lookup.end()) {
                auto &list = terms[it->second].list;
                if (list.empty() || list.back().doc != d) list.push_back({d,1});
                else ++list.back().count;
            }
            if (end == std::string_view::npos) break;
            text.remove_prefix(end+1);
        }
        norm[d] = length;
        total += length;
    }
    check(docs.peek()==EOF && total==60'550'778, "bad token count");
    const double average=double(total)/n;
    for (auto& x:norm) x=1.2*(0.25+0.75*x/average);
    for (auto& term:terms) term.idf=std::log((n+1.0)/(term.list.size()+0.5));

    check(!std::filesystem::exists(destination), "output exists");
    std::ofstream out(destination, std::ios::binary);
    std::vector<double> scores(n);
    for (const auto& query:requests) {
        std::fill(scores.begin(), scores.end(), 0.);
        for (const U id:query) {
            const auto& term=terms[id];
            for (const auto& [d, tf]:term.list)
                scores[d] += term.idf*(tf*2.2)/(tf+norm[d]);
        }
        // Every passage is visited. Increasing IDs make earlier IDs win ties.
        std::array<std::pair<double,U>,10> top{};
        U hits=0;
        for (U d=0; d<n; ++d) {
            const double s=scores[d];
            if (s<=top.back().first) continue;
            U pos=9;
            while (pos>0 && top[pos-1].first<s) {
                top[pos]=top[pos-1];
                --pos;
            }
            top[pos]={s,d};
            if (hits<10) ++hits;
        }
        emit(out,hits);
        for (const auto& [score,id]:top) { emit(out,id); emit(out,score); }
    }
    out.close();
    check(out.good(),"result close");
    std::cout<<"Exhaustively scored "<<requests.size()<<" queries over "<<n<<" passages\n";
}
} // namespace

int main(int argc, char **argv) {
    try {
        check(argc==4, "usage: oracle TEXT QUERIES NEW_OUTPUT");
        run(argv[1],argv[2],argv[3]);
        return 0;
    } catch (const std::exception& e) {
        std::cerr<<e.what()<<'\n';
        return 1;
    }
}
