#include <iostream>
#include <fstream>
#include <unordered_map>
#include <vector>
#include <string>
#include <cmath>
#include <queue>
#include <cassert>
#include <algorithm>
using namespace std;
template<class T=unsigned> T take(istream& f) {T t; f.read((char*)&t,sizeof t); assert(f);return t;}
string word(istream& f){string s(take(f),' ');f.read(s.data(),s.size());assert(f);return s;}
struct Column{vector<unsigned> counts;double w;};
using Rank=pair<double,int>;
struct Best{
 priority_queue<Rank,vector<Rank>,greater<Rank>> heap;
 double floor()const{return heap.size()==10?heap.top().first:0;}
 void add(double score,int id){
 if(score>floor()){heap.emplace(score,-id);if(heap.size()>10)heap.pop();}
 }
 vector<Rank> sorted(){vector<Rank> r;while(heap.size()){r.push_back(heap.top());heap.pop();}reverse(r.begin(),r.end());return r;}
};
int main(int argc,char**argv){
 assert(argc==4);
 ifstream f(argv[1]),q(argv[2]),o(argv[3]);
 unordered_map<string,Column> table;
 vector<vector<Column*>> queries;
 while(q.peek()!=EOF){
 q.ignore(24);unsigned n=take(q);assert(n>0&&n<250);
 auto& row=queries.emplace_back();
 while(n--)row.push_back(&table[word(q)]);
 }
 assert(queries.size()==3610);
 int N=take(f);assert(N==1000000);
 vector<int> length(N);
 long long T=0;
 for(int d=0;d<N;d++){
 auto s=word(f);
 for(size_t j=0;j<s.size();){
 size_t k=s.find(' ',j); if(k==string::npos)k=s.size();assert(k>j);
 auto it=table.find(s.substr(j,k-j));j=k+1;length[d]++;T++;
 if(it==table.end())continue;
 auto &a=it->second.counts;
 if(a.empty()||int(a.back()>>12)!=d)a.push_back(unsigned(d)<<12);
 assert((a.back()&4095)<4095);++a.back();
 }
 }
 assert(T==60550778&&f.peek()==EOF);
 vector<double> norm(N),score(N);
 for(int i=0;i<N;i++)norm[i]=(.25+(.75*length[i])/(double(T)/N))*1.2;
 for(auto &kv:table)kv.second.w=log((N+1.)/(.5+kv.second.counts.size()));
 vector<int> bound(N);
 ofstream out("counts.csv");
 out<<"query,b256,b1024,extra,positive,oracle_n,oracle_id_errors,oracle_score_errors\n";
 long long small=0,big=0,matched=0,errors=0,ids=0,num=0;int qi=0,changed=0;
 for(auto &r:queries){
 fill(score.begin(),score.end(),0);fill(bound.begin(),bound.end(),0);
 vector<Column*> distinct;
 int used=0;
 for(auto c:r)if(c->counts.size()){
 used++;if(find(distinct.begin(),distinct.end(),c)==distinct.end())distinct.push_back(c);}
 double mass=0;
 for(auto c:distinct)mass+=count(r.begin(),r.end(),c)*c->w*2.2;
 double unit=used?(254-used)/mass:1;
 double eps=ldexp(1.,-38);
 int maxbound=0;
 for(auto c:r){
 if(!c->counts.size())continue;
 int bins[16];
 for(int z=1;z<=15;z++) bins[z]=ceil((c->w*2.2)*(z/15.)*unit*(1+eps));
 maxbound+=bins[15];
 for(unsigned v:c->counts){
 int d=v>>12,h=v&4095;
 long long den=T*(10*h+3)+9LL*N*length[d];
 int z=1+(T*150*h-1)/den;assert(z>=1&&z<=15);
 bound[d]+=bins[z];
 score[d]+=(2.2*h)*c->w/(norm[d]+h);
 }
 }
 assert(maxbound<=255);
 Best full,left,right;
 int a=0,b=0,positive=0,s=1,l=1;
 for(int d=0;d<N;d++){
 if(d%256==0){
 s=max(1,int(ceil(unit*full.floor()*(1-eps))));
 if(d<1024||d%1024==0)l=s;
 assert(s>=l&&full.floor()==left.floor()&&full.floor()==right.floor());
 }
 if(score[d]==0){assert(!bound[d]);continue;}
 positive++;
 assert(bound[d]>=ceil(unit*score[d]*(1-eps)));
 full.add(score[d],d);
 if(bound[d]>=s){a++;left.add(score[d],d);}
 if(bound[d]>=l){b++;right.add(score[d],d);}
 }
 auto wins=full.sorted();
 assert(wins==left.sorted()&&wins==right.sorted());
 int n=take(o),ie=0,se=0;
 assert(n==int(wins.size()));
 for(int k=0;k<10;k++){
 int id=take(o);double val=take<double>(o);
 if(k<n){ie+=id!=-wins[k].second;se+=val!=wins[k].first;}
 }
 out<<qi++<<','<<a<<','<<b<<','<<b-a<<','<<positive<<','<<n<<','<<ie<<','<<se<<'\n';
 small+=a;big+=b;matched+=positive;changed+=a!=b;errors+=se;ids+=ie;num+=n;
 }
 assert(o.peek()==EOF);
 cout<<"queries "<<qi<<" positive "<<matched<<" small "<<small<<" big "<<big<<" extra "<<big-small<<" changed "<<changed<<" winners "<<num<<" id_errors "<<ids<<" score_errors "<<errors<<endl;
}
