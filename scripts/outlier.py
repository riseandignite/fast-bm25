"""An after-the-fact look at our slowest query in the 302-request subset.

Run directly to inspect the published calls. Add --trace after creating the
public fixtures to reconstruct the filter from word counts and write a per-batch
trace to work/outlier-batches.csv. Also check refreshing every 256 rows.
No timing here.
"""

import argparse
import csv
import gzip
import heapq
import json
import math
import struct
from array import array

from common import DATA, ROOT, WIKI, require, verify
from prepare import read_docs, read_queries
from records import unpack


def slowest(folder):
    home = folder / "wiki"
    meta = json.loads((home / "metadata.json").read_bytes())
    verify(home / "features.json", meta["files"]["features.json"])
    features = json.loads((home / "features.json").read_bytes())
    group = [i for i, values in enumerate(features) if values[0] == "game"]
    require(len(group) == 302, "Changed subset")
    with (folder / "tables/comparisons.csv").open() as f:
        others = [r["selected"] for r in csv.DictReader(f) if r["panel"] == "game"]
    calls, results = {}, {}
    for e in ["relative", *others]:
        tables = [unpack(home, e, order) for order in "AB"]
        calls[e] = {q: [t for _, ts, _, _ in tables for t in ts[q]] for q in group}
        results[e] = [ids for _, _, ids, _ in tables]
    i = max(group, key=lambda q: sum(calls["relative"][q]))
    print("Row (zero-based)", i, "position in the 302 (one-based)", group.index(i) + 1)
    print("Microseconds. All questions, this question, without it. Then its eight calls.")
    for e, times in calls.items():
        x = sum(map(sum, times.values()))
        t = sum(times[i])
        print(e, round(x / 8000 / len(group), 4), round(t / 8000, 4),
              round((x - t) / 8000 / (len(group) - 1), 4),
              [round(ns / 1000, 3) for ns in times[i]])
        print("Shared IDs with the reference in A and B",
              [len(set(a[i]) & set(b[i])) for a, b in zip(results[e], results["relative"])])
    return i


def trace(folder, i):
    """Independent of the timed binary. Recreate both a full heap and a screened one."""
    home = folder / "wiki"
    meta = json.loads((home / "metadata.json").read_bytes())
    verify(DATA / "text.bin", WIKI)
    path = DATA / "wiki" / "queries.bin"
    verify(path, meta["files"]["queries.bin"])
    terms = list(read_queries(path))[i]
    require(len(set(terms)) == len(terms) == 2, "This diagnostic expects two distinct words")
    length = array("I")
    counts = [array("I") for w in terms]
    for d, words in read_docs(DATA / "text.bin"):
        require(d == len(length), "Document order")
        length.append(len(words))
        for x, w in zip(counts, terms):
            x.append(words.count(w))
    n, tokens = len(length), sum(length)
    require(n == meta["documents"] and tokens == meta["tokens"], "Collection statistics")
    df = [sum(v > 0 for v in a) for a in counts]
    w = [math.log((n + 1) / (k + 0.5)) for k in df]
    scale = (254 - len(terms)) / sum(x * 2.2 for x in w)
    eps = 2 ** -38
    lookup = [[math.ceil(2.2 * x * (z / 15) * scale * (1 + eps)) for z in range(16)] for x in w]
    rare = df.index(min(df))
    common = 1 - rare
    locations = [d for d, v in enumerate(counts[rare]) if v]
    print("Document frequencies", list(zip(terms, df)))
    print("Rare word locations (zero-based)", locations)
    print("Maximum integer bound from the common word alone", lookup[common][-1])
    full, screened, short = [], [], []
    total = admitted = admitted_256 = common_only = first_safe = 0
    batches = []

    def checkpoint(end):
        tenth = full[0][0] if len(full) == 10 else 0.0
        next_target = max(1, math.ceil(tenth * scale * (1 - eps)))
        batches.append(dict(
            scanned=end, rare_seen=sum(row < end for row in locations),
            matched=total, admitted=admitted, common_only=common_only,
            tenth=round(tenth, 9), next_threshold=next_target,
            common_ceiling=lookup[common][-1],
        ))

    def offer(heap, score, d):
        pair = (score, -d)
        if len(heap) < 10:
            heapq.heappush(heap, pair)
        elif pair > heap[0]:
            heapq.heapreplace(heap, pair)

    for d, size in enumerate(length):
        if d % 256 == 0:
            tenth_256 = short[0][0] if len(short) == 10 else 0.0
            target_256 = max(1, math.ceil(tenth_256 * scale * (1 - eps)))
        if d % (256 if d < 1024 else 1024) == 0:
            if d:
                checkpoint(d)
            require(sorted(full) == sorted(screened) == sorted(short), "Boundary mismatch")
            score10 = screened[0][0] if len(screened) == 10 else 0.0
            target = max(1, math.ceil(score10 * scale * (1 - eps)))
            if target > lookup[common][-1] and not first_safe:
                first_safe = d
                print("First batch that rules out common-only rows by bound", d,
                      "integer threshold", target, "exact score at rank ten", score10)
        if not (counts[0][d] or counts[1][d]):
            continue
        total += 1
        bound, score = 0, 0.0
        norm = 1.2 * (0.25 + 0.75 * size / (tokens / n))
        for j in (0, 1):
            tf = counts[j][d]
            if tf:
                denom = tokens * (10 * tf + 3) + 9 * size * n
                z = (150 * tf * tokens + denom - 1) // denom
                bound += lookup[j][z]
                score += w[j] * (tf * 2.2) / (tf + norm)
        offer(full, score, d)
        if bound >= target_256:
            admitted_256 += 1
            offer(short, score, d)
        if bound >= target:
            admitted += 1
            common_only += counts[rare][d] == 0
            offer(screened, score, d)
    checkpoint(n)
    require(sorted(full) == sorted(screened) == sorted(short), "Unsafe filter")
    top = sorted(full, reverse=True)
    captured = gzip.decompress((home / "truth.gz").read_bytes())[124*i:124*(i+1)]
    require(struct.unpack_from("<I", captured)[0] == len(top), "Answer count")
    for (value, neg_id), (row, ref) in zip(top, struct.iter_unpack("<Id", captured[4:])):
        require(row == -neg_id and math.isclose(value, ref, rel_tol=1e-14), "Ranking mismatch")
    print("Matching", total, "full scores", admitted, "common-only full scores", common_only)
    print("Full scores with 256 throughout", admitted_256, "difference", admitted - admitted_256)
    print("Winners containing the rare word", sum(counts[rare][-d] > 0 for _, d in top))
    dest = DATA.parent / "outlier-batches.csv"
    with dest.open("w", newline="") as f:
        output = csv.DictWriter(f, fieldnames=list(batches[0]), lineterminator="\n")
        output.writeheader()
        output.writerows(batches)
    print("Wrote", len(batches), "checkpoints to", dest.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    root = ROOT / "results/native"
    q = slowest(root)
    if args.trace:
        trace(root, q)
