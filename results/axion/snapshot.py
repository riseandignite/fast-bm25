"""Stage only the files listed in the distribution manifest. Never starts a VM."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def copy_release(dest, prepare):
    dest.mkdir(parents=True)
    source = dest / "source"
    binary = dest / "bin"
    seen = set()
    patch = None
    paths = []
    for line in (ROOT / "SHA256SUMS").read_text().splitlines():
        expected, key = line.split(maxsplit=1)
        path = ROOT / key
        if (path.resolve() != path or not path.is_relative_to(ROOT) or
                ".." in Path(key).parts or key in seen or Path(key).as_posix() != key):
            raise ValueError(f"Invalid file in manifest: {key}")
        data = path.read_bytes()
        if sha256(data).hexdigest() != expected:
            raise ValueError(f"Wrong checksum for {key}")
        seen.add(key)
        if path == HERE / "repeat.patch":
            patch = data
        if path.is_relative_to(HERE):
            if not prepare or path.parent != HERE / "src":
                continue
            target = binary / path.name
        else:
            target = source / key
            paths.append(line + "\n")
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(data)
        target.chmod(0o755 if key == "scripts/infino.py" else 0o644)
    (source / "SHA256SUMS").write_text("".join(paths))
    if not prepare:
        return
    if not patch:
        raise ValueError("Missing patch for the Linux transfer")
    subprocess.run(["patch", "-F", "0", "-p1"], cwd=binary, check=True,
                   input=patch)
    archive = dest / "source.tar"
    with tarfile.open(archive, "w", format=tarfile.USTAR_FORMAT) as tar:
        for path in sorted(source.rglob("*")):
            if not path.is_file():
                continue
            key = path.relative_to(source).as_posix()
            info = tarfile.TarInfo(key)
            info.mode = 0o755 if key == "scripts/infino.py" else 0o644
            info.size = path.stat().st_size
            with path.open("rb") as stream:
                tar.addfile(info, stream)
    (binary / "source.sha256").write_text(sha256(archive.read_bytes()).hexdigest() + "  source.tar\n")
    print("Transfer source.tar and bin/ from", dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="a new, empty destination path")
    parser.add_argument("--prepare", action="store_true", help="also prepare the Linux transfer")
    args = parser.parse_args()
    copy_release(args.directory, args.prepare)
