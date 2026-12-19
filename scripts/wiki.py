"""Download public, hash-pinned files or use verified copies from a local cache."""

from array import array
import json
from pathlib import Path
import re
import struct
import subprocess

from common import (
    DATA,
    IDS,
    N,
    ORDERS,
    PANELS,
    QUERIES,
    REPS,
    SOURCE,
    WARM,
    WIKI,
    checked_write,
    order,
    require,
    u32,
    verify,
)

WIKI_BASE = (
    "https://huggingface.co/datasets/CohereLabs/wikipedia-2023-11-embed-multilingual-v3"
    "/resolve/ade45fb52bd549f5e8c065636fe4160a43c2af36/en/"
)
FILES = {
    "NQ-open.dev.jsonl": (
        "f15567f38099f3615f5b8a685c0aef449c11ad90d3da3735e8d1b98115b40616",
        "https://raw.githubusercontent.com/google-research-datasets/natural-questions/fb26a3073b1fe636c97302890a27b491d6530130/nq_open/NQ-open.dev.jsonl",
    ),
    "queries-full.txt": (
        "a8e8f2c1a4bede53063de22fb13be83b585683da1c28208da4921de73ce254bd",
        "https://raw.githubusercontent.com/infino-ai/search-benchmark-game/d970277e51ad85ba6c507cd0e1c8265b797f4084/queries-full.txt",
    ),
    "train-v2.0.json": (
        "68dcfbb971bd3e96d5b46c7177b16c1a4e7d4bdef19fb204502738552dede002",
        "https://rajpurkar.github.io/SQuAD-explorer/dataset/train-v2.0.json",
    ),
}
SHARDS = [line.split() for line in (SOURCE / "shards.sha256").read_text().splitlines()]
require([n for _, n in SHARDS] == [f"{i:04d}.parquet" for i in range(11)], "Bad shard list")
for sha, filename in SHARDS:
    FILES[filename] = (sha, WIKI_BASE + filename)


def download(target, sha, url, offline=False):
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        require(not offline, f"Missing cached file {target}")
        part = target.with_suffix(target.suffix + ".part")
        print("Fetching", target.name, flush=True)
        subprocess.run(
            [
                "curl",
                "-q",
                "--fail",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "--location",
                "--silent",
                "--show-error",
                "--retry",
                "3",
                "-o",
                str(part),
                url,
            ],
            check=True,
        )
        verify(part, sha)
        part.replace(target)
    verify(target, sha)


def fetch(cache, offline):
    for name, (sha, url) in FILES.items():
        download(cache / name, sha, url, offline)


def encode(queries, panel):
    require(len(queries) == PANELS[panel], f"Wrong row count for {panel}")
    buf = bytearray()
    for row, words in enumerate(queries):
        # The original mixed panel was sampled from a longer schedule.
        # These six metadata fields are skipped by both drivers.
        j = row if panel == "nq" or row < 1000 else row + (4000 if row < 2000 else 8000)
        require(0 < len(words) < 250, "Invalid query length")
        buf.extend(struct.pack("<7I", j % 120, j % 120, 0, 100, 0, 1, len(words)))
        for word in words:
            buf.extend(u32(len(word)))
            buf.extend(word.encode("ascii"))
    checked_write(DATA / f"{panel}.bin", buf, QUERIES[panel])
    for direction in "AB":
        seq = bytearray(struct.pack("<III", len(queries), WARM, REPS))
        for row in order(panel, direction):
            seq.extend(struct.pack(f"<{len(row)}I", *row))
        label = f"{panel}-{direction}"
        checked_write(DATA / f"{label}.bin", seq, ORDERS[label])
    print(f"Verified {panel}, {len(queries):,} queries and both schedules", flush=True)


def questions(cache):
    def text(s):
        return re.findall("[a-z0-9]+", s.lower())

    names = ("NQ-open.dev.jsonl", "train-v2.0.json", "queries-full.txt")
    for name in names:
        verify(cache / name, FILES[name][0])
    with (cache / names[0]).open(encoding="utf-8") as f:
        encode([text(json.loads(row)["question"]) for row in f], "nq")
    squad = json.loads((cache / names[1]).read_bytes())
    source = {
        qa["id"]: qa["question"] for a in squad["data"] for p in a["paragraphs"] for qa in p["qas"]
    }
    selected = (SOURCE / "squad-ids.txt").read_text().splitlines()
    require(len(set(selected)) == len(selected) == 2000, "Bad SQuAD selection")
    drop = set(
        (
            "what when which who why were where in is to how many the on by for an a at do "
            "does did are there with it of or not and had have has that was from as after into "
            "before this their his its whom would about during can s he she they been"
        ).split()
    )
    mixed = []
    for i, uid in enumerate(selected):
        words = text(source[uid].strip())
        mixed.append(words if i < 1000 else [word for word in words if word not in drop])
    raw = [json.loads(s) for s in (cache / names[2]).read_bytes().splitlines()]
    require(len(raw) == 962, "Wrong public search source")
    mixed.extend(text(row["query"]) for row in raw if row["tags"][0] in ("union", "term"))
    encode(mixed, "mixed")


def documents(cache):
    path = DATA / "text.bin"
    if path.exists():
        verify(path, WIKI)
        print("Verified cached 1M snapshot", flush=True)
        return
    import pyarrow as pa
    import pyarrow.parquet as pq

    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    mapping = SOURCE / "source-rows.u32le"
    verify(mapping, IDS)
    dest = array("i", [-1]) * 1_100_000
    require(mapping.stat().st_size == N * 4, "Bad source row count")
    for slot, (idx,) in enumerate(struct.iter_unpack("<I", mapping.read_bytes())):
        require(idx < len(dest) and dest[idx] == -1, "Duplicate or invalid source row")
        dest[idx] = slot
    docs = [None] * N
    find = re.compile("[a-z0-9]+").findall
    for ordinal, (sha, name) in enumerate(SHARDS):
        src = cache / name
        verify(src, sha)
        pf = pq.ParquetFile(src)
        require(pf.metadata.num_rows == 100_000, f"Unexpected size of {name}")
        offset = ordinal * 100_000
        for batch in pf.iter_batches(batch_size=2048, columns=["text"], use_threads=False):
            for raw, body in enumerate(batch.column(0).to_pylist(), offset):
                slot = dest[raw]
                if slot >= 0:
                    docs[slot] = " ".join(find(body.lower())).encode("ascii")
            offset += batch.num_rows
        print("Read", name, flush=True)
    tmp = DATA / "text.partial"
    with tmp.open("wb") as f:
        f.write(u32(N))
        for body in docs:
            f.write(u32(len(body)))
            f.write(body)
    verify(tmp, WIKI)
    tmp.replace(path)
    print("Verified 1M normalized Wikipedia passages", WIKI, flush=True)
