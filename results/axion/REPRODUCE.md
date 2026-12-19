# Reproducing the Google Axion comparison

[Results](../../CLOUD_VALIDATION.md) · [Benchmark method](../../docs/protocol.md) · [Data sources](../../NOTICE.md)

## Verify offline

From the repository root on macOS or Linux, use Python 3.12 with `sh`, `patch`, `cmp` and `diff`. Both commands use saved calls. They need no network, compiler, source collections or VM.

```sh
python3.12 run.py audit
sh results/axion/replay.sh python3.12
```

The first command checks the release manifest and reconstructs the M4 tables under `work/runs/`. The second reconstructs both Axion phases in a temporary directory. It ends with `All Axion tables and cross-platform score deltas reproduced byte for byte.`

- **Source.** [verify_sources.py](verify_sources.py) regenerates the C++ comparison and variant sources, checks their build hashes and verifies the eight C++, Rust and Java files used for the shared-index build. The [driver manifest](phase2/build/driver.sha256) covers the measured load driver. An offline replay does not rebuild the binaries.
- **One caller.** The [reader](../../scripts/records.py) reconstructs the original 140 bytes for each of 366,720 calls using durations, answer streams and query permutations. It checks the process hashes and all 73,344 fast-bm25 responses against the Linux exhaustive reference. [check1.py](src/check1.py) uses the query text on a fresh machine. For offline replay, [this patch](docs/check1-offline.patch) identifies `the incredibles` by its unique feature row after verifying the feature file. The replay rebuilds and compares every [phase 1 table](phase1/tables/).
- **Shared index.** [check_plans.py](check_plans.py) reconstructs six plans from the selected layouts, expected responses and schedules. [check2.py](src/check2.py) rebuilds the four CSVs from 72 timing arrays and process samples. The native workers checked each response against their own phase 1 answers. The archive includes the expected response hashes and successful checks, but no separate copy of each of the 4,125,600 returned lists. Verifying those responses again requires a fresh run.
- **Scores.** The [unrounded deltas](docs/score-deltas.csv) compare binary64 responses across platforms. The [math-library check](src/compare_oracles.py) uses [macOS logarithm values](src/darwin-log.txt) to rescore the returned document IDs. This separate check requires the collection.

These checks verify the recorded data and calculations. A fresh measurement will give different times.

## Repeat on a fresh machine

Prepare the transfer locally from the repository root with Python 3.12 and `patch`.

```sh
set -eu
dest=$(mktemp -d)/axion
python3.12 results/axion/snapshot.py "$dest" --prepare
echo "$dest"
```

The [helper](snapshot.py) checks the release manifest and stages a clean source tree, `source.tar` and `bin/`. It copies only listed files. The [patch for fresh runs](repeat.patch) applies to the transfer copy. It checks the CPU count and architecture separately, aborts on worker startup failures and sets a 30-minute timeout for the phase 2 controller. Set `FAST_BM25_PHASE2_TIMEOUT` before `run_task phase2` to change that timeout. The search routines are unchanged. A fresh run records its own driver and binary hashes.

Copy only `source.tar` and `bin/` from the printed directory to `~/fast-bm25-validation/` on an otherwise idle, dedicated machine. We used a four-vCPU Google Axion `c4a-standard-4` with 16 GiB in Oregon, Ubuntu 24.04 Arm64 and a 24 GiB boot disk. Use a fresh Bash login with sudo. Setup installs packages, Rust, a JDK and a Python environment. It needs network access. Check [toolchain versions](phase1/host.json) and the [dependency locks](../../bench/rust/) before comparing results. System packages can change.

### One caller

Run these commands on the Linux machine. Keep the same shell for both phases. Each task writes local output to `logs/<task>.log`. The scripts do not provision or shut down a VM.

```sh
set -euo pipefail
cd "$HOME/fast-bm25-validation"
mkdir logs repo
run_task() { bash bin/start.sh "$1"; }
run_task setup
run_task fixtures
run_task instrument
run_task cpp
run_task neon
. bin/environment.sh
(cd repo && PYTHONPATH=scripts python -c 'import build; build.java(versions=(build.CURRENT,))')
run_task compile_resume
run_task java_check
run_task references
run_task numerics
run_task phase1
run_task secure1
sha256sum -c p1.tar.sha256
```

The fixture step checks the input hashes against the M4 sample. The [Linux patch](src/linux.patch) adds resource sampling at the process barriers. The [C++ check](src/neon.py) steps through the NEON instructions. The Rust build uses three Cargo jobs, 16 codegen units and ThinLTO. The [phase 1 script](src/phase1.sh) records input and binary hashes, checks the reference lock and runs the two orders serially.

Save `p1.tar` and `p1.tar.sha256` on durable storage before continuing. Check `sha256sum -c p1.tar.sha256` there, extract into an empty directory and run `sha256sum -c phase1.sha256` inside it. Compare `phase1/tables/comparisons.csv` with the [recorded ratios](phase1/tables/comparisons.csv).

## Shared-index measurement

From the same working directory on the same machine, run the following steps.

```sh
run_task build2
run_task phase2
run_task secure2
sha256sum -c p2.tar.sha256
```

Copy and verify `p2.tar`, `p2.tar.sha256` and the extracted `phase2.sha256` in the same way. Compare `phase2/summary.csv` with the [recorded results](phase2/summary.csv). Keep each run separate. Check fresh exports for local paths and machine details before sharing. If using a rented VM, remove it and its disk once the results are safe.

The [adapter generator](src/adapt.py) changes the collection loops and adds [Load.java](src/Load.java). All callers share the index. Each owns its query state. [The planner](src/phase2-plan.py) uses the layouts with the lowest phase 1 means. It requires the two orders to agree on each expected answer for the selected panel.

Each process warms up for three passes and makes another pass split across workers before each window. Java also gets 20 seconds of warm-up. Each worker takes the next shuffled request immediately after validating its last result. The native parent times barrier release to completion. Response checking counts toward wall time and CPU and stays outside the ranker clock. Controls time the distributor and clocks alone. We never subtract them.

Each `events.jsonl` contains pairs of process and host samples. The archive measures elapsed time from the start of each pair. Each `wN.bin.gz` begins with a little-endian uint64 window duration followed by one uint64 duration per call in ticket order, all in nanoseconds. Windows 0–2 are controls. Windows 3–11 cover three rounds at one, two and four callers. Each `checked.json` contains the uncompressed array hashes and process status. The [plan lock](phase2/lock.json) records the order hashes.

Peak RSS covers the process lifetime through each sample, including index construction. The RSS and PSS samples include code, mapped pages, input buffers and runtime state. They differ from the macOS physical footprint counter.
