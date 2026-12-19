"""Search a UTF-8 file with one document per line and check the answer exhaustively."""
import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

import build
from common import HIT, ROW, require, u32
from prepare import encode, FIELD_LIMIT, tokens


def write_corpus(src, dest):
    count = total = 0
    with src.open(encoding="utf-8") as lines, dest.open("wb") as out:
        out.write(u32(0))
        for count, line in enumerate(lines, 1):
            words = tokens(line)
            require(count <= 1 << 20, "Use at most 1,048,576 documents")
            require(len(words) <= 65535, f"Too many words on line {count}")
            data = " ".join(words).encode("ascii")
            require(len(data) < FIELD_LIMIT, f"Line {count} is 1 MiB or longer after normalization")
            out.write(u32(len(data)))
            out.write(data)
            total += len(words)
        require(total > 0, "The corpus must contain at least one word")
        out.seek(0)
        out.write(u32(count))
    return {"documents": count, "tokens": total}


def search(documents, query):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        data = work / "data/search"
        data.mkdir(parents=True)
        (data / "queries").write_bytes(encode([tokens(query)]))
        meta = write_corpus(documents, data / "text")
        (data / "metadata.json").write_text(json.dumps(meta))
        with redirect_stdout(sys.stderr):
            build.cpp("search", work=work)
        binary = work / "bin/search"
        # One request. The same reader and collector as the comparison use a warm pass.
        (data / "order").write_bytes(struct.pack("<5I", 1, 1, 1, 0, 0))
        subprocess.run([binary / "relative", "text", "queries", "order", "pair", "hits"],
                       cwd=data, env=dict(os.environ, TENTH_DRIVER="1"), check=True,
                       input=b"go\ngo\n", stdout=subprocess.DEVNULL)
        subprocess.run([binary / "oracle", "text", "queries", "reference"], cwd=data,
                       check=True, stdout=subprocess.DEVNULL)
        record = (data / "hits").read_bytes()
        require(record[16:] == (data / "reference").read_bytes(), "Exhaustive check failed")
        _, _, _, n, pairs = ROW.unpack(record)
        return list(HIT.iter_unpack(pairs))[:n]


def main(args):
    parser = argparse.ArgumentParser(prog="run.py search", description=__doc__)
    parser.add_argument("documents", type=Path)
    parser.add_argument("query")
    opts = parser.parse_args(args)
    try:
        hits = search(opts.documents, opts.query)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print("document_id\tscore")
    for doc, score in hits:
        print(f"{doc}\t{score:.17g}")
