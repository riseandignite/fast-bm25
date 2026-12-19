"""Run python3 fiqa.py /path/to/fiqa.zip [--strict-bits]. Python 3.10+, no dependencies.

Reads the unmodified public BEIR FiQA archive in its original order. No network,
engine source, timing harness or private text. The optional durations file can
be removed. It only supplies the per-question timing comparison at the end.
"""
from array import array
from bisect import bisect_left
from collections import Counter, defaultdict
import argparse, csv, gzip, hashlib, heapq, json, math, re, struct, zipfile
from pathlib import Path

ARCHIVE = "32c7df99ed21252fdfb2cf3f5673502a8d245ee0c44c4a133570d92ce2b3ad02"
NORMALIZED = "31b7214eca8662752fb53a17cd444252c8345a19737b01669d0f876cb787fac9"
REFERENCE = "177025a153223ea0cfc87b52b5568c0d857e2d2ef519114cbebac99296b48328"
ROW_ORDER = "5eef329a8d25d3de9e929d9907c46f4c62df21c9bb937f0e806d2f3aacdb1a86"

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def tokenize(row):
    s = (row.get("title") or "") + " " + (row.get("text") or "")
    return re.findall(r"[a-z0-9]+", s.lower())

def inputs(src):
    require(hashlib.sha256(src.read_bytes()).hexdigest() == ARCHIVE, "FiQA archive digest differs")
    ratings = defaultdict(dict)
    with zipfile.ZipFile(src) as z:
        for r in z.read("fiqa/qrels/test.tsv").decode().splitlines()[1:]:
            question, doc, score = r.split()
            ratings[question][doc] = int(score)
        queries = [(q["_id"], tokenize(q)) for q in map(json.loads, z.open("fiqa/queries.jsonl"))
                   if q["_id"] in ratings]
        index = {w: (array("I"), array("I")) for key, words in queries for w in words}
        documents, lengths, df = [], [], Counter()
        digest = hashlib.sha256(struct.pack("<I", 57638))
        for i, doc in enumerate(map(json.loads, z.open("fiqa/corpus.jsonl"))):
            words = tokenize(doc)
            documents.append(doc["_id"])
            lengths.append(len(words))
            encoded = " ".join(words).encode("ascii")
            digest.update(struct.pack("<I", len(encoded)) + encoded)
            counts = Counter(words)
            df.update(counts.keys())
            for w, f in counts.items():
                if w in index:
                    index[w][0].append(i)
                    index[w][1].append(f)
    require(len(queries) == len(ratings) == 648 and len(documents) == 57638, "Wrong input sizes")
    require(digest.hexdigest() == NORMALIZED, "Different normalized documents")
    return queries, index, documents, lengths, df, ratings

def main(src, strict):
    queries, index, docs, L, df, grades = inputs(src)
    n, T = len(docs), sum(L)
    relative = (6*n+124)//125
    print(n, "documents,", T, "tokens. Highest document frequencies", df.most_common(5))
    for k in (n//8+1, 48000, relative):
        print("At least", k, "documents,", sum(d >= k for d in df.values()), "dense terms")
    print("and misses the fixed cutoff by", 48000-df["and"])
    factor = [1.2*(0.25+0.75*l/(T/n)) for l in L]
    ids, full = hashlib.sha256(), hashlib.sha256()
    changed = []
    nr_and = only_and = eligible = exact = hits = valid = relevant = 0
    rows = {key: i for i,key in enumerate(docs)}
    require(len(rows)==n, "Repeated document identifier")
    no_terms = under_cap = no_terms_q = under_cap_q = 0
    def frequencies(i, vocab):
        out = {}
        for w in vocab:
            ids_, counts = index[w]
            pos = bisect_left(ids_, i)
            if pos < len(ids_) and ids_[pos] == i:
                out[w] = counts[pos]
        return out
    for qi, (qid, words) in enumerate(queries):
        switched = {w for w in words if relative <= df[w] < 48000}
        changed.append(bool(switched))
        nr_and += "and" in words
        only_and += switched == {"and"}
        # Iterate the whole term lists in input word order, including repetitions.
        # Scores start at zero, including documents with no matching word.
        qs = [w for w in words if df[w]]
        copies = Counter(qs)
        wt = {w: math.log((n+1.0)/(df[w]+0.5)) for w in copies}
        score = [0.0]*n
        for w in qs:
            for i, f in zip(*index[w]):
                score[i] += wt[w]*(2.2*f)/(f+factor[i])
        top = heapq.nlargest(10, range(n), key=score.__getitem__)
        require(score[top[-1]] > 0, "Expected ten positives")
        ids.update(struct.pack("<10I", *top))
        full.update(struct.pack("<I", 10))
        for i in top:
            full.update(struct.pack("<Id", i, score[i]))
        # Use only explicit positives for this post-hoc overlap diagnostic.
        positive_ids = {d for d, v in grades[qid].items() if v > 0}
        overlap = sum(docs[i] in positive_ids for i in top)
        hits += overlap > 0
        valid += overlap
        relevant += len(positive_ids)
        # Hold weights, observed cutoff and the set of matching terms fixed.
        # This is a mathematical upper limit, not a new retrieval experiment.
        caps = []
        for key in sorted(positive_ids):
            row = rows[key]
            present = frequencies(row, copies)
            cap = sum(2.2*wt[w]*copies[w] for w in present)
            caps.append(cap)
            require(cap+1e-10 >= score[row], "Invalid upper bound")
            no_terms += not present
            under_cap += cap+1e-10 < score[top[-1]]
            if qid == "3759":
                print("Labeled document",key,"counts",present,"upper limit",cap,"actual",score[row])
        no_terms_q += max(caps)==0
        under_cap_q += max(caps)+1e-10 < score[top[-1]]
        # Reconstruct the byte test independently of storage. Both representations
        # supply the same per-document code, including zero for an absent word.
        scale = (254-len(qs))/sum(k*wt[w]*2.2 for w,k in copies.items())
        bounds = [0]*n
        budget = 0
        for w,k in copies.items():
            table = [k*math.ceil(2.2*wt[w]*(z/15)*scale*(1+2**-38)) for z in range(16)]
            budget += table[-1]
            for i,f in zip(*index[w]):
                den = (10*f+3)*T + 9*L[i]*n
                z = (150*f*T+den-1)//den
                bounds[i] += table[z]
        require(budget <= 255, "Byte budget exceeded")
        leaders = []
        survivors = matches = 0
        for i,v in enumerate(score):
            if (i < 1024 and i%256 == 0) or i%1024 == 0:
                cut = leaders[0][0] if len(leaders) == 10 else 0.0
                target = max(1, math.ceil(cut*scale*(1-2**-38)))
            if bounds[i] < v*scale or bounds[i] > budget:
                raise ValueError("Invalid bound")
            matches += v > 0
            if bounds[i] >= target:
                survivors += 1
                if len(leaders) < 10:
                    heapq.heappush(leaders, (v, -i))
                else:
                    heapq.heappushpop(leaders, (v, -i))
        require([-j for v,j in sorted(leaders, reverse=True)] == top, "Different survivors")
        eligible += matches
        exact += survivors
        if qid == "3759":
            print("Query 3759", qi, [(w,df[w]) for w in words], "changed", switched)
            print("Matched", matches, "survived", survivors, "labeled hits", overlap)
            for k in (48000, relative):
                print("Cutoff",k,"sparse entries",sum(df[w] for w in copies if df[w]<k),
                      "dense columns",sum(df[w]>=k for w in copies))
            ranked = sorted((i for i,v in enumerate(score) if v>0), key=lambda i: (-score[i],i))
            print("Public IDs in the top ten", [docs[i] for i in top])
            print("Top ten term counts", [frequencies(i,copies) for i in top])
            print("Tenth score",score[top[-1]],"maximum per occurrence", {w:2.2*wt[w] for w in copies})
            for doc in sorted(positive_ids):
                row = docs.index(doc)
                print("Marked ID",doc,"rank",ranked.index(row)+1 if score[row]>0 else "no matching word")
            require((matches,survivors)==(15935,171), "Different worked example")
    print(n*len(queries), "scores checked.", eligible, "positive,", exact, "admitted by bound")
    print("Queries with storage changes", sum(changed), "with and", nr_and, "only and changes", only_and)
    print("Top ten contains a known positive for", hits, "of", len(queries), "questions")
    print("Retrieved positive pairs", valid, "of", relevant, "(missing labels do not prove irrelevance)")
    print("Zero shared terms, labeled pairs and queries with every labeled pair affected",no_terms,no_terms_q)
    print("Below the tenth score even at the term caps, labeled pairs and queries with all labels affected",under_cap,under_cap_q)
    print("Ordered IDs", ids.hexdigest())
    print("Records", full.hexdigest())
    require(ids.hexdigest() == ROW_ORDER, "Row ID order differs")
    if full.hexdigest() != REFERENCE:
        print("Different score bits. Platform math libraries can differ.")
        require(not strict, "Strict comparison requested")
    else:
        print("All ordered IDs and score bits agree with the Mac digest.")
    source = Path(__file__).with_name("durations.csv.gz")
    if source.exists():
        data = {}
        with gzip.open(source, "rt") as h:
            for r in csv.DictReader(h):
                if (r["phase"],r["task"]) == ("scale","fiqa"):
                    data[r["order"],r["code"],int(r["question"])] = sum(int(r[f"ns{i}"]) for i in range(1,5))/4000
        for d in "AB":
            wins = [data[d,"relative",i]<data[d,"stream",i] for i in range(648)]
            for flag in (True,False):
                ix = [i for i in range(len(changed)) if changed[i] == flag]
                print(d, "storage changed", flag, "wins", sum(wins[i] for i in ix), "of", len(ix))
            j = [k for k,t in queries].index("3759")
            print(d,"3759 microseconds",[(a,data[d,a,j]) for a in ("pair","stream","relative")])

if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archive", type=Path)
    cli.add_argument("--strict-bits", action="store_true")
    args = cli.parse_args()
    main(args.archive,args.strict_bits)
