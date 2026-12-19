"""Regenerate outcome checks for already collected IDs. No relevance labels reach a timed process."""

import gzip
import json
import re
import unicodedata
import zipfile
from collections import defaultdict
from pathlib import Path

import wiki
from common import DATA, SOURCE, verify, require
from prepare import ARCHIVES, read_queries, TRAIN, tokens, store
from records import result_ids, sha


def words(s):
    return re.findall(r"\w+|[^\w\s]", unicodedata.normalize("NFD", s).lower())


def phrase(s):
    return " " + " ".join(words(s)) + " "


def aliases(cache):
    # Match the existing post-processing protocol on the ORIGINAL text, not the
    # ASCII-normalized search stream. Aliases are supplied by NQ-Open.
    out = {}
    for name in ("NQ-open.dev.jsonl", TRAIN):
        verify(cache / name, wiki.FILES[name][0])
    with (cache / "NQ-open.dev.jsonl").open("rb") as f:
        for j, obj in enumerate(map(json.loads, f)):
            out[j] = [phrase(s) for s in obj["answer"] if words(s)]
    lookup = {
        " ".join(q): i
        for i, q in enumerate(read_queries(DATA / "wiki" / "queries.bin"))
        if 5912 <= i < 7912
    }
    require(len(lookup) == 2000, "Fresh panel drift")
    with (cache / TRAIN).open("rb") as f:
        for obj in map(json.loads, f):
            q = " ".join(tokens(obj["question"]))
            if q in lookup:
                idx = lookup[q]
                out.setdefault(idx, []).extend(phrase(s) for s in obj["answer"] if words(s))
    require(len(out) == 5610, "NQ-Open question count")
    return out


def wiki_masks(cache, blocks):
    import pyarrow.parquet as pq
    import pyarrow as pa
    import struct

    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    answers = aliases(cache)
    mapping = SOURCE / "source-rows.u32le"
    verify(mapping, wiki.IDS)
    indices = [i for (i,) in struct.iter_unpack("<I", mapping.read_bytes())]
    needed = defaultdict(set)
    for ids in blocks.values():
        for q in answers:
            for d in ids[q]:
                needed[indices[d]].add(q)
    matches = set()
    for file_no, (expected, filename) in enumerate(wiki.SHARDS):
        path = cache / filename
        verify(path, expected)
        offset = 100_000 * file_no
        for batch in pq.ParquetFile(path).iter_batches(
            batch_size=2048, columns=["text"], use_threads=False
        ):
            for i, text in enumerate(batch.column(0).to_pylist(), offset):
                if i not in needed:
                    continue
                body = phrase(text)
                for q in needed.pop(i):
                    if any(a in body for a in answers[q]):
                        matches.add((q, i))
            offset += batch.num_rows
    require(not needed, "Incomplete original Wikipedia text")
    return {
        key: [
            sum(1 << k for k, d in enumerate(hits) if (i, indices[d]) in matches)
            if i in answers
            else -1
            for i, hits in enumerate(ids)
        ]
        for key, ids in blocks.items()
    }


def encode_quality(folder, cache, name):
    home = folder / name
    meta = json.loads((home / "metadata.json").read_text())
    files = {p.name for p in home.glob("*.gz") if len(p.stem) == 64 or p.name == "truth.gz"}
    blocks = {}
    for file in sorted(files):
        payload = gzip.decompress((home / file).read_bytes())
        key = sha(payload)
        require(file == "truth.gz" or file == key + ".gz", "Response hash")
        blocks[key] = result_ids(payload, meta)
    if name == "wiki":
        payload = dict(metric="NQ alias in passage", masks=wiki_masks(cache, blocks))
    else:
        path = cache / (name + ".zip")
        verify(path, ARCHIVES[name][0])
        # Reload official judgments in queries.jsonl order, retaining no text or source IDs.
        relevant = defaultdict(set)
        with zipfile.ZipFile(path) as z:
            with z.open(name + "/qrels/test.tsv") as f:
                next(f)
                for line in f:
                    q, d, grade = line.decode().split()
                    require(int(grade) in [0, 1], "This reader implements binary nDCG")
                    if int(grade) == 1:
                        relevant[q].add(d)
            with z.open(name + "/corpus.jsonl") as f:
                docs = [str(obj["_id"]) for obj in map(json.loads, f)]
            with z.open(name + "/queries.jsonl") as f:
                qs = [str(obj["_id"]) for obj in map(json.loads, f) if str(obj["_id"]) in relevant]
        require(
            len(qs) == len(relevant) == ARCHIVES[name][2] and len(docs) == meta["documents"],
            "BEIR IDs",
        )
        require(
            all(r.issubset(set_docs) for set_docs in [set(docs)] for r in relevant.values()),
            "Dangling judgment",
        )
        masks = {
            key: [
                sum(1 << j for j, d in enumerate(rows[i]) if docs[d] in relevant[q])
                for i, q in enumerate(qs)
            ]
            for key, rows in blocks.items()
        }
        payload = dict(
            metric="BEIR test labels", positive_counts=[len(relevant[q]) for q in qs], masks=masks
        )
    return (json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n").encode()


def quality(folder, cache, name, check=False):
    data = encode_quality(folder, cache, name)
    path = folder / name / "quality.json.gz"
    if check:
        require(gzip.decompress(path.read_bytes()) == data, "Different judgments")
    else:
        store(path, gzip.compress(data, mtime=0))
    print(name, "quality", sha(data), flush=True)
