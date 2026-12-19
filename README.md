# fast-bm25

**Fast BM25 ranking on Arm.**

On 2,000 additional NQ-Open questions over a million Wikipedia passages, fast-bm25 ran **5.09× as fast as Lucene on Apple M4 and 4.73× as fast on Google Axion** by mean ranking time.

We ran the same questions on both machines and averaged eight calls per question. On each machine, our average was lower than Lucene’s for every question.

| One caller, mean ranking time | fast-bm25 | Infino 1.1.0 | Lucene 10.6.1 |
|---|---:|---:|---:|
| Apple M4 Mac mini | **122.3 µs** | 360.3 µs | 622.0 µs |
| Google Axion, Linux | **214.3 µs** | 557.5 µs | 1,013.8 µs |

We asked each engine for its top ten matches on a warm, fixed index in memory. Any query word could match. We timed ranking from prepared queries to IDs and scores, excluding tokenization, text retrieval, and network calls.

The engines use different scoring rules and can return different results. This version of fast-bm25 compiles in the collection size and supports up to 1,048,576 passages.

[Read the C++](src/stream.cpp) · [Algorithm](docs/ranker.md) · [M4 results](docs/results.md) · [Axion results](CLOUD_VALIDATION.md) · [Try it](#try-it) · [Reproduce the benchmarks](#reproduce-it)

## One caller on Apple M4 and Google Axion

Each cell shows the mean ranking time in microseconds on **M4 / Axion**. Lower is faster. We ran the programs in two orders, with four timed calls per question in each order. For each competitor, we used the faster of two index layouts by mean ranking time, choosing separately for each query set and machine.

| Query set | fast-bm25 | Infino 1.1.0 | Lucene 10.6.1 |
|---|---:|---:|---:|
| 3,610 NQ-Open development questions | **122.6 / 214.8** | 360.0 / 557.2 | 625.2 / 1,019.6 |
| 2,000 additional NQ-Open questions | **122.3 / 214.3** | 360.3 / 557.5 | 622.0 / 1,013.8 |
| 1,000 SQuAD questions | **137.6 / 236.0** | 396.5 / 622.7 | 740.7 / 1,205.7 |
| 1,000 other SQuAD questions, shortened | **53.3 / 85.4** | 101.6 / 133.7 | 143.1 / 236.9 |
| 302 term and union queries | 57.1 / 96.8 | **48.7 / 70.9** | 78.2 / 135.8 |
| 1,000 SciDocs queries | **16.7 / 24.8** | 46.7 / 71.7 | 72.8 / 130.1 |

On both machines, fast-bm25 had the lowest mean on five of the six query sets. Our **p99 was below both competitors’ medians on five of six sets on M4 and four of six on Axion**. Our average time was lower than Infino’s on 1,992 of the 2,000 additional questions on M4 and 1,980 on Axion.

The first five rows use the same million Wikipedia passages. SciDocs has 25,657 records. We took 302 short queries from [Search Benchmark, the Game](https://github.com/infino-ai/search-benchmark-game/blob/d970277e51ad85ba6c507cd0e1c8265b797f4084/queries-full.txt) and ran them on our data under our protocol.

Infino had the lowest observed mean on those short queries. It beat us on 200 of 302 queries on M4 and 225 on Axion. The mean comparisons were inconclusive. On each machine, the paired 95% intervals for both mean ratios included 1.0.

## Google Axion under load

We ran one engine at a time on a four-vCPU Google Axion VM. Callers shared one index. Each sent a new request as soon as the last one finished. The table shows completed requests per second (QPS). Higher is better.

| Workload | Callers | fast-bm25 | Infino | Lucene |
|---|---:|---:|---:|---:|
| Additional NQ | 1 | **4,700** | 1,823 | 988 |
| Additional NQ | 2 | **9,502** | 3,658 | 2,009 |
| Additional NQ | 4 | **19,184** | 7,465 | 4,068 |
| 302 short queries | 4 | 46,089 | **62,143** | 31,196 |

On the additional NQ questions, fast-bm25 with one caller handled more requests per second than Lucene with four. With four callers each, fast-bm25 delivered **4.72× Lucene’s throughput and 2.57× Infino’s**. [All caller counts and latencies](results/axion/phase2/summary.csv)

## Where it loses

Take the OR query `the incredibles`. On the Mac, all three engines returned the same set of ten IDs. Infino took **4.9 µs** on average, Lucene **140.5 µs**, and fast-bm25 **2,864.3 µs**.

Only 13 passages contained `incredibles`. We didn’t reach the tenth until passage 760,049. Up to that point, a passage matching only `the` could still take tenth place. After that batch, even the highest possible score for `the` alone fell short.

By then we’d done most of the work. In our [reconstruction](docs/results.md#an-expensive-two-word-query), we computed 583,720 full scores, 583,707 of them for passages matching only `the`. Smaller windows barely helped.

On Axion, the same query took **5,066.2 µs** on average for fast-bm25, **13.0 µs** for Infino, and **246.8 µs** for Lucene. That one query accounted for **17.3% of our single-caller ranking time** across the 302 short queries. All eight calls took longer than our p99 for that set. [All eight calls for each layout](results/axion/phase1/tables/the-incredibles.csv)

Even on a one-word query with just one posting, the ranker still walks the document range.

## CPU time and memory

With four callers on the additional NQ questions, fast-bm25 used **79% less CPU time per completed query than Lucene** and 61% less than Infino. On the short queries, we used 35% more CPU time per query than Infino with four callers.

For NQ with four callers, we recorded each process’s resident set size (RSS) at the start of each of three measurement windows. The largest starting values were 987 MiB for fast-bm25, 174 MiB for Infino, and 694 MiB for Lucene. Our process kept its input buffer.

QPS and process CPU time include the answer checks between calls. These short, closed-loop runs exclude request queues, network time, and text delivery. At the same VM price, the QPS ratio also gives the ratio of queries per compute dollar at the measured load. It doesn’t predict your cloud bill. See the [four-caller p99 values, protocol, and limits](CLOUD_VALIDATION.md#shared-index-throughput-and-compute-cost).

On Wikipedia, macOS reported a physical footprint after warm-up of about 712 MiB for us, 147 MiB for reordered Infino, and 589–609 MiB for reordered Lucene. The programs retained different data. The Mac footprint and Linux RSS counters measure different things.

## What “exact” means

On each machine, we checked all 73,344 single-caller fast-bm25 rankings, including probes, against that machine’s [exhaustive reference](src/oracle.cpp). The IDs matched in order, and every score matched bit for bit.

Across machines, the two reference runs agreed on IDs and order. On Wikipedia, 60 scores differed by one or two floating-point steps.

Under load, we checked all 4,125,600 measured calls against each engine’s own single-caller answers. The engines differ in how they represent document lengths, round scores, and break ties. Passing these checks doesn’t mean they return the same results or that one ranks more relevant passages higher.

[M4 per-question wins and intervals](results/native/tables/comparisons.csv) · [M4 latency distributions](results/native/tables/pooled.csv) · [Scoring and timing boundaries](docs/native.md) · [Benchmark method](docs/protocol.md)

The M4 comparison covers two complete orders of the four planned. We report [seven unpaired runs](results/native/tables/preliminary.csv) separately. They don’t enter the ratios above.

## Try it

You can rebuild the tables from the saved calls without downloading the collections or timing the engines again. To run the benchmarks yourself, see [Apple silicon](#data-and-builds) or [Google Axion](results/axion/REPRODUCE.md#repeat-on-a-fresh-machine).

To check the M4 results, run this from the root of an unmodified checkout with Python 3.11 or later on any platform.

```sh
python3 run.py audit
```

To replay both phases of the [Axion comparison](results/axion/REPRODUCE.md), use Python 3.12, `patch`, and standard shell tools on macOS or Linux.

```sh
sh results/axion/replay.sh python3.12
```

On Apple silicon with a C++20 compiler, build three rankers and compare them with exhaustive scoring on synthetic data.

```sh
python3 run.py demo
```

To search your own text on Arm64, put one document on each line of a UTF-8 file. IDs start at zero. Blank lines keep their IDs. The example compiles for this input and checks every returned ID and score against exhaustive scoring. On Linux it also needs `libcrypto.so.3`.

```sh
printf 'red apple\npear\napple pie\n' > fruit.txt
python3 run.py search fruit.txt "apple pie"
```

Document 2 matches both words and comes first. Document 0 matches only `apple`.

## How it works

Our C++ ranker uses Arm NEON to screen individual passages, then computes full-precision scores for the candidates that can still make the top ten.

In our [reconstruction](results/replay/counts.csv) of the 3,610 NQ-Open development questions, about 841,000 passages matched at least one word per query on average. We computed full scores for just **426** of them.

Suppose tenth place is worth two points. If another passage can score at most 1.91, we can skip it. We round each word’s contribution up when computing that upper bound, so a passage that could tie stays in play.

1. **Build the index.** For words found in at least 4.8% of passages, store two dense rows of four-bit values, one for upper bounds and one for counts. Rarer words use lists. Oversized counts go in exception tables.
2. **Screen a window.** At query time, scale the bounds to fit their sum in one byte per passage. Eight NEON registers hold 128 running totals for the common words. Sparse postings add to the same window. After summation, the ranker rejects groups of 64 if even the largest bound falls short.
3. **Verify the survivors.** Recover exact counts, score in original query order using binary64 arithmetic, and update the top ten. The list updates immediately. The filter takes a fresh threshold at the start of each window.

This design adapts [live-block filtering](https://research.engineering.nyu.edu/~suel/papers/filter.pdf) to individual passages and uses lookup techniques related to [PQ Fast Scan](https://vldb.org/pvldb/vol9/p288-andre.pdf). The same forward pass combines dense and sparse bounds and stages the counts needed for verification.

## What made it faster

Against the adaptive version, p90 on the development questions fell from **452 to 155–156 µs**. Posting data grew 19.8%, from 165 to 198 MB. This was a separate comparison of our own implementations.

- **Fewer threshold checks.** After four windows of 256 passages each, we switched to 1,024 passages per window. With identical posting bytes and workspace, p90 fell by 35.6–39.6% across two storage cutoffs and both run orders. At the 48,000 cutoff, the replay counted 30,033 more full score calculations. The number of windows per query fell from 3,907 to 980.
- **Separate counts.** The packed [four-bit encoding](src/format.hpp) did two jobs. It gave us an upper bound and let us recover the exact count using the passage length, build statistics, and an exception table. On 100,000 passages, this saved 1.46% of the file. Keeping the fields separate used 5.2–5.7% less mean ranking CPU time on two question sets.
- **A proportional cutoff.** A fixed cutoff of 48,000 put the word `and` on the sparse path in FiQA even though it appeared in 82.7% of records. With a cutoff of 4.8% of the collection, p90 on the same 648 questions fell from 112–113 to 47–49 µs at the cost of 36.1% more posting data. [Results varied across collections](results/history/README.md).

[Variant measurements](results/history/README.md) · [Replay of 20 configurations](results/replay/README.md)

## Reproduce it

Run the commands below from the repository root. For fresh timings, use an idle machine plugged into power. See [M4 configuration](results/native/host.json) and [Axion setup and commands](results/axion/REPRODUCE.md#repeat-on-a-fresh-machine).

| **I want to…**                                                          | **Command**             | **Requirements**                                                |
| ----------------------------------------------------------------------- | ----------------------- | --------------------------------------------------------------- |
| Reconstruct the M4 tables from individual calls                         | `python3 run.py audit`  | Python 3.11+, any platform, offline. Use an unmodified checkout |
| Reconstruct the Axion latency and throughput tables | `sh results/axion/replay.sh python3.12` | Python 3.12, macOS or Linux with `patch`, `diff` and `cmp`, offline |
| Try the packed, split and optimized versions against exhaustive scoring | `python3 run.py demo`   | Apple silicon and C++20. Synthetic data, offline                |
| Repeat the individual C++ experiments on Wikipedia and FiQA             | `python run.py history` | Python environment below and C++20                              |
| Recheck the answer indicators and scores from public files              | `python run.py labels`  | Python environment below                                        |
| Repeat the M4 comparison with Infino and Lucene | `python run.py race` | Apple silicon, Python environment, C++20, Rust and a JDK |
| Repeat the Axion comparison and shared-index load test | [Linux instructions](results/axion/REPRODUCE.md#repeat-on-a-fresh-machine) | A dedicated four-vCPU Arm64 Linux machine |

Run `python3 scripts/outlier.py` to see all eight calls on our slowest Game query. After preparing public inputs, add `--trace` to reconstruct the filter.

For a quick check of the variant measurements, run `python3 results/history/recount.py`. The full `audit` also checks the file hashes, M4 response streams, schedules, exact answers, and comparison tables. It can’t vouch for anyone else’s stopwatch.

### Data and builds

For `history`, `labels`, and `race`, use a native Apple silicon terminal with Apple Clang, curl, and Python. The reference machine used Python 3.14.7. The public source files take about 2.5 GiB in the download cache. For a full build, allow 20 GiB of free disk space for downloads, compilers, Cargo intermediates, and run files. The Rust builds can take considerably longer than all the C++ experiments.

```
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python run.py history
```

For the comparison, install Rust through rustup. The [toolchain file](rust-toolchain.toml) selects 1.95.0. Cargo versions are locked separately for [the current releases](bench/rust/Cargo.lock) and [Infino 1.0.1](bench/infino-101/Cargo.lock). Point `JAVA_HOME` to a JDK 27 installation. These commands use the same checksum-verified Apple silicon JDK as our experiment.

```
chmod +x scripts/infino.py
sh scripts/jdk-macos.sh
export JAVA_HOME="$PWD/work/toolchain/jdk-27.0.1.1.jdk/Contents/Home"
python run.py race
```

Read `work/runs/<timestamp>/evidence/tables/comparisons.csv` first. Then check `pooled.csv` for the median and tail, `by-run.csv` for drift and returned IDs, and `resources.csv` for the processes. `history` writes `history.csv` in its own run directory. Absolute timings will vary.

### Check one stage at a time

`race` combines `fixtures`, `compile`, and `measure`. You can also run them separately and check the setup before the comparison.

1. Prepare the inputs with `python run.py fixtures`, then build the programs with `python run.py compile`.
2. Run `python run.py smoke` for synthetic queries and `python run.py preflight` to check the native indexes without searching them.
3. Start the measurements with `python run.py measure`. It creates a timestamped directory unless you supply a fresh path with `--out`.

If your local supervisor limits how long a process can run, use [one process per step](docs/files.md#running-with-a-local-supervisor).

Downloads go into `cache/`. Supply a different data directory with `--cache PATH`. With `--offline`, the public data, Lucene JARs, and Cargo dependencies must already be available. [Data sources and rights](NOTICE.md) · [Input and file formats](docs/files.md) · [What the native APIs time](docs/native.md) · [Benchmark method](docs/protocol.md).

### How far the reconstruction goes

- `history` builds 17 Wikipedia configurations and three FiQA configurations. It checks recorded byte counts and posting digests as well as ranked IDs and binary64 scores on this platform. It reproduces the candidate counts for both batch sizes with a separate calculation. See [the variant map](docs/ranker.md).
- The 100,000-passage file-size and update experiments include [exported measurements](results/history/README.md) for checking the arithmetic. The source here covers static ranking only.
- The candidate uses 20-bit document IDs and a collection-specific build. The largest supported collection is 1,048,576 rows. The M4 comparison used one caller. The [Axion experiment](CLOUD_VALIDATION.md) also used two and four callers sharing one read-only index. Both tested warm OR queries. Neither tested concurrent updates, external service traffic, exact hit counts, or text delivery.

## License

The original code and documentation are licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE.md](NOTICE.md) for data sources, third-party terms and attribution.
