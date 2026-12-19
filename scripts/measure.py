"""Single-caller native timing. Only the adapters clock individual searches."""

import ctypes
import json
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path

from build import BIN, CURRENT, OLD, HISTORY, MODES, classpath, java_program, jars
from common import ROOT, WORK, DATA, require, digest, verify
from prepare import store

# Keys also appear in docs/protocol.md and the raw record headers.
RUST = {
    "infino": ("infino", "direct"),
    "compact": ("infino", "compact"),
    "compact-lto": ("infino-lto", "compact"),
    "pool": ("infino", "pool"),
    "infino101": ("infino101", "percall"),
    "tantivy": ("tantivy", "plain"),
    "boost": ("tantivy", "boost"),
    "infino-lto": ("infino-lto", "direct"),
    "tantivy-lto": ("tantivy-lto", "plain"),
}
JVM = {
    "lucene": (CURRENT, False),
    "bp": (CURRENT, True),
    "lucene0": (OLD, False),
    "bp0": (OLD, True),
}
# The focused schedule is a projection of the first two original orders.
A = ("lucene", "relative", "compact-lto", "infino-lto", "bp")
ORDERS = {"A": A, "B": A[::-1]}
ORIGINAL = "27248dac834e19041ab63d4e11c57aa03a9c3478e3e953d541cc448505758a08"
# These original observations are retained only in the archive. No paired reverse order.
EXTRA = ("infino101", "boost", "compact", "tantivy-lto", "bp0", "pool", "tantivy")


def focused_manifest(original):
    """Reconstruct the smaller published lock without reselecting engines or binaries."""
    keep = set(A)
    out = dict(original)
    out["orders"] = {d: [e for e in original["orders"][d] if e in keep] for d in ORDERS}
    require(out["orders"] == {d: list(v) for d, v in ORDERS.items()}, "Wrong order projection")
    out["binaries"] = {
        n: {e: h for e, h in x.items() if e in keep or e == "oracle"}
        for n, x in original["binaries"].items()
    }
    return out


def directory(root, name, engine, direction):
    return root / name / (direction + "-" + engine)


def paths(name):
    base = DATA / name
    docs = base / "text.bin" if name not in ("wiki", "nq") else DATA / "text.bin"
    meta = json.loads((base / "metadata.json").read_text())
    return base, docs, meta


def validate(name):
    base, docs, meta = paths(name)
    for k, sha in meta["files"].items():
        verify(docs if k == "text.bin" else base / k, sha)


def exhaustive(name, root):
    base, docs, meta = paths(name)
    destination = root / name
    destination.mkdir(parents=True, exist_ok=True)
    out = destination / "oracle.bin"
    require(not out.exists(), "Use a fresh directory")
    subprocess.run([BIN / name / "oracle", docs, base / "queries.bin", out], check=True)
    require(out.stat().st_size == 124 * meta["questions"], "Truncated exhaustive results")
    for p in [
        "metadata.json",
        "features.json",
        "A.bin",
        "B.bin",
        "C.bin",
        "D.bin",
        "singleton.json",
    ]:
        if (base / p).exists():
            shutil.copyfile(base / p, destination / p)
    print(name, "oracle", digest(out), flush=True)


def arguments(name, engine, direction):
    base, docs, meta = paths(name)
    args = [docs, base / "queries.bin", base / (direction + ".bin")]
    tail = [str(meta["documents"]), str(meta["tokens"]), base / "df.tsv"]
    if engine in RUST:
        binary, variant = RUST[engine]
        return [BIN / binary, *args, "hits.bin", *tail, variant]
    if engine in JVM:
        ver, bp = JVM[engine]
        # Single calling thread, no search executor. The second configuration
        # gives the JVM the host processor count, more heap and extra warm time.
        opts = (
            ["-XX:ActiveProcessorCount=1", "-XX:+UseSerialGC", "-Xmx512m", "-Xms448m"]
            if ver == OLD
            else ["-Xmx1408m", "-Xms512m"]
        )
        return [
            java_program("java"),
            *opts,
            "--add-modules",
            "jdk.incubator.vector",
            "--enable-native-access=ALL-UNNAMED",
            "-Djava.util.logging.config.file=" + str(ROOT / "bench/java/logging.properties"),
            "-Dorg.apache.lucene.vectorization.upperJavaFeatureVersion=27",
            "-Xlog:gc=info,jit+compilation=debug:file=vm.log:uptime,level,tags",
            "-cp",
            classpath(ver),
            "BPMillion" if bp else "MillionLucene",
            *args,
            "hits.bin",
            tail[2],
            tail[1],
            tail[0],
            "0" if ver == OLD or name == "demo" else "20000",
        ]
    require(engine in HISTORY, "Unknown program")
    return [BIN / name / engine, *args, MODES.get(engine, "pair"), "hits.bin"]


def signatures(name, engine):
    if engine in JVM:
        version, bp = JVM[engine]
        cls = "BPMillion" if bp else "MillionLucene"
        binaries = [*jars(version), *sorted((BIN / version).glob(cls + "*.class"))]
    elif engine in RUST:
        binaries = [BIN / RUST[engine][0]]
    else:
        binaries = [BIN / name / engine]
    return {p.name: digest(p) for p in binaries}


def sample(pid):
    # Darwin rusage_info_v6. Both samples are taken while the adapter waits.
    if platform.system() == "Darwin":
        api = ctypes.CDLL("/usr/lib/libproc.dylib")
        buf = (ctypes.c_uint64 * 80)()
        got = api.proc_pid_rusage(pid, 6, ctypes.byref(buf))
        if got:
            return {"sample_error": got}
        fields = {
            0: "user",
            1: "system",
            4: "pageins",
            6: "resident",
            7: "footprint",
            16: "read_bytes",
            17: "write_bytes",
            28: "peak",
            29: "instructions",
            30: "cycles",
            36: "p_user",
            37: "p_system",
            38: "p_instructions",
            39: "p_cycles",
        }
        return {key: buf[2 + idx] for idx, key in fields.items()}
    if platform.system() == "Linux":
        lines = Path(f"/proc/{pid}/status").read_text().splitlines()
        return {
            k: int(row.split()[1]) * 1024
            for k, tag in [("resident", "VmRSS:"), ("peak_rss", "VmHWM:")]
            for row in lines
            if row.startswith(tag)
        }
    return {}


def jvm_diagnostics(path, values):
    start, end = int(values["start_ms"]), int(values["end_ms"])
    provider = re.search(
        r"Java vector incubator API enabled; uses preferredBitSize=(\d+)",
        (path / "stderr.txt").read_text(),
    )
    require(provider, "Check the selected Lucene vector provider")
    pauses, compiled, all_events = [], 0, 0
    for line in (path / "vm.log").read_text().splitlines():
        t = re.match(r"\[([0-9.]+)s\]", line)
        if not t or not start <= 1000 * float(t[1]) <= end:
            continue
        if "compilation" in line:
            all_events += 1
        if "org.apache.lucene." in line and "compilation" in line:
            compiled += 1
        gc = re.search(r"Pause .*? ([0-9.]+)ms", line)
        if gc:
            pauses.append(float(gc[1]))
    return {
        "vector_bits": int(provider[1]),
        "all_jit_events": all_events,
        "lucene_jit_events": compiled,
        "gc_pauses": len(pauses),
        "gc_pause_ms": sum(pauses),
    }


def ticks():
    if platform.system() != "Darwin":
        return [1, 1]
    pair = (ctypes.c_uint32 * 2)()
    require(
        ctypes.CDLL(None).mach_timebase_info(ctypes.byref(pair)) == 0 and pair[1], "Mach timebase"
    )
    return list(pair)


def run(name, engine, direction, root):
    base, docs, meta = paths(name)
    out = directory(root, name, engine, direction)
    out.mkdir(parents=True, exist_ok=False)
    cmd = list(map(str, arguments(name, engine, direction)))
    hashes = signatures(name, engine)
    env = dict(
        os.environ,
        TENTH_DRIVER="1",
        RAYON_NUM_THREADS="1",
        TOKIO_WORKER_THREADS="1",
        OMP_NUM_THREADS="1",
        VECLIB_MAXIMUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
    for key in ("_JAVA_OPTIONS", "JDK_JAVA_OPTIONS", "JAVA_TOOL_OPTIONS", "TENTH_INDEX_ONLY"):
        env.pop(key, None)
    samples = {}
    log = []
    start = time.monotonic_ns()
    with (out / "stderr.txt").open("w") as err:
        with subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=err,
            cwd=out,
            text=True,
            env=env,
        ) as p:
            for line in p.stdout:
                if line.startswith("SAMPLE "):
                    label = line.split()[1]
                    samples[label] = sample(p.pid)
                    samples[label]["elapsed"] = time.monotonic_ns() - start
                    p.stdin.write("go\n")
                    p.stdin.flush()
                else:
                    log.append(line)
            rc = p.wait()
    wall = time.monotonic_ns() - start
    (out / "stdout.txt").write_text("".join(log))
    if rc:
        print((out / "stderr.txt").read_text()[-2600:], flush=True)
        raise RuntimeError(f"{engine} failed with status {rc}. Retained {out}")
    require(list(samples) == ["start", "end"], "Sampler handshake")
    hitfile = out / "hits.bin"
    require(hitfile.stat().st_size == 140 * 4 * meta["questions"], "Wrong response file size")
    stats = dict(re.findall(r"(\w+)=([A-Za-z0-9.]+)", "".join(log)))
    if engine in RUST or engine in JVM:
        require(
            int(stats["tokens"]) == meta["tokens"]
            and int(stats["df_checked"]) == meta["query_terms"],
            "Native index",
        )
    else:
        require(
            int(stats["tokens"]) == meta["tokens"] and int(stats["N"]) == meta["documents"],
            "Snapshot",
        )
    info = dict(
        engine=engine,
        order=direction,
        collection=name,
        binaries=hashes,
        samples=samples,
        process_ns=wall,
        timebase=ticks(),
        stdout=stats,
        sha256=digest(hitfile),
    )
    if engine in JVM:
        info["vm"] = jvm_diagnostics(out, stats)
        # Index is disposable. A unique, newly created run directory owns it.
        shutil.rmtree(out / "lucene-data")
    store(out / "run.json", (json.dumps(info, indent=2, sort_keys=True) + "\n").encode())
    print(name, direction, engine, "OK", info["sha256"], flush=True)
    return out


def check_index(name, engine):
    """No query execution. Check each rival's native representation and resource fit."""
    import tempfile

    require(engine in RUST or engine in JVM, "Only native competitors")
    with tempfile.TemporaryDirectory(dir=WORK) as d:
        env = dict(
            os.environ, TENTH_INDEX_ONLY="1", RAYON_NUM_THREADS="1", TOKIO_WORKER_THREADS="1"
        )
        for k in ("_JAVA_OPTIONS", "JDK_JAVA_OPTIONS", "JAVA_TOOL_OPTIONS"):
            env.pop(k, None)
        subprocess.run(
            arguments(name, engine, "A"), cwd=d, env=env, check=True, stdin=subprocess.DEVNULL
        )
        require(not (Path(d) / "hits.bin").exists(), "Dry run executed a ranking")
