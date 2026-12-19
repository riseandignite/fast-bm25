#!/usr/bin/env python3
"""fast-bm25. Run with --help for each entry point."""

from pathlib import Path
import argparse
import datetime as dt
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile

if sys.version_info < (3, 11):
    raise SystemExit("Use Python 3.11+.")
if not __debug__:
    raise SystemExit("Run without -O: validation must stay enabled.")
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))
from common import DATA, WORK, require, verify, digest
import build
import history
import host
import gzip
import measure
import prepare
import quality
import rescore
import records
import tables


def fresh(base):
    root = (
        base.resolve()
        if base
        else WORK / "runs" / dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    )
    require(not root.exists(), f"Choose a new --out directory, {root} exists")
    root.mkdir(parents=True)
    print("Writing", root, flush=True)
    return root


def demo(rivals=False):
    # An odd document count exercises the final partial SIMD group. Includes missing terms,
    # repeats, a 249-token request, ties and both sparse and dense frequency overflows.
    prepare.prepare("demo", None)
    variants = ["relative", "one", "pair"]
    build.cpp("demo", [*variants, "oracle"])
    if rivals:
        variants.extend(e for e in measure.A if e not in variants)

    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        root = Path(tmp)
        measure.validate("demo")
        measure.exhaustive("demo", root)
        for e in variants:
            measure.run("demo", e, "A", root)
            records.read_raw(root, "demo", e, "A", e in build.HISTORY)
        packet = root / "demo-evidence"
        records.compact(root, packet, "demo", {"A": variants})
        rescore.produce(packet, "demo")
        meta = json.loads((packet / "demo/metadata.json").read_text())
        rescore.read(packet / "demo", meta)
        for e in variants:
            records.unpack(packet / "demo", e, "A")
    print("Demo passed. Every C++ ID, position and score bit matched the exhaustive result.")


def check_manifest():
    path = ROOT / "SHA256SUMS"
    require(path.is_file(), "Missing checksum list")
    for line in path.read_text().splitlines():
        sha, p = line.split(maxsplit=1)
        verify(ROOT / p, sha)
    print("Repository checksums agree.", flush=True)


def prep(cache, offline):
    for name in ("wiki", "scidocs"):
        prepare.prepare(name, cache, offline)
        measure.validate(name)
        frozen = ROOT / "results/native" / name / "metadata.json"
        if frozen.exists():
            require(
                json.loads(frozen.read_text())
                == json.loads((DATA / name / "metadata.json").read_text()),
                "Normalized data differ from the publication record",
            )


def compile_race(offline):
    for name in ("wiki", "scidocs"):
        build.cpp(name)
    build.java(versions=(build.CURRENT,), offline=offline)
    for binary in dict.fromkeys(measure.RUST[e][0] for e in measure.A if e in measure.RUST):
        build.rust(binary, offline=offline)


def java_runtime():
    """Pin the actual runtime as well as the JARs and application classes."""
    launcher = shutil.which(build.java_program("java"))
    require(launcher, "Java not found. Set JAVA_HOME to the JDK used for this run.")
    home = Path(launcher).resolve().parent.parent
    if not (home / "lib/modules").is_file():
        # The macOS /usr/bin/java launcher may dispatch to a different JDK.
        settings = host.capture(launcher, "-XshowSettings:properties", "-version")
        homes = [
            line.split(" = ", 1)[1]
            for line in settings.splitlines()
            if line.strip().startswith("java.home = ")
        ]
        require(len(homes) == 1, "Cannot locate the JDK. Set JAVA_HOME.")
        home = Path(homes[0])
    vm = "libjvm.dylib" if platform.system() == "Darwin" else "libjvm.so"
    return {
        "launcher": digest(Path(launcher)),
        "java": digest(home / "bin/java"),
        "modules": digest(home / "lib/modules"),
        vm: digest(home / "lib/server" / vm),
    }


def lock(root):
    data = dict(
        orders=measure.ORDERS,
        platform=platform.system(),
        machine=platform.machine(),
        java_runtime=java_runtime(),
        inputs={},
        binaries={},
    )
    for name in ("wiki", "scidocs"):
        measure.validate(name)
        data["inputs"][name] = digest(DATA / name / "metadata.json")
        data["binaries"][name] = {e: measure.signatures(name, e) for e in (*measure.A, "oracle")}
    path = root / "lock.json"
    if path.exists():
        require(
            json.loads(json.dumps(data)) == json.loads(path.read_text()),
            "Files drifted after freeze",
        )
    else:
        (root / "host.json").write_text(json.dumps(host.host(), indent=2, sort_keys=True) + "\n")
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    print("Pre-run manifest", digest(path), flush=True)


def one(root, name, direction, engine):
    frozen = json.loads((root / "lock.json").read_text())
    require(digest(DATA / name / "metadata.json") == frozen["inputs"][name], "Input lock")
    measure.validate(name)
    require(measure.signatures(name, engine) == frozen["binaries"][name][engine], "Binary lock")
    if engine == "oracle":
        measure.exhaustive(name, root)
        if name == "wiki":
            history.reference("nq", (root / name / "oracle.bin").read_bytes()[: 3610 * 124])
        return
    require(engine in measure.ORDERS[direction], "Unscheduled configuration")
    if engine in measure.JVM:
        require(
            frozen.get("java_runtime") == java_runtime(),
            "Java runtime differs from the lock. Restore the original JDK or start a fresh run.",
        )
    measure.run(name, engine, direction, root)
    records.read_raw(root, name, engine, direction, engine == "relative")


def jobs():
    for name in ("wiki", "scidocs"):
        yield name, "-", "oracle"
    for d, engines in measure.ORDERS.items():
        for name in ("wiki", "scidocs") if d in "AC" else ("scidocs", "wiki"):
            for e in engines:
                yield name, d, e


def package(root, cache, out):
    require(not out.exists(), "Select a fresh evidence directory")
    # Keep the checked raw runs available for a retry if a source file is missing.
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".report-") as tmp:
        staging = Path(tmp) / out.name
        staging.mkdir()
        try:
            assemble(root, cache, staging)
        except Exception as error:
            error.add_note(
                f"Checked runs are in {root}. Retry with measure --next --out {root} "
                "and --cache PATH pointing to the original inputs."
            )
            raise
        staging.rename(out)


def assemble(root, cache, out):
    (out / "host.json").write_bytes((root / "host.json").read_bytes())
    original = digest(root / "lock.json") == measure.ORIGINAL
    if original:
        # Only the initial run includes seven one-off processes outside the comparison.
        data = (root / "lock.json").read_bytes()
        (out / "original-lock.json").write_bytes(data)
        focused = measure.focused_manifest(json.loads(data))
        (out / "lock.json").write_text(json.dumps(focused, indent=2, sort_keys=True) + "\n")
    else:
        (out / "lock.json").write_bytes((root / "lock.json").read_bytes())
    for name in ("wiki", "scidocs"):
        orders = dict(measure.ORDERS)
        if original and name == "wiki":
            orders["A"] += measure.EXTRA
        records.compact(root, out, name, orders)
        quality.quality(out, cache, name)
        rescore.produce(out, name)
    tables.produce(out, out / "tables")


def step(root, i, name, direction, engine):
    one(root, name, direction, engine)
    if engine == "oracle":
        marker = root / name / "oracle.done"
    else:
        marker = measure.directory(root, name, engine, direction) / "checked.done"
    marker.write_text(f"{i} {name} {direction} {engine}\n")


def advance(root, cache):
    """Run the same sequence one guarded invocation at a time. No skipping incomplete work."""
    if not root.exists():
        lock(fresh(root))
        return
    require((root / "lock.json").is_file(), "Incomplete lock")
    for i, (name, d, e) in enumerate(jobs(), 1):
        place = root / name if e == "oracle" else measure.directory(root, name, e, d)
        marker = place / ("oracle.done" if e == "oracle" else "checked.done")
        if marker.is_file():
            require(
                (place / ("oracle.bin" if e == "oracle" else "run.json")).is_file(),
                "Previous output missing",
            )
            continue
        require(not place.exists(), f"Partial attempt at {place}. Investigate before restarting.")
        print("Step", i, name, d, e, flush=True)
        step(root, i, name, d, e)
        return
    package(root, cache, root / "evidence")
    print("Completed. See", root / "evidence/tables")


def audit(out):
    folder = ROOT / "results/native"
    check_manifest()
    subprocess.run([sys.executable, "-B", ROOT / "results/history/recount.py"], check=True)
    data = json.loads((folder / "lock.json").read_text())
    require(data["orders"] == {k: list(v) for k, v in measure.ORDERS.items()}, "Schedule lock")
    verify(folder / "original-lock.json", measure.ORIGINAL)
    first = json.loads((folder / "original-lock.json").read_text())
    require(data == measure.focused_manifest(first), "Mismatched manifest projection")
    for e in measure.EXTRA:
        info = json.loads((folder / "wiki" / f"A-{e}.json").read_text())
        require(info["binaries"] == first["binaries"]["wiki"][e], "Preliminary binary changed")
    build.check_batch_sources()
    history.audit_replay(out / "replay")
    for name in ("wiki", "scidocs"):
        verify(folder / name / "metadata.json", data["inputs"][name])
        for d, order in measure.ORDERS.items():
            for code in order:
                info = json.loads((folder / name / f"{d}-{code}.json").read_text())
                require(info["binaries"] == data["binaries"][name][code], "Binary changed")
    history.reference(
        "nq", gzip.decompress((folder / "wiki/truth.gz").read_bytes())[: 3610 * 124], strict=True
    )
    tables.produce(folder, out)
    for csv in sorted((folder / "tables").glob("*.csv")):
        verify(out / csv.name, digest(csv))
    print("All published timing streams and tables reproduced.", out)


def main():
    if sys.argv[1:2] == ["search"]:
        import search
        return search.main(sys.argv[2:])
    cli = argparse.ArgumentParser(description=__doc__, epilog='Search a text file with run.py search FILE "query".')
    cli.add_argument(
        "action",
        choices=[
            "audit",
            "demo",
            "race",
            "history",
            "labels",
            "fixtures",
            "compile",
            "measure",
            "preflight",
            "smoke",
        ],
    )
    cli.add_argument("--cache", type=Path, default=ROOT / "cache", help="Public download directory")
    cli.add_argument(
        "--offline", action="store_true", help="Require preloaded inputs and dependencies"
    )
    cli.add_argument("--out", type=Path, help="Fresh output directory")
    cli.add_argument(
        "--next",
        action="store_true",
        help="Use with measure --out DIR to advance one step at a time",
    )
    args = cli.parse_args()
    if args.next and (args.action != "measure" or not args.out):
        cli.error("--next requires measure and --out")
    os.environ.update(
        OMP_NUM_THREADS="1",
        ARROW_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        VECLIB_MAXIMUM_THREADS="1",
    )
    cache = args.cache.resolve()
    action = args.action
    if args.next:
        return advance(args.out.resolve(), cache)
    if action == "audit":
        return audit(fresh(args.out))
    if action == "demo":
        return demo()
    if action == "history":
        return history.run(cache, fresh(args.out), args.offline)
    if action == "smoke":
        return demo(True)
    if action in ("fixtures", "race", "labels"):
        prep(cache, args.offline)
    if action == "labels":
        check_manifest()
        for name in ("wiki", "scidocs"):
            quality.quality(ROOT / "results/native", cache, name, True)
            rescore.produce(ROOT / "results/native", name, True)
        prepare.prepare("fiqa", cache, args.offline)
        subprocess.run(
            [sys.executable, "-B", ROOT / "results/history/fiqa.py", cache / "fiqa.zip"], check=True
        )
        return
    if action in ("compile", "race"):
        compile_race(args.offline)
    if action == "preflight":
        for name in ("wiki", "scidocs"):
            measure.validate(name)
            for engine in ("lucene", "bp", "infino-lto", "compact-lto"):
                measure.check_index(name, engine)
        return
    if action in ("measure", "race"):
        root = fresh(args.out)
        lock(root)
        for i, (name, d, e) in enumerate(jobs(), 1):
            step(root, i, name, d, e)
        package(root, cache, root / "evidence")
        print("Completed. See", root / "evidence/tables")


if __name__ == "__main__":
    main()
