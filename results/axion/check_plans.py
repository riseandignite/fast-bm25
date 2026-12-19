"""Offline reconstruction of the six phase 2 plans from phase 1 answers and seeds."""
from hashlib import sha256
from pathlib import Path
from random import Random
from struct import pack
from check1 import load, readcsv, stream
from prepare import schedule

HERE = Path(__file__).resolve().parent
FIRST = HERE / "phase1"
LOCK = load(HERE / "phase2/lock.json")
FEATURES = load(FIRST / "wiki/features.json")
SELECTION = readcsv(FIRST / "tables/comparisons.csv")


def digest(b):
    return sha256(b).hexdigest()


def shuffle(n, seed):
    ids = list(range(n))
    Random(seed).shuffle(ids)
    return pack(f"<{n}I", *ids)


def check(panel, n, seed, repetitions):
    ids = [q for q, row in enumerate(FEATURES) if row[0] == panel]
    assert len(ids) == n
    selected = {r["system"]: r["selected"] for r in SELECTION if r["panel"] == panel}
    order = ["relative", selected["Infino"], selected["Lucene"]]
    if panel == "game":
        order.reverse()
    jobs = [job for job in LOCK["jobs"] if job["panel"] == panel]
    assert [job["engine"] for job in jobs] == order
    warm = schedule([(panel, n, seed)], "A")
    windows, block = [], bytearray()
    for r, levels in enumerate(((1, 2, 4), (1, 2, 4), (2, 4, 1), (4, 1, 2))):
        mix = b"".join(shuffle(n, seed + 10000 * (r + 1) + j) for j in range(repetitions))
        for c in levels:
            windows.append(dict(callers=c, round=r, count=n * repetitions, order_sha256=digest(mix)))
            block.extend(pack("<3I", c, int(r != 0), n * repetitions) + mix)
    assert LOCK["windows"][panel] == windows
    for job in jobs:
        engine = job["engine"]
        assert job["tag"] == f"{panel}-{engine}"
        spec = LOCK["plans"][job["tag"]]
        answers = []
        for direction in "AB":
            raw = stream(FIRST / "wiki", f"{direction}-{engine}")
            answers.append(b"".join(raw[q * 124:(q + 1) * 124] for q in ids))
        assert answers[0] == answers[1] and digest(answers[0]) == spec["ref"]
        assert digest(warm) == spec["warm"]
        data = pack("<I", n) + answers[0] + warm[12:12 + 12 * n] + block
        assert digest(data) == spec["plan"], job["tag"]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions must be enabled.")
    check("fresh", 2000, 61219, 16)
    check("game", 302, 81219, 400)
    print("All six plan hashes match, including warm-ups, answers and window permutations.")
