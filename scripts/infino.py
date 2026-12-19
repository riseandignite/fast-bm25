#!/usr/bin/env python3
"""Build pinned, native Infino and the query driver together on a memory-limited Mac.

The alternative Cargo target avoids constructing an rlib for every API in the
database. Only the package's published modules are resolved, from its registry
source directory. No vendor files are patched. See docs/native.md.
"""

from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tomllib


def require(condition, msg):
    if not condition:
        raise RuntimeError(msg)


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def package_fingerprint(source, expected):
    archive = source.parents[2] / "cache" / source.parent.name / (source.name + ".crate")
    require(fingerprint(archive.read_bytes()) == expected, "Infino archive checksum")
    tree = hashlib.sha256()
    seen = set()
    with tarfile.open(archive, "r:gz") as f:
        for member in sorted(f.getmembers(), key=lambda t: t.name):
            if not member.isfile():
                continue
            name = Path(member.name)
            require(name.parts[0] == source.name and ".." not in name.parts, "Archive layout")
            rel = name.relative_to(source.name)
            data = f.extractfile(member).read()
            require(data == (source / rel).read_bytes(), f"Registry file differs at {rel}")
            tree.update(rel.as_posix().encode() + b"\0" + hashlib.sha256(data).digest())
            seen.add(rel)
    for file in (source / "src").rglob("*"):
        require(not file.is_file() or file.relative_to(source) in seen, "Unexpected source file")
    return dict(verified_files=len(seen), archive=expected, tree=tree.hexdigest())


def invoke_compiler():
    # Cargo supplies the Rust compiler and flags to RUSTC_WORKSPACE_WRAPPER.
    # Preserve the jobserver descriptors. Dependency and build-script commands
    # are forwarded unchanged.
    compiler, *args = sys.argv[1:]
    if args[:2] != ["--crate-name", "measured_lexical"]:
        os.execvp(compiler, [compiler, *args])
    root = Path(os.environ["TENTH_INFINO_ROOT"])
    entry = Path("entry.rs").read_bytes()
    i = next(i for i, arg in enumerate(args) if Path(arg).name == "entry.rs")
    args[i] = "-"
    args.extend(["--cap-lints", "allow"])
    lib = (root / "src/lib.rs").read_bytes()
    doc = b'#![doc = include_str!("../crate-docs.md")]'
    require(lib.count(doc) == 1, "Crate documentation attribute changed")
    # rustc cannot resolve relative include_str! paths on stdin. Point only
    # this documentation attribute at the very same file by absolute path.
    absolute = json.dumps(str(root / "crate-docs.md"), ensure_ascii=False).encode()
    source = lib.replace(doc, b"#![doc = include_str!(" + absolute + b")]")
    options = [args[j + 1] for j, k in enumerate(args[:-1]) if k == "-C"]
    flags = [
        v
        for v in options
        if v.split("=")[0]
        in ("opt-level", "codegen-units", "target-cpu", "panic", "lto", "embed-bitcode", "strip")
    ]
    require("opt-level=3" in flags and "target-cpu=native" in flags, "Unexpected release profile")
    Path("compiler.json").write_text(json.dumps(flags, indent=2) + "\n")
    return subprocess.run(
        [compiler, *args], cwd=root / "src", input=source + b"\n" + entry, close_fds=False
    ).returncode


def graph(metadata):
    packages = {p["id"]: p["name"] + "@" + p["version"] for p in metadata["packages"]}
    nodes = {r["id"]: r for r in metadata["resolve"]["nodes"]}
    (root,) = [k for k in nodes if packages[k].startswith("infino@")]
    todo, result = [root], {}
    while todo:
        pkg = todo.pop()
        if packages[pkg] in result:
            continue
        node = nodes[pkg]
        features = set(node["features"])
        if pkg == root:
            features.discard("i")  # empty switch on the benchmark driver
        result[packages[pkg]] = dict(
            features=sorted(features), uses=sorted(packages[d] for d in node["dependencies"])
        )
        todo.extend(node["dependencies"])
    return result


def app_manifest(published):
    """Retain the actual release package, lints, active features and dependencies."""
    raw = (published / "Cargo.toml").read_text()
    spec = tomllib.loads(raw)
    require(not ({"build-dependencies", "target"} & spec.keys()), "Check target dependency tables")
    require(
        not spec["package"]["autolib"] and spec["package"]["edition"] == "2024", "Package layout"
    )
    cargo = raw[: raw.index("[lib]")].replace(
        'build = "build.rs"',
        "build = " + json.dumps(str(published / "build.rs"), ensure_ascii=False),
    )
    cargo += 'i = []\nt = []\n\n[[bin]]\nname = "measured-lexical"\npath = "entry.rs"\n\n'
    cargo += raw[raw.index("[dependencies.") : raw.index("[dev-dependencies.")]
    cargo += raw[raw.index("[lints.") : raw.index("[profile.")]
    # ureq belongs to the optional remote client. That feature is disabled
    # in both builds and is absent from the original benchmark lock graph.
    cargo = cargo.replace('remote = ["dep:ureq"]', "remote = []")
    start = cargo.index("[dependencies.ureq]")
    cargo = cargo[:start] + cargo[cargo.index("[dependencies.", start + 1) :]
    cargo += "[profile.release]\nopt-level=3\ndebug=0\ncodegen-units=16\nlto=false\n"
    built = tomllib.loads(cargo)
    deps = spec["dependencies"].copy()
    require(
        deps.pop("ureq")["optional"] and built["dependencies"] == deps, "Release dependency drift"
    )
    require(built["features"] == dict(spec["features"], i=[], t=[], remote=[]), "Infino features")
    return cargo


def compile_target(repo, package, version, env, offline):
    """Return provenance. The normal Cargo target also remains available for checks."""

    def metadata(folder, features):
        cmd = [
            "cargo",
            "metadata",
            "--locked",
            "--format-version",
            "1",
            "--filter-platform",
            platform,
            "--features",
            features,
        ]
        if offline:
            cmd.append("--offline")
        return json.loads(subprocess.check_output(cmd, cwd=folder, env=env))

    def locked(text):
        return {
            (r["name"], r["version"], r["checksum"])
            for r in tomllib.loads(text)["package"]
            if "checksum" in r
        }

    platform = next(
        line.split()[1]
        for line in subprocess.check_output(["rustc", "-vV"], text=True).splitlines()
        if line.startswith("host:")
    )
    upstream = metadata(package, "i")
    (inf,) = [p for p in upstream["packages"] if p["name"] == "infino"]
    require(inf["version"] == version, "Wrong engine release")
    source = Path(inf["manifest_path"]).parent
    base = locked((package / "Cargo.lock").read_text())
    (expected,) = [s for p, v, s in base if (p, v) == ("infino", version)]
    report = package_fingerprint(source, expected)
    directory = repo / "work" / ("app-" + version)
    directory.mkdir(exist_ok=True, parents=True)
    (directory / "Cargo.toml").write_text(app_manifest(source))
    lock = (package / "root.lock").read_text()
    require(locked(lock) <= base, "Unexpected dependency")
    (directory / "Cargo.lock").write_text(lock)
    harness = repo / "bench/rust/src/main.rs"
    tail = (
        "extern crate self as infino;\n#[path="
        + json.dumps(str(harness), ensure_ascii=False)
        + "] mod tenth;\nfn main() {tenth::main()}\n"
    )
    (directory / "entry.rs").write_text(tail)
    before = graph(upstream)
    after = graph(metadata(directory, "test-helpers,i"))
    require(before == after, "Not the same resolved dependency graph and features")
    report.update(
        packages=len(before),
        graph_sha256=fingerprint(json.dumps(before, sort_keys=True).encode()),
        entry=tail.replace(str(repo) + "/", ""),
        version=version,
    )
    env = dict(
        env, RUSTC_WORKSPACE_WRAPPER=str(Path(__file__).resolve()), TENTH_INFINO_ROOT=str(source)
    )
    cmd = [
        "cargo",
        "build",
        "--locked",
        "--release",
        "--jobs",
        "1",
        "--features",
        "test-helpers,i",
        "--bin",
        "measured-lexical",
    ]
    if offline:
        cmd.append("--offline")
    # The Cargo target with this entry point has a distinct package identity.
    # Its source is computed in the compiler wrapper. Rebuild it on each use.
    (directory / "compiler.json").unlink(missing_ok=True)
    subprocess.run(cmd, cwd=directory, env=env, check=True)
    report["codegen"] = json.loads((directory / "compiler.json").read_text())
    return report


if __name__ == "__main__":
    if "TENTH_INFINO_ROOT" not in os.environ:
        raise SystemExit("Use python3 run.py compile")
    sys.exit(invoke_compiler())
