"""Make the canonical byte stream and precommit all query orders, without invoking a search engine."""

import hashlib
import json
import random
import re
import struct
import zipfile
from collections import Counter
from pathlib import Path

import wiki
from common import DATA, ROOT, WARM, REPS, checked_write, digest, order, require, u32, verify

TRAIN = "NQ-open.train.jsonl"
wiki.FILES[TRAIN] = (
    "0c93aaf13b12f855628489665e4ef85ffb8573ad444646f11f4fabdc57a0aabf",
    "https://raw.githubusercontent.com/google-research-datasets/natural-questions/"
    "fb26a3073b1fe636c97302890a27b491d6530130/nq_open/NQ-open.train.jsonl",
)
ARCHIVES = {
    "scidocs": (
        "96640201687767c9b1fcc5af7a80b90fb325b37fa25329c2586c25edcfa17ef1",
        25657,
        1000,
        191226,
    ),
    "fiqa": (
        "32c7df99ed21252fdfb2cf3f5673502a8d245ee0c44c4a133570d92ce2b3ad02",
        57638,
        648,
        1218200,
    ),
}
BEIR = "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/"
UNPACK = struct.Struct("<I").unpack
PERMUTATIONS = "ABCD"
FIELD_LIMIT = 1 << 20  # Exclusive byte limit in oracle.cpp::word.


def tokens(s):
    return re.findall("[a-z0-9]+", s.lower())


def fields(row):
    return tokens((row.get("title") or "") + " " + (row.get("text") or ""))


def store(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)


def encode(queries):
    data = bytearray()
    for i, query in enumerate(queries):
        require(0 < len(query) < 250, f"Out-of-domain query {i}: {len(query)} terms")
        data.extend(struct.pack("<7I", i % 120, i % 120, 0, 100, 0, 1, len(query)))
        for word in query:
            b = word.encode("ascii")
            require(len(b) < FIELD_LIMIT, f"Query {i} has a token of 1 MiB or more")
            data.extend(u32(len(b)) + b)
    return bytes(data)


def read_queries(path):
    with path.open("rb") as f:
        while f.read(24):
            (n,) = UNPACK(f.read(4))
            yield [f.read(UNPACK(f.read(4))[0]).decode("ascii") for _ in range(n)]


def read_docs(path):
    with path.open("rb") as f:
        (n,) = UNPACK(f.read(4))
        for i in range(n):
            (length,) = UNPACK(f.read(4))
            require(length < FIELD_LIMIT, f"Document {i + 1} is 1 MiB or more")
            data = f.read(length)
            require(len(data) == length, "Truncated corpus")
            yield i, data.decode("ascii").split()
        require(not f.read(1), "Trailing corpus data")


def documents(path, count, stream):
    tmp = path.with_suffix(".part")
    n = 0
    with tmp.open("wb") as f:
        f.write(u32(count))
        for words in stream:
            n += 1
            require(len(words) <= 65535, f"Document {n} too long")
            body = " ".join(words).encode("ascii")
            require(len(body) < FIELD_LIMIT, f"Document {n} is 1 MiB or more")
            f.write(u32(len(body)))
            f.write(body)
    require(n == count, f"Expected {count} documents, got {n}")
    tmp.replace(path)


def beir(name, cache, root, offline):
    sha, n, m, seed = ARCHIVES[name]
    archive = cache / (name + ".zip")
    wiki.download(archive, sha, BEIR + archive.name, offline)
    with zipfile.ZipFile(archive) as z:
        with z.open(name + "/corpus.jsonl") as f:
            doc_ids = {}

            def corpus():
                for i, line in enumerate(f):
                    d = json.loads(line)
                    doc_ids[str(d["_id"])] = i
                    yield fields(d)

            documents(root / "text.bin", n, corpus())
            require(len(doc_ids) == n, "Duplicate document ID")
        with z.open(name + "/qrels/test.tsv") as f:
            next(f)
            qrels = {}
            for line in f:
                q, d, grade = line.decode().split()
                if int(grade) > 0:
                    qrels.setdefault(q, {})[doc_ids[d]] = int(grade)
        with z.open(name + "/queries.jsonl") as f:
            selected = {
                str(d["_id"]): fields(d) for d in map(json.loads, f) if str(d["_id"]) in qrels
            }
        require(len(selected) == m == len(qrels), "Test coverage")
        # SciDocs uses paper identifiers on both sides. FiQA has independent
        # question and answer number spaces, as in the original experiment.
        if name == "scidocs":
            require(not (set(selected) & set(doc_ids)), "Self-match needs an explicit policy")
        if name == "fiqa":
            old = json.loads((ROOT / "inputs/fiqa.json").read_text())
            ids = ("\n".join(selected) + "\n").encode()
            require(
                old["query_id_sha256"] == hashlib.sha256(ids).hexdigest(), "Historical FiQA IDs"
            )
        store(root / "qrels.json", json.dumps([qrels[q] for q in selected]).encode())
        return n, list(selected.values()), [(name, m, seed)]


def wikipedia(cache, offline):
    wiki.fetch(cache, offline)
    wiki.questions(cache)
    wiki.documents(cache)
    nq = list(read_queries(DATA / "nq.bin"))
    mixed = list(read_queries(DATA / "mixed.bin"))
    seen = {" ".join(row) for row in nq + mixed}
    with (cache / TRAIN).open("rb") as f:
        unique = {" ".join(tokens(d["question"])) for d in map(json.loads, f)}

    def key(s):
        return hashlib.sha256(b"tenth-place/1|" + s.encode("ascii")).digest(), s

    held = sorted(unique - seen, key=key)[:2000]
    require(len(held) == 2000 and all(held), "Fresh panel coverage")
    return (
        1_000_000,
        nq + mixed + [s.split() for s in held],
        [("nq", 3610, 47911217), ("mixed", 2302, 991217), ("fresh", 2000, 191227)],
    )


def toy(root):
    # Above Lucene BP's minimum term frequency. The interleaved columns make an actual
    # reordering testable without weakening the permutation assertion.
    n = 16387
    rnd = random.Random(72)

    def rows():
        for i in range(n):
            row = ["t" + str(i), "stripe" + str(i % 3), "band" + str(i % 2)]
            if i % 3:
                row += ["big"] * (i % 10 + 1)
            if i == 7:
                row += ["big"] * 40 + ["spike"] * 300
            if i == n - 1:
                row += ["last"]
            yield row + ["w" + str(rnd.randrange(400)) for _ in range(i % 21)]

    documents(root / "text.bin", n, rows())
    q = [
        "big",
        "spike last",
        "missing",
        "big big w1",
        "t0",
        "last",
        "w4 w5 w6 w7",
        "w2 w2",
        "spike",
        "last big",
        "big " * 249,
    ]
    q += ["big w" + str(i) + " w" + str(2 * i) for i in range(120)]
    return n, [s.split() for s in q], [("demo", len(q), 191228)]


def schedule(panels, direction):
    """The two historical orders keep their internal order when panels are interleaved."""
    paired = direction in "BD"
    second = 10_000_019 if direction in "CD" else 0
    n = sum(m for _, m, _ in panels)
    out = bytearray(struct.pack("<III", n, WARM, REPS))
    for p in range(WARM + REPS):
        by_panel, labels, offset = [], [], 0
        for i, (name, m, seed) in enumerate(panels):
            within = list(range(m))
            random.Random(seed + second + p).shuffle(within)
            if not second and name in ("nq", "mixed"):
                require(order(name, "A")[p] == within, "Original shuffle changed")
            by_panel.append(iter([k + offset for k in within]))
            labels.extend([i] * m)
            offset += m
        random.Random(1_225_027 + second + p).shuffle(labels)
        ids = [next(by_panel[i]) for i in labels]
        if paired:
            ids.reverse()
        out.extend(struct.pack(f"<{n}I", *ids))
    return bytes(out)


def prepare(name, cache, offline=False):
    root = DATA / name
    root.mkdir(exist_ok=True, parents=True)
    if name == "wiki":
        n, queries, panels = wikipedia(cache, offline)
        corpus = DATA / "text.bin"
    else:
        if name == "demo":
            n, queries, panels = toy(root)
        else:
            n, queries, panels = beir(name, cache, root, offline)
        corpus = root / "text.bin"
    counts = Counter()
    total = nonempty = 0
    # Retain only an integer position for singleton diagnostics.
    candidates = {}
    step = max(1, n // 4096)
    for i, words in read_docs(corpus):
        total += len(words)
        nonempty += bool(words)
        counts.update(set(words))
        if i % step == 0:
            candidates.update(dict.fromkeys(words, i))
    require(i + 1 == n, "Wrong document count")
    if name != "fiqa":
        single = sorted(w for w in candidates if counts[w] == 1)[:64]
        miss = ["tenthplaceabsent" + str(k) for k in range(64)]
        require(len(single) == 64 and not any(counts[w] for w in miss), "Floor controls")
        queries.extend([[word] for word in miss + single])
        panels += [("absent", 64, 191229), ("singleton", 64, 191230)]
        store(root / "singleton.json", json.dumps([candidates[w] for w in single]).encode())
    terms = sorted({w for query in queries for w in query})
    store(root / "df.tsv", "".join(f"{w}\t{counts[w]}\n" for w in terms).encode("ascii"))
    store(root / "queries.bin", encode(queries))
    for d in PERMUTATIONS:
        store(root / (d + ".bin"), schedule(panels, d))
    cutoff = (6 * n + 124) // 125
    features = []
    for group, m, seed in panels:
        for j in range(m):
            q = queries[len(features)]
            cat = group
            if group == "mixed":
                cat = "squad" if j < 1000 else "shortened" if j < 2000 else "game"
            features.append(
                [
                    cat,
                    len(q),
                    len(set(q)),
                    sum(counts[w] >= cutoff for w in set(q)),
                    max(counts[w] for w in q),
                    sum(counts[w] for w in set(q)),
                ]
            )
    store(root / "features.json", json.dumps(features, separators=(",", ":")).encode())
    meta = dict(
        name=name,
        documents=n,
        tokens=total,
        nonempty=nonempty,
        cutoff=cutoff,
        questions=len(queries),
        panels=panels,
        query_terms=len(terms),
        files={
            p.name: digest(p)
            for p in [corpus, *sorted(root.iterdir())]
            if p.name not in ("metadata.json", ".DS_Store") and p.is_file()
        },
    )
    if name == "fiqa":
        old = json.loads((ROOT / "inputs/fiqa.json").read_text())
        for key in ("documents", "questions", "tokens", "cutoff"):
            require(meta[key] == old[key], "FiQA count or cutoff drift")
        for filename, sha in old["inputs"].items():
            require(meta["files"][filename] == sha, "Historical FiQA input mismatch")
    store(root / "metadata.json", (json.dumps(meta, indent=2, sort_keys=True) + "\n").encode())
    print(
        name,
        n,
        "documents,",
        total,
        "tokens,",
        len(queries),
        "queries including controls",
        flush=True,
    )
    return meta
