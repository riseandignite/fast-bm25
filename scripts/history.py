"""Recreate the isolated NQ experiments and the fixed-to-relative cutoff change."""

import csv
import json
import hashlib
import platform
import subprocess
from pathlib import Path

import build
import measure
import records
from common import ROOT, DATA, WORK, QUERIES, ORDERS, WIKI, require, verify, digest
from prepare import store, prepare
from tables import qstats, save

CODES = {
    "packed": "stock",
    "early": "early",
    "one": "one",
    "pair": "pair",
    "adaptive": "splitdyn",
    "equal": "pair48",
    "transpose": "transpose",
    "trans-equal": "trans48",
    "fixed": "stream",
    "high": "stream125",
    "small": "c48000b256",
    "small-high": "c125001b256",
    "relative": "stream",
    "larger": "larger",
    "fused": "fused",
    "basic": "basic",
    "separate": "separate",
}


def prep_nq():
    name = "nq"
    home = DATA / name
    home.mkdir(parents=True, exist_ok=True)
    # Use the original 3,610-question schedule on its own, rather than the new interleaving.
    for src, filename, sha in [
        ("nq.bin", "queries.bin", QUERIES["nq"]),
        ("nq-A.bin", "A.bin", ORDERS["nq-A"]),
        ("nq-B.bin", "B.bin", ORDERS["nq-B"]),
    ]:
        path = DATA / src
        verify(path, sha)
        store(home / filename, path.read_bytes())
    verify(DATA / "text.bin", WIKI)
    meta = dict(
        name=name,
        documents=1_000_000,
        tokens=60550778,
        questions=3610,
        panels=[("nq", 3610, 47911217)],
        files={f: digest(home / f) for f in ["A.bin", "B.bin", "queries.bin"]},
    )
    meta["files"]["text.bin"] = WIKI
    store(home / "metadata.json", (json.dumps(meta, indent=2) + "\n").encode())


def programs(name):
    return build.HISTORY if name == "nq" else ["pair", "fixed", "relative"]


def reference(panel, payload, strict=False):
    """Compare ordered binary answers, including all double-precision scores, with the old M4."""
    phase, n = {"fiqa": ("scale", 648), "nq": ("main", 3610)}[panel]
    require(len(payload) == 124 * n, "Reference length")
    with (ROOT / "results/history/summaries.csv").open() as stream:
        saved = {
            row["truth_sha256"]
            for row in csv.DictReader(stream)
            if row["phase"] == phase and row["task"] == panel
        }
    actual = hashlib.sha256(payload).hexdigest()
    require(len(saved) == 1, "Ambiguous saved digest")
    matches = saved == {actual}
    if strict or platform.system() == "Darwin":
        require(matches, "Historical reference mismatch on " + panel)
    print(panel, "historical score-bit agreement", matches, actual, flush=True)
    return matches


def check_historical_postings(name, engine, info):
    # These are arrays, not whole index sizes or resident process bytes.
    code = (
        CODES[engine]
        if name == "nq"
        else {"pair": "pair", "fixed": "stream", "relative": "relative"}[engine]
    )
    with (ROOT / "results/history/summaries.csv").open() as f:
        rows = [
            row
            for row in csv.DictReader(f)
            if row["task"] == name
            and row["code"] == code
            and (name == "nq" or row["phase"] == "scale")
        ]
    expected = {(r["posting_sha256"], int(r["posting_bytes"])) for r in rows if r["posting_sha256"]}
    actual = (info["stdout"]["sha256"], int(info["stdout"]["posting_bytes"]))
    require(expected == {actual}, f"Postings changed: {name} {engine}: {actual} vs {expected}")


def one(root, name, engine, direction):
    path = measure.run(name, engine, direction, root)
    info, _, _ = records.read_raw(root, name, engine, direction, True)
    check_historical_postings(name, engine, info)
    return path


def counters(root):
    directory = root / "nq"
    args = [
        build.BIN / "nq/count",
        DATA / "text.bin",
        DATA / "nq/queries.bin",
        directory / "oracle.bin",
    ]
    subprocess.run(args, cwd=directory, check=True)
    with (
        (directory / "counts.csv").open() as a,
        (ROOT / "results/history/admissions.csv").open() as b,
    ):
        got, expected = list(csv.DictReader(a)), list(csv.DictReader(b))
    require(len(got) == len(expected) == 3610, "Missing query counts")
    for i, (g, e) in enumerate(zip(got, expected)):
        require(
            g["b256"] == e["exact256"]
            and g["b1024"] == e["exact1024"]
            and int(g["query"]) == int(e["q"]) == i
            and int(g["oracle_id_errors"]) == 0
            and int(g["oracle_score_errors"]) == 0,
            f"Admission count mismatch {i}",
        )


def report(root, directions="AB"):
    rows = []
    for name in ("nq", "fiqa"):
        reference(name, (root / name / "oracle.bin").read_bytes())
        for direction in directions:
            for engine in programs(name):
                info, clock, _ = records.read_raw(root, name, engine, direction, True)
                check_historical_postings(name, engine, info)
                times = [t for (t,) in records.U64.iter_unpack(clock)]
                rows.append(
                    dict(
                        panel=name,
                        order=direction,
                        engine=engine,
                        **qstats([times]),
                        posting_bytes=info["stdout"]["posting_bytes"],
                    )
                )
    save(root / "history.csv", rows)
    print("Results and historical posting digests agree. Timings:", root / "history.csv")


def run(cache, root, offline):
    prepare("wiki", cache, offline)
    prepare("fiqa", cache, offline)
    prep_nq()
    for name in ("nq", "fiqa"):
        tests = programs(name)
        build.cpp(name, tests + ["oracle"] + (["count"] if name == "nq" else []))
        measure.exhaustive(name, root)
        if name == "nq":
            counters(root)
        for direction in "AB":
            for engine in tests if direction == "A" else tests[::-1]:
                one(root, name, engine, direction)
    report(root)



def audit_replay(destination):
    """Recover the extractor's verification run without rebuilding any binary."""
    from gzip import decompress

    replay = ROOT / "results/replay"
    rows = []
    for name in ("nq", "fiqa"):
        home = replay / name
        truth = decompress((home / "truth.gz").read_bytes())
        reference(name, truth, strict=True)
        builds = json.loads((home / "builds.json").read_text())
        for engine in programs(name):
            info, calls, _, _ = records.unpack(home, engine, "A")
            require(info["response_sha256"] == records.sha(truth), "Replay answer changed")
            require(info["binaries"][engine] == builds[engine]["binary"], "Replay binary")
            check_historical_postings(name, engine, info)
            rows.append(dict(panel=name, order="A", engine=engine, **qstats(calls),
                             posting_bytes=info["stdout"]["posting_bytes"]))
    save(destination / "history.csv", rows)
    verify(destination / "history.csv", digest(replay / "history.csv"))
    with (replay / "counts.csv").open() as f, (ROOT / "results/history/admissions.csv").open() as g:
        a, b = list(csv.DictReader(f)), list(csv.DictReader(g))
    require(len(a) == len(b) == 3610, "Missing candidate admission counts")
    for j, (x, y) in enumerate(zip(a, b)):
        require(
            int(x["query"]) == int(y["q"]) == j
            and x["b256"] == y["exact256"] and x["b1024"] == y["exact1024"]
            and x["positive"] == y["matched"]
            and int(x["extra"]) == int(x["b1024"]) - int(x["b256"])
            and x["oracle_id_errors"] == x["oracle_score_errors"] == "0",
            f"Admission replay mismatch at question {j}",
        )
    print("Historical replay passed for", len(rows), "builds and all", len(a), "question counts.")
