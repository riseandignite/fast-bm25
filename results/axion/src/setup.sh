#!/bin/bash
set -euxo pipefail
umask 077
cd "$HOME/fast-bm25-validation"
test "$(uname -m)" = aarch64 && test "$(nproc)" = 4
date -u
sha256sum -c bin/source.sha256
tar -xf source.tar -C repo
(cd repo && sha256sum --check --quiet SHA256SUMS)
sudo env DEBIAN_FRONTEND=noninteractive apt-get -q -o DPkg::Lock::Timeout=180 update
sudo env DEBIAN_FRONTEND=noninteractive apt-get -q -y -o DPkg::Lock::Timeout=180 install --no-install-recommends build-essential file patch python3-venv curl ca-certificates pkg-config libssl-dev clang-18 liblzma-dev gdb time
geturl() { curl -qfsSL --proto '=https' --proto-redir '=https' --retry 3 --max-time 360 "$1" -o "$2"; }
geturl https://static.rust-lang.org/rustup/dist/aarch64-unknown-linux-gnu/rustup-init.sha256 rustup-init.sha256
geturl https://static.rust-lang.org/rustup/dist/aarch64-unknown-linux-gnu/rustup-init rustup-init
sha256sum -c rustup-init.sha256
chmod 700 rustup-init
./rustup-init -y --profile minimal --no-modify-path --default-toolchain 1.95.0
geturl https://download.java.net/java/GA/jdk27.0.1.1/c3a705caf5044be8aa0b09e62be69b20/4/GPL/openjdk-27.0.1.1_linux-aarch64_bin.tar.gz openjdk.tar.gz
echo '7b851f4cdf55ce48dc33584349177aa271df0bbd0ff5711a6e7fcd812ef5a90a  openjdk.tar.gz' | sha256sum -c -
tar xzf openjdk.tar.gz
python3 -m venv venv
venv/bin/python -m pip install --no-cache-dir -r repo/requirements.txt
. bin/environment.sh
cd repo
python -V
python -m pip freeze
java -version
rustc -vV
"$CXX" --version
df -h /
date -u
