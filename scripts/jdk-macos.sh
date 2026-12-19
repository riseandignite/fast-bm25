#!/bin/sh
# Optional, for a clean Apple silicon checkout. Leaves other Java installations alone.
set -eu
cd "$(dirname "$0")/.."
dir=work/toolchain
jdk="$dir/jdk-27.0.1.1.jdk/Contents/Home"
file="openjdk-27.0.1.1_macos-aarch64_bin.tar.gz"
url="https://download.java.net/java/GA/jdk27.0.1.1/c3a705caf5044be8aa0b09e62be69b20/4/GPL/$file"
sum="ba98a8271a715587b25048096380d6d8ccfb38fb2edcd005cd40feb7e60189cc"
test "$(uname -s)" = Darwin && test "$(uname -m)" = arm64 || { echo "Requires Apple silicon" >&2; exit 2; }
mkdir -p "$dir"
if ! test -x "$jdk/bin/javac"; then
  curl -q -fsSL --proto =https --proto-redir =https --retry 3 "$url" -o "$dir/$file"
  printf '%s  %s\n' "$sum" "$dir/$file" | shasum -a 256 -c -
  tar -xzf "$dir/$file" -C "$dir"
fi
"$jdk/bin/javac" -version
printf 'From the checkout root, run\nexport JAVA_HOME="$PWD/%s"\n' "$jdk"
