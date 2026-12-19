"""Build the frozen rankers and independent native adapters."""

import hashlib
import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

from common import ROOT, WORK, DATA, require, verify, digest
from prepare import store

BIN = WORK / "bin"
SRC = ROOT / "src"
BENCH = ROOT / "bench"
JAVA = BENCH / "java"
FLAGS = [
    "-mcpu=native",
    "-std=c++20",
    "-O3",
    "-ffp-contract=off",
    "-fno-fast-math",
    "-Wall",
    "-Wextra",
]
CURRENT = "10.6.1"
# Chosen solely by buildability, before any application timing.
LTO = {"infino-lto": ("thin", "16"), "tantivy-lto": ("fat", "1")}
OLD = "10.6.0"
HISTORY = [
    "packed",
    "early",
    "one",
    "pair",
    "adaptive",
    "equal",
    "transpose",
    "fixed",
    "high",
    "small",
    "small-high",
    "basic",
    "larger",
    "fused",
    "separate",
    "trans-equal",
    "relative",
]
MODES = dict(packed="stock", early="early", one="one", adaptive="splitdyn")


def change(s, before, after):
    require(s.count(before) == 1, "Source changed: " + before)
    return s.replace(before, after)


# The original ablation generator. Never used on the competition variant.
def without_skip(s):
    start = s.index("            auto a=vld1q_u8(sums+j)")
    return s[:start] + s[s.index("            for(u32 k=j;", start) :]


def without_fusion(s):
    start = s.index("    if(!nd) {")
    return (
        s[:start]
        + """    std::memset(sums,0,len);
    const auto mask=vdupq_n_u8(15);
    for(u32 t=0;t<nd;++t){
        const u8 *ptr=terms[t].p+first/2;
        const auto lut=terms[t].lut;
        for(u32 j=0;j<len;j+=32){
            auto codes=vld1q_u8(ptr+j/2);
            auto x=vqtbl1q_u8(lut,vandq_u8(codes,mask));
            auto y=vqtbl1q_u8(lut,vshrq_n_u8(codes,4));
            vst1q_u8(sums+j,vaddq_u8(vld1q_u8(sums+j),x));
            vst1q_u8(sums+j+16,vaddq_u8(vld1q_u8(sums+j+16),y));
        }
    }"""
        + s[s.index("\n}\ninline void exact", start) :]
    )


def compiler():
    require(
        platform.machine() in ("aarch64", "arm64"),
        "C++ runs require native Arm64. Offline audit runs anywhere.",
    )
    return os.environ.get("CXX", "clang++" if platform.system() == "Darwin" else "c++")


# Hash the templates with the same launcher guard as the generated binaries.
# A smaller temporary workspace is a different experiment.
BATCH_SOURCES = {
    "fixed": "90dddd348a29a830ece3b96ff113ced8982bc12e5e272ab999ce6abd4fbd9020",
    "small": "4f4d54eb4197aed910472dad989268d4d1e2261310be9541d97fe4d6ee8eca5b",
    "high": "710c2d2b60e686185aa242c1c7ae5266f5b6679c18ed2a4fe3f0bf336494a583",
    "small-high": "816a38659ade017afd39e952b02a22a4c5c6dda112956c8d20ae240be50958be",
}


def check_batch_sources():
    for key, sha in BATCH_SOURCES.items():
        historical_batch(key)


def historical_batch(key):
    base = "stream125" if key in ("high", "small-high") else "stream"
    s = (SRC / (base + ".cpp")).read_text()
    if key in ("small", "small-high"):
        s = change(s, "u32 len=first<group_size?256:group_size;", "u32 len=256;")
    require(hashlib.sha256(s.encode()).hexdigest() == BATCH_SOURCES[key],
            "Batch template checksum mismatch")
    return s


def cpp(name, variants=("relative", "oracle"), *, emit_only=None, work=WORK):
    for line in (ROOT / "docs/candidate.sha256").read_text().splitlines():
        sha, path = line.split()
        verify(ROOT / path, sha)
    data = work / "data" if emit_only is None else ROOT / "results" / (
        "native" if name in ("wiki", "scidocs") else "replay"
    )
    meta = json.loads((data / name / "metadata.json").read_text())
    n, total = meta["documents"], meta["tokens"]
    require(0 < n <= 1 << 20 and 0 < total <= n * 65535, "Unsupported collection")
    if emit_only is None:
        cxx = compiler()
        dest = work / "bin" / name
        dest.mkdir(parents=True, exist_ok=True)
    extra = ["-ldl"] if platform.system() == "Linux" else []
    folder = (work / "generated" if emit_only is None else emit_only) / name
    hashes = {}
    for variant in variants:
        if variant in ("packed", "early", "one", "pair"):
            base = "impact"
        elif variant in ("high", "small-high"):
            base = "stream125"
        elif variant == "trans-equal":
            base = "transpose"
        elif variant in ("oracle", "transpose", "count"):
            base = variant
        elif variant == "adaptive":
            base = "split"
        elif variant == "equal":
            base = "impact"
        elif variant in ("relative", "fixed", "small", "basic", "larger", "fused", "separate"):
            base = "stream"
        else:
            raise ValueError(variant)
        path = folder / variant
        path.mkdir(exist_ok=True, parents=True)
        for header in SRC.glob("*.hpp"):
            data = header.read_text()
            if variant in ("equal", "trans-equal") and header.name == "format.hpp":
                data = change(data, "return freq>n/8;", "return freq>=48000u;")
            (path / header.name).write_text(data)
        s = (SRC / (base + ".cpp")).read_text()
        if name == "nq" and variant in BATCH_SOURCES:
            s = historical_batch(variant)
        if base == "oracle":
            s = change(s, "constexpr U n = 1'000'000;", f"constexpr U n = {n};")
            s = change(s, "total==60'550'778", f"total=={total}")
        elif base != "count":
            s = change(s, "constexpr u32 N=1000000;", f"constexpr u32 N={n};")
            s = change(s, "tokens==60550778", f"tokens=={total}")
            if base in ("stream", "stream125"):
                s = change(
                    s,
                    "group_size%256==0 && N%32==0",
                    "group_size%256==0 && ((N+255)/256)*256>=((N+127)/128)*128",
                )
            if variant == "relative":
                s = change(
                    s, "constexpr u32 cutoff=48000u;", "constexpr u32 cutoff=(6u*N+124u)/125u;"
                )
            if variant == "basic":
                s = change(s, "group_size = 1024", "group_size = 256")
            if variant in ("basic", "larger", "fused"):
                s = without_skip(s)
            if variant in ("basic", "larger", "separate"):
                s = without_fusion(s)
            # Record the template hash before adding the sampler handshake.
            hashes["prepared"] = hashlib.sha256(s.encode()).hexdigest()
            s = change(
                s,
                "    for(u32 p=0;p<warm+reps;++p){",
                """    auto sample=[](const char* label){
        std::cout<<"SAMPLE "<<label<<std::endl;
        string line;
        must(bool(std::getline(std::cin,line)) && line=="go","sampler");
    };
    for(u32 p=0;p<warm+reps;++p){
        if(p==warm)sample("start");""",
            )
            s = change(
                s, "    must(order.left.empty()", '    sample("end");\n    must(order.left.empty()'
            )
        if name in ("nq", "fiqa"):
            recorded = json.loads((ROOT / "results/replay" / name / "builds.json").read_text())
            if variant in recorded:
                require(hashlib.sha256(s.encode()).hexdigest() == recorded[variant]["source"],
                        f"Generated source differs for {name}/{variant}")
            elif name == "fiqa" and variant == "oracle":
                spec = json.loads((ROOT / "inputs/fiqa.json").read_text())
                require(hashlib.sha256(s.encode()).hexdigest() == spec["prepared_source"]["oracle"],
                        "Generated FiQA oracle differs")
        source = path / (variant + ".cpp")
        source.write_text(s)
        if emit_only is not None:
            hashes = {}
            continue
        cmd = [cxx, *FLAGS, str(source), "-o", str(dest / variant), *extra]
        print("Building", name, variant, flush=True)
        subprocess.run(cmd, check=True)
        hashes["source"] = digest(source)
        hashes["binary"] = digest(dest / variant)
        hashes["flags"] = FLAGS + extra
        store(dest / (variant + ".json"), (json.dumps(hashes, indent=2) + "\n").encode())
        hashes = {}


def java_program(name):
    home = os.getenv("JAVA_HOME")
    return str(Path(home) / "bin" / name) if home else name


def jars(version):
    return [WORK / "jars" / f"lucene-{lib}-{version}.jar" for lib in ("core", "misc")]


def classpath(version):
    return os.pathsep.join(str(p) for p in [BIN / version, *jars(version)])


def java(versions=(CURRENT, OLD), offline=False):
    for version in versions:
        out = BIN / version
        out.mkdir(parents=True, exist_ok=True)
        wanted = dict(
            (file, sha)
            for sha, file in (
                line.split() for line in (JAVA / "jars.sha512").read_text().splitlines()
            )
        )
        for jar in jars(version):
            jar.parent.mkdir(exist_ok=True, parents=True)
            package = jar.name.split("-" + version)[0]
            if not jar.exists():
                require(not offline, "Missing cached Lucene binary")
                url = f"https://repo.maven.apache.org/maven2/org/apache/lucene/{package}/{version}/{jar.name}"
                temp = jar.with_suffix(".part")
                subprocess.run(
                    [
                        "curl",
                        "-q",
                        "-fsSL",
                        "--proto",
                        "=https",
                        "--proto-redir",
                        "=https",
                        "--retry",
                        "3",
                        url,
                        "-o",
                        str(temp),
                    ],
                    check=True,
                )
                require(
                    hashlib.sha512(temp.read_bytes()).hexdigest() == wanted[jar.name],
                    "Lucene checksum",
                )
                temp.replace(jar)
            require(
                hashlib.sha512(jar.read_bytes()).hexdigest() == wanted[jar.name], "Lucene checksum"
            )
        subprocess.run(
            [
                java_program("javac"),
                "-cp",
                classpath(version),
                "-d",
                str(out),
                *map(str, sorted(JAVA.glob("*.java"))),
            ],
            check=True,
        )


def rust(which, offline=False):
    package = "infino-101" if which == "infino101" else "rust"
    target = Path(os.environ.get("CARGO_TARGET_DIR", WORK / "cargo")).resolve()
    env = dict(
        os.environ,
        CARGO_TARGET_DIR=str(target),
        CARGO_BUILD_JOBS="1",
        RUSTFLAGS="-C target-cpu=native",
    )
    env.update(CARGO_PROFILE_RELEASE_LTO="false", CARGO_PROFILE_RELEASE_CODEGEN_UNITS="16")
    if which.endswith("-lto"):
        lto, units = LTO[which]
        env.update(CARGO_PROFILE_RELEASE_LTO=lto, CARGO_PROFILE_RELEASE_CODEGEN_UNITS=units)
    feature = "t" if which.startswith("tantivy") else "i"
    report = None
    if feature == "i":
        import infino

        version = "1.0.1" if which == "infino101" else "1.1.0"
        report = infino.compile_target(ROOT, BENCH / package, version, env, offline)
    else:
        subprocess.run(
            [
                "cargo",
                "build",
                "--locked",
                "--release",
                "--features",
                feature,
                "--bin",
                "measured-lexical",
                "--jobs",
                "1",
                *(["--offline"] if offline else []),
            ],
            cwd=BENCH / package,
            env=env,
            check=True,
        )
    BIN.mkdir(parents=True, exist_ok=True)
    shutil.copy2(target / "release/measured-lexical", BIN / which)
    if report is not None:
        report["binary_sha256"] = digest(BIN / which)
        store(
            BIN / (which + ".json"), (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
        )
