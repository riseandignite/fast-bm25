"""Fixed experiment design and formats shared by setup, execution and verification."""

import hashlib
from pathlib import Path
import random
import struct

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
DATA = WORK / "data"
SOURCE = ROOT / "inputs"
PANELS = {"nq": 3610, "mixed": 2302}
SEEDS = {"nq": 47911217, "mixed": 991217}
WARM, REPS = 3, 4
ROW = struct.Struct("<IIQI120s")
HIT = struct.Struct("<Id")
N = 1_000_000
WIKI = "42e28c8523cb84a191995a74b188d4ee048801dedf5b568755958b688a87c19b"
IDS = "e4ce7384449aa45274643c52265c11cbe65af268e7029f1bbb0a21c64a07b082"
QUERIES = {
    "nq": "8b3b268580d0079b36627406494b5f8768bec2e9c8970e8409abde872e21d4f5",
    "mixed": "cba296c5ad4df924ab884b1e311236393a68e87767432a9ac9f9bcfb6f77ffee",
}
ORDERS = {
    "nq-A": "0e550f8e2a3c8c8f9d135e6685987be6729c6ced5c5587936b3ee7223531306b",
    "nq-B": "ae96866d66e6cc6801287f14a3cdd40998047c5385a95154956eb15bbe4e3926",
    "mixed-A": "e26f8cf55bee2a1ccce6e213ad9eb3567a9d1f30a76c22ca9e48a93d6217d0d2",
    "mixed-B": "ab23e9367d7b7d59b40186e4515eab45fe063893c394078e75de87e69296bdad",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for buf in iter(lambda: f.read(1 << 20), b""):
            h.update(buf)
    return h.hexdigest()


def verify(path, expected):
    require(digest(path) == expected, f"Unexpected SHA-256 for {path.name}")


def order(panel, direction):
    require(direction in ("A", "B"), "Bad order")
    passes = []
    for r in range(WARM + REPS):
        ids = list(range(PANELS[panel]))
        random.Random(SEEDS[panel] + r).shuffle(ids)
        if direction == "B":
            ids.reverse()
        passes.append(ids)
    return passes


def u32(x):
    return struct.pack("<I", x)


def checked_write(path, raw, expected):
    require(hashlib.sha256(raw).hexdigest() == expected, f"Mismatch generating {path.name}")
    if path.exists():
        verify(path, expected)
        return
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(raw)
    temp.replace(path)


RESULT = struct.Struct("<I120s")
