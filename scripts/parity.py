"""Check whether the two Infino 1.1.0 compiler profiles agree on the synthetic collection.

The optional non-LTO binary is also required. See docs/native.md. No public application questions or timed summaries.
"""

import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

import build
import measure
import prepare
from common import WORK, require


def check(folder, mode, binary, questions):
    args = measure.arguments("demo", mode, "A")
    args[0] = build.BIN / binary
    here = folder / (mode + "-" + binary)
    here.mkdir()
    env = dict(
        os.environ, TENTH_SYNTHETIC_PARITY="1", RAYON_NUM_THREADS="1", TOKIO_WORKER_THREADS="1"
    )
    env.pop("TENTH_INDEX_ONLY", None)
    subprocess.run(
        args, input=b"go\ngo\n", check=True, cwd=here, env=env, stdout=subprocess.DEVNULL
    )
    index = (here / "synthetic-superfile.bin").read_bytes()
    raw = (here / "hits.bin").read_bytes()
    require(len(raw) == 140 * 4 * questions and index, "Incomplete diagnostic")
    # Keep the two u32s identifying each call. Drop only its elapsed nanoseconds.
    answers = b"".join(raw[i : i + 8] + raw[i + 16 : i + 140] for i in range(0, len(raw), 140))
    print(
        mode,
        binary,
        len(index),
        hashlib.sha256(index).hexdigest(),
        hashlib.sha256(answers).hexdigest(),
    )
    return index, answers


def main():
    demo = prepare.prepare("demo", None)
    measure.validate("demo")
    with tempfile.TemporaryDirectory(dir=WORK) as d:
        for mode in ("infino", "compact", "pool"):
            a = check(Path(d), mode, "infino", demo["questions"])
            b = check(Path(d), mode, "infino-lto", demo["questions"])
            require(a[0] == b[0], "Superfiles disagree")
            require(a[1] == b[1], "Rankings disagree")
    print("Infino 1.1.0 synthetic Superfiles, IDs and score bits agree across release profiles.")


if __name__ == "__main__":
    main()
