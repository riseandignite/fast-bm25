"""Recalculate the numbers from exported timing records. Python 3.10+."""
from collections import defaultdict
from pathlib import Path
import csv, gzip, hashlib, json, statistics as st

HERE = Path(__file__).resolve().parent
def require(test, why):
    if not test:
        raise ValueError(why)

def rows(name):
    f = HERE / name
    with (gzip.open(f, "rt") if name.endswith(".gz") else f.open()) as src:
        yield from csv.DictReader(src)

def pct(x,y):
    return 100*(1-y/x)

def quant(t,p):
    return sorted(t)[(p*len(t)-1)//100]

def wide(name):
    groups = defaultdict(list)
    for d in rows(name):
        key = d["phase" if "phase" in d else "panel"],d["task" if "task" in d else "group"],d["order"],d["code" if "code" in d else "arm"]
        if name=="durations.csv.gz":
            require(int(d["question"])==len(groups[key]),"Question order")
        groups[key].append([int(d[f"ns{i}"]) for i in range(1,5)])
    return groups

def flat(x):
    return [v for row in x for v in row]

def main():
    if (HERE/"SHA256SUMS").exists():
        for line in (HERE/"SHA256SUMS").read_text().splitlines():
            digest,path=line.split(maxsplit=1)
            require(hashlib.sha256((HERE/path).read_bytes()).hexdigest()==digest,path)
        print("Export checksums agree")
    stats=json.loads((HERE/"storage.json").read_text())
    print("Image saved (%)",pct(stats["split_image"],stats["original_image"]))
    print("Postings saved (%)",pct(stats["split_postings"],stats["original_postings"]))
    print("Spare field overflows",stats["sparse"]-stats["fits_spare"])
    for source,arms,metric,parts in [("cpu.csv.gz",["same","two"],"cpu_ns",3),("keyword.csv.gz",["matched","early"],"elapsed_ns",1)]:
        raw=defaultdict(list)
        for r in rows(source):
            raw[int(r["id"])//120 if parts>1 else 0,r["order"],r["arm"]].append(int(r[metric]))
        for p in range(parts):
            for d in "AB":
                t=[raw[p,d,a] for a in arms]
                require(all(len(y)==(960 if parts>1 else 20000) for y in t),source)
                x,y=[(st.mean(v) if parts>1 else quant(v,99))/1000 for v in t]
                print(source,p,d,"mean CPU" if parts>1 else "elapsed p99",x,y,"cut (%)",pct(x,y))
    g=wide("durations.csv.gz")
    stats={}
    for r in rows("summaries.csv"):
        k=r["phase"],r["task"],r["order"],r["code"]
        t=flat(g[k])
        require(len(t)==int(r["calls"])==4*int(r["queries"]),k)
        require(abs(st.mean(t)/1000-float(r["mean_us"]))<1e-6,k)
        for p in (50,90,99):
            require(quant(t,p)/1000==float(r[f"p{p}_us"]),k)
        if k[-1]!="i":
            require(r["truth_sha256"]==r["reply_sha256"] and int(r["mismatch_calls"])==0,k)
        stats[k]=r
    require(len(stats)==len(g),"Coverage")
    print("Checked arithmetic for",len(g),"program runs,",sum(len(v)*4 for v in g.values()),"calls")
    def contrast(phase,task,left,right):
        for d in "AB":
            a,b=[(phase,task,d,t) for t in (left,right)]
            x,y=[quant(flat(g[k]),90)/1000 for k in (a,b)]
            wins=sum(sum(u)>sum(v) for u,v in zip(g[a],g[b]))
            diff=pct(x,y)
            bytes_a,bytes_b=stats[a]["posting_bytes"],stats[b]["posting_bytes"]
            size=f"{(int(bytes_b)/int(bytes_a)-1)*100:+.3f}%" if bytes_a and bytes_b else "n/a"
            if phase=="factorial" and left.split("b")[0]==right.split("b")[0]:
                require(stats[a]["posting_sha256"]==stats[b]["posting_sha256"],"posting hash differs")
            print(phase,task,d,left,"to",right,"p90 us",x,y,"cut %",round(diff,3),"posting change",size,"lower four-call mean",wins,"of",len(g[a]))
    for p,a,b in [("main","pair","stream"),("dynamic","splitdyn","stream"),("isolate","pair48","stream"),("vm1","pair","i"),("vm2","pair","stream")]:
        contrast(p,"nq",a,b)
    for k in ("48000","125001"):
        contrast("factorial","nq","c"+k+"b256","c"+k+"b1024")
    for task in ("fiqa","quora","msmarco"):
        contrast("transfer",task,"pair","stream")
    for task in ("fiqa","quora","scifact","nfcorpus","trec-covid"):
        for a in ("pair","stream"):
            contrast("scale",task,a,"relative")
    work=list(rows("admissions.csv"))
    a,b=[sum(int(x["exact"+s]) for x in work) for s in ("256","1024")]
    print("Modeled admissions",a,b,"extra",b-a,"number of queries",len(work))
    require(all(i==int(r["q"]) for i,r in enumerate(work)), "NQ sequence")
    for changed in (True,False):
        at=[i for i,r in enumerate(work) if (int(r["terms_changing_layout"])>0)==changed]
        for d in "AB":
            for bsize in ("256","1024"):
                x,y=[g["factorial","nq",d,"c"+k+"b"+bsize] for k in ("125001","48000")]
                delta=[(sum(x[i])-sum(y[i]))/4000 for i in at]
                print("Has a word changing layouts",changed,"order",d,"batch",bsize,"wins",sum(t>0 for t in delta),"of",len(at),"median saving in us",st.median(delta))
    overlaps=list(rows("overlap.csv"))
    print("VM1 overlap",sum(int(r["overlap"]) for r in overlaps),"ordered",sum(int(r["ordered"]) for r in overlaps))
    rivals=wide("rivals.csv.gz")
    for keys in [("nq","questions"),("big","public")]:
        for d in "AB":
            print(*keys,d,"mean us",{arm: round(st.mean(flat(rivals[keys+(d,arm)]))/1000,3) for arm in ["one","i","j","t"]})
    totals=defaultdict(lambda:[0,0,0,0])
    for r in rows("updates.csv.gz"):
        a=totals[r["load"],r["order"]]
        a[0]+=r["kind"]=="read"
        a[1]+=int(r["changes"])
        a[2]+=int(r["old_ns"])-int(r["new_ns"])
        a[3]+=int(r["prepare_ns"])+int(r["apply_ns"])
    for k,(n,m,save,cost) in totals.items():
        print(*k,n,"reads",m,"changes. ms saved",save/1e6,"added",cost/1e6,"net saving",(save-cost)/1e6)
    print("Arithmetic checked. The underlying timings and payloads are author-supplied.")
if __name__=="__main__":
    main()
