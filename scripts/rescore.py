"""After the experiment, rescore only the union of returned rows under the exact reference formula.

This distinguishes ties from different winners. A rival is free to use a different formula.
The calculation uses normalized documents and queries, without using native scores.
"""

from collections import Counter, defaultdict
import gzip
import json
import math
import struct

from common import DATA, HIT, require, verify
from prepare import read_docs, read_queries, store
from records import result_ids, sha

ROW = struct.Struct("<IId")


def compute(home):
    name = home.name
    meta = json.loads((home / "metadata.json").read_text())
    files = meta["files"]
    base = DATA / name
    documents = (DATA if name == "wiki" else base) / "text.bin"
    verify(documents, files["text.bin"])
    verify(base / "queries.bin", files["queries.bin"])
    qs = list(read_queries(base / "queries.bin"))
    n = meta["documents"]
    require(len(qs) == meta["questions"], "Question count")
    needed = defaultdict(set)
    for path in sorted(home.glob("*.gz")):
        if path.name != "truth.gz" and len(path.stem) != 64:
            continue
        raw = gzip.decompress(path.read_bytes())
        for q, ids in enumerate(result_ids(raw, meta)):
            for doc in ids:
                needed[doc].add(q)

    # Count df independently on the normalized stream. Save only the small set
    # of query/document pairs required to check the actual returned rows.
    vocab = {w for query in qs for w in query}
    df = Counter()
    selected = []
    total = 0
    for d, words in read_docs(documents):
        total += len(words)
        df.update(set(words).intersection(vocab))
        if d in needed:
            counts = Counter(words)
            for q in sorted(needed[d]):
                selected.append((q, d, len(words), tuple(counts[w] for w in qs[q])))
    require(d + 1 == n and total == meta["tokens"], "Rescore metadata")
    mean = total / n
    weight = {w: math.log((n + 1.0) / (df[w] + 0.5)) for w in vocab}
    b = bytearray()
    for q, d, length, tfs in sorted(selected):
        norm = 1.2 * (0.25 + 0.75 * length / mean)
        score = 0.0
        for w, tf in zip(qs[q], tfs):
            if tf:
                score += weight[w] * (tf * 2.2) / (tf + norm)
        require(math.isfinite(score) and score > 0, "Returned a document with no matching words")
        b.extend(ROW.pack(q, d, score))
    return bytes(b)


def produce(root, name, check=False):
    home = root / name
    payload = compute(home)
    path = home / "rescore.gz"
    if check:
        archived = gzip.decompress(path.read_bytes())
        require(len(payload) == len(archived), "Wrong rescore length")
        if payload != archived:
            for (q, d, s), (x, y, t) in zip(ROW.iter_unpack(payload), ROW.iter_unpack(archived)):
                require(
                    (q, d) == (x, y) and math.isclose(s, t, rel_tol=1e-14), "Score disagreement"
                )
            print(name, "rescoring differs only within tolerance (possible libm difference)")
    else:
        store(path, gzip.compress(payload, mtime=0))
    print(name, len(payload) // ROW.size, "rescored pairs", sha(payload), flush=True)


def read(home, meta):
    data = gzip.decompress((home / "rescore.gz").read_bytes())
    scores = [{} for _ in range(meta["questions"])]
    for q, d, x in ROW.iter_unpack(data):
        require(
            q < len(scores)
            and d < meta["documents"]
            and d not in scores[q]
            and math.isfinite(x)
            and x > 0,
            "Invalid score row",
        )
        scores[q][d] = x
    truth = gzip.decompress((home / "truth.gz").read_bytes())
    ids = result_ids(truth, meta)
    for i, hits in enumerate(ids):
        ranked = sorted(scores[i], key=lambda d: (-scores[i][d], d))
        require(hits == tuple(ranked[:10]), "Missing higher-scoring row in reference")
        for j, d in enumerate(hits):
            ref = HIT.unpack_from(truth, 124 * i + 4 + j * 12)[1]
            require(scores[i][d] == ref, "Rescoring differs from reference")
    return scores


def compare(indices, ids, correct, scores):
    ties = only_order = unforced = lost_top = losses = 0
    for q in indices:
        reference = correct[q]
        actual = ids[q]
        if reference == actual:
            continue
        a = [scores[q][d] for d in actual]
        b = [scores[q][d] for d in reference]
        if a == b:
            ties += 1
        if set(actual) == set(reference):
            only_order += a != b
        elif sorted(a, reverse=True) == b:
            unforced += 1
        else:
            losses += 1
        lost_top += a[0] < b[0]
    return dict(
        changes_with_only_ties=ties,
        same_set_changed_score_order=only_order,
        different_set_equal_sorted_scores=unforced,
        different_set_lower_scores=losses,
        top1_lower_under_reference=lost_top,
    )
