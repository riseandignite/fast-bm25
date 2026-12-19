"""Fail closed on missing calls, drift, incorrect IDs or scores. Preserve reconstructible records."""

import gzip
import hashlib
import json
import math
from pathlib import Path
import struct

from common import REPS, WARM, ROW, RESULT, HIT, require, verify, digest
from prepare import schedule, store
from measure import directory

U64 = struct.Struct("<Q")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def answer(payload, documents):
    n = int.from_bytes(payload[:4], "little")
    require(n <= 10 and len(payload) == RESULT.size, "Result length")
    rows = list(HIT.iter_unpack(payload[4:]))
    require(not any(payload[4 + 12 * n :]), "Nonzero unused rank")
    require(all(d < documents and s > 0 and math.isfinite(s) for d, s in rows[:n]), "Result domain")
    require(all(rows[i][1] >= rows[i + 1][1] for i in range(n - 1)), "Non-descending score")
    ids = tuple(d for d, s in rows[:n])
    require(len(set(ids)) == n, "Duplicate in top ten")
    return ids


def result_ids(block, meta):
    n = meta["questions"]
    require(len(block) == n * 124, "Wrong response set size")
    return [answer(block[i : i + 124], meta["documents"]) for i in range(0, len(block), 124)]


def control_checks(home, ids, truth, meta):
    require([len(x) for x in ids] == [len(x) for x in truth], "Mismatched result counts")
    if (home / "singleton.json").is_file():
        probes = json.loads((home / "singleton.json").read_text())
        require(len(probes) == 64 and ids[-64:] == [(i,) for i in probes], "Wrong singleton row ID")
        require(ids[-128:-64] == [()] * 64, "Unexpected hits for missing terms")


def read_order(buffer, n):
    require(len(buffer) == 12 + 4 * n * (WARM + REPS), "Bad schedule length")
    require(struct.unpack_from("<3I", buffer) == (n, WARM, REPS), "Wrong repetitions")
    for p in range(REPS):
        row = struct.unpack_from(f"<{n}I", buffer, 12 + 4 * n * (WARM + p))
        require(sorted(row) == list(range(n)), "Not a permutation")
        yield row


def read_raw(root, name, engine, direction, exact=False):
    home = root / name
    path = directory(root, name, engine, direction)
    info = json.loads((path / "run.json").read_text())
    require(
        (name, engine, direction) == (info["collection"], info["engine"], info["order"]),
        "Run substitution",
    )
    meta = json.loads((home / "metadata.json").read_text())
    n = meta["questions"]
    data = (path / "hits.bin").read_bytes()
    require(len(data) == n * REPS * ROW.size and sha(data) == info["sha256"], "Corrupt capture")
    order = (home / (direction + ".bin")).read_bytes()
    require(order == schedule(meta["panels"], direction), "Unscheduled permutation")
    truth = (home / "oracle.bin").read_bytes()
    require(len(truth) == n * RESULT.size, "Wrong truth size")
    replies = [None] * n
    clock = bytearray()
    for p, permutation in enumerate(read_order(order, n)):
        for i, q in enumerate(permutation):
            qid, rep, ns, count, hits = ROW.unpack_from(data, (p * n + i) * ROW.size)
            require(
                qid == q and rep == p and 0 <= ns < 2**63, "Wrong call, repetition, or duration"
            )
            result = count.to_bytes(4, "little") + hits
            if p == 0:
                replies[q] = result
            require(result == replies[q], f"Unstable top ten {name}/{engine}/{direction}/{q}")
            clock.extend(U64.pack(ns))
    joined = b"".join(replies)
    if exact:
        require(joined == truth, "Candidate disagrees with exhaustive scoring")
    ids = result_ids(joined, meta)
    control_checks(home, ids, result_ids(truth, meta), meta)
    return info, bytes(clock), joined


def compact(root, dest, name, orders):
    # Do not publish the queries, labels, text, indexes or paths.
    folder = dest / name
    folder.mkdir(parents=True, exist_ok=True)
    for file in ("metadata.json", "features.json", "singleton.json"):
        src = root / name / file
        if src.is_file():
            store(folder / file, src.read_bytes())
    oracle = (root / name / "oracle.bin").read_bytes()
    store(folder / "truth.gz", gzip.compress(oracle, mtime=0))
    for direction, engines in orders.items():
        for engine in engines:
            info, clock, payload = read_raw(root, name, engine, direction, engine == "relative")
            key = direction + "-" + engine
            info.update(clock_sha256=sha(clock), response_sha256=sha(payload))
            store(
                folder / (key + ".json"),
                (json.dumps(info, indent=2, sort_keys=True) + "\n").encode(),
            )
            store(folder / (key + ".ns.gz"), gzip.compress(clock, mtime=0))
            if payload != oracle:
                packed = folder / (sha(payload) + ".gz")
                if not packed.exists():
                    store(packed, gzip.compress(payload, mtime=0))


def unpack(home, engine, direction):
    key = direction + "-" + engine
    info = json.loads((home / (key + ".json")).read_text())
    require(
        (info["collection"], info["order"], info["engine"]) == (home.name, direction, engine),
        "Mislabeled run",
    )
    meta = json.loads((home / "metadata.json").read_text())
    n = meta["questions"]
    truth = gzip.decompress((home / "truth.gz").read_bytes())
    sha_reply = info["response_sha256"]
    replies = (
        truth
        if sha(truth) == sha_reply
        else gzip.decompress((home / (sha_reply + ".gz")).read_bytes())
    )
    require(sha(replies) == sha_reply, "Invalid reply hash")
    if engine == "relative":
        require(replies == truth, "Ranking changed")
    ids = result_ids(replies, meta)
    correct = result_ids(truth, meta)
    control_checks(home, ids, correct, meta)
    times = gzip.decompress((home / (key + ".ns.gz")).read_bytes())
    require(sha(times) == info["clock_sha256"] and len(times) == 8 * REPS * n, "Wrong timings")
    sequence = schedule(meta["panels"], direction)
    require(sha(sequence) == meta["files"][direction + ".bin"], "Schedule mismatch")
    raw = hashlib.sha256()
    by_query = [[] for _ in range(n)]
    for p, perm in enumerate(read_order(sequence, n)):
        for i, q in enumerate(perm):
            ns = U64.unpack_from(times, 8 * (p * n + i))[0]
            require(0 <= ns < 2**63, "Invalid duration")
            by_query[q].append(ns)
            raw.update(struct.pack("<IIQ", q, p, ns))
            raw.update(replies[124 * q : 124 * (q + 1)])
    require(raw.hexdigest() == info["sha256"], "Original raw capture hash mismatch")
    return info, by_query, ids, correct
