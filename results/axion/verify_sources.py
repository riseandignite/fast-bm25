"""Regenerate measured sources without a compiler, downloaded data or a VM."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build
from common import require, verify


def load(path):
    return json.loads(path.read_text())


def generate(base):
    repo = base / "repo"
    output = repo / "work/generated"
    lock = load(HERE / "phase1/lock.json")
    count = 0
    for name in ("wiki", "scidocs", "nq", "fiqa"):
        if name in ("wiki", "scidocs"):
            records = {}
            for variant in ("relative", "oracle"):
                info = load(HERE / "build" / name / (variant + ".json"))
                require(info["binary"] == lock["binaries"][name][variant][variant],
                        f"Unrecognized binary for {name}/{variant}")
                records[variant] = info
        else:
            records = load(ROOT / "results/replay" / name / "builds.json")
        build.cpp(name, [*records] + ([] if "oracle" in records else ["oracle"]), emit_only=output)
        for variant, info in records.items():
            verify(output / name / variant / (variant + ".cpp"), info["source"])
            count += 1
    require(count == 24, "Unexpected number of source records")
    print(f"{count} C++ files match the recorded builds. FiQA oracle checked separately.", flush=True)
    for folder in ("scripts", "bench", "inputs"):
        shutil.copytree(ROOT / folder, repo / folder, ignore=shutil.ignore_patterns("__pycache__"))
    for folder in ("data", "jars"):
        (repo / "work" / folder).mkdir()
    shutil.copyfile(ROOT / "rust-toolchain.toml", repo / "rust-toolchain.toml")
    (base / "bin").mkdir()
    for filename in ("Load.java", "load.rs", "load.cpp"):
        shutil.copyfile(HERE / "src" / filename, base / "bin" / filename)
    subprocess.run([sys.executable, "-B", HERE / "src/adapt.py"],
                   env=dict(os.environ, BASE=str(base)), check=True)
    checked = 0
    for line in (HERE / "phase2/build/binaries.sha256").read_text().splitlines():
        sha, path = line.split(maxsplit=1)
        if path.startswith(("work/generated/", "bench/")):
            verify(base / "shared" / path, sha)
            checked += 1
        elif path.startswith("work/jars/"):
            require(lock["binaries"]["wiki"]["bp"][Path(path).name] == sha, path)
    require(checked == 8, "Missing shared-index sources")
    print("All 8 shared-index source files and headers match the recorded build.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        generate(Path(tmp))
