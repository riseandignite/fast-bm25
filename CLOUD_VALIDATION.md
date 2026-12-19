# fast-bm25 on Google Axion

On one four-vCPU Google Axion VM, fast-bm25 had lower mean ranking latency than Infino and Lucene on **five of six panels**. On the same 2,000 additional NQ-Open questions we used on [Apple M4](docs/results.md), Lucene took 4.73× as long as fast-bm25 and Infino took 2.60× as long. Our p99 was below both rivals’ medians on **four of six** panels here and five of six on the Mac.

With four callers sharing a warm index, fast-bm25 completed **19,184 NQ requests per second**. That was 4.72× Lucene’s throughput and 2.57× Infino’s. Infino led on the 302 short queries. Our maximum starting RSS was 5.7× Infino’s in the four-caller NQ runs.

We ranked up to ten IDs and scores from prepared OR queries. Each engine used its own scoring rules. The collection was fixed and the index was in memory. [Sources and method](#setup-and-reproduction) · [Offline replay](results/axion/REPRODUCE.md#verify-offline)

## One caller on Axion

All triples in the text follow the order fast-bm25, Infino, Lucene. Cells show **mean / median / p99 in µs** across eight calls per question. Ratios divide each rival's mean by fast-bm25's. The last column counts questions on which fast-bm25 had the lower eight-call average, first against Infino, then Lucene. There were no ties.

| Requests | fast-bm25 | Infino 1.1.0 | Lucene 10.6.1 | Ratios I / L | Wins I / L |
|---|---:|---:|---:|---:|---:|
| NQ dev · 3,610 | 214.8 / 206.6 / 363.4 | 557.2 / 511.8 / 1,374.4 | 1,019.6 / 934.0 / 2,554.9 | 2.59× / 4.75× | 3,577 / 3,609 |
| Additional NQ · 2,000 | 214.3 / 206.4 / 378.0 | 557.5 / 510.3 / 1,415.6 | 1,013.8 / 922.6 / 2,649.7 | 2.60× / 4.73× | 1,980 / 2,000 |
| SQuAD full · 1,000 | 236.0 / 224.1 / 498.4 | 622.7 / 554.5 / 1,640.3 | 1,205.7 / 1,075.5 / 3,237.9 | 2.64× / 5.11× | 997 / 1,000 |
| SQuAD shortened · 1,000 | 85.4 / 83.5 / 142.3 | 133.7 / 125.0 / 383.4 | 236.9 / 215.8 / 658.6 | 1.57× / 2.77× | 732 / 931 |
| Game terms and unions · 302 | 96.8 / 66.4 / 444.5 | 70.9 / 42.0 / 494.5 | 135.8 / 82.7 / 737.4 | 0.73× / 1.40× | 77 / 228 |
| SciDocs · 1,000 | 24.8 / 23.3 / 55.7 | 71.7 / 69.2 / 148.7 | 130.1 / 125.7 / 269.2 | 2.89× / 5.24× | 999 / 999 |

The reordered layout had the lowest pooled mean for each rival on every row. Both layouts count in the [per-order screen](results/axion/phase1/tables/comparisons.csv). On the five winning panels both ratios exceeded 1.10× against the fastest layout in each order. The direction held in the final halves and the paired intervals excluded equality. Additional NQ ratios were 2.58× and 2.62× against Infino, 4.69× and 4.77× against Lucene. The 95% question-bootstrap intervals were 2.57–2.64 and 4.67–4.79. The 2,000 draws keep all eight calls together. Two process orders on one VM do not quantify variation across hosts. [All layouts, p90 and p95](results/axion/phase1/tables/pooled.csv) · [Paired wins and losses](results/axion/phase1/tables/paired.csv)

**Short requests remain the counterexample.** Infino won 225 of 302 questions. Both mean comparisons were inconclusive under the full rule, with intervals of 0.50–1.01 and 0.96–1.92. On [“the incredibles”](results/axion/phase1/tables/the-incredibles.csv), the three selected engines returned the same set of ten IDs and averaged **5,066.2 / 13.0 / 246.8 µs**. All eight fast-bm25 calls exceeded 5 ms. This query accounted for 17.3% of fast-bm25 ranking time on Game. All eight of those calls fell beyond p99 among the 2,416 measurements. We took just the requests from [Search Benchmark, the Game](docs/native.md#search-benchmark-the-game) and ran them against our Wikipedia index. The two SQuAD panels contain different questions.

On the [M4](docs/results.md) the additional NQ means were 122.3 / 360.3 / 622.0 µs and ratios 2.95× / 5.09×. Every engine took longer on Axion here. The mean advantage narrowed on this panel. On shortened SQuAD, our server p99 of 142.3 µs exceeded Infino's 125.0 µs median, accounting for the change from five to four panels below both medians. OS, compiler, libraries and hardware all changed together.

## Shared-index throughput and compute cost

NQ here means the additional 2,000 questions. The QPS column shows one, two and four callers. Other columns use four callers. Latencies are pooled ranker times. Efficiency is QPS₄ / (4 × QPS₁). RSS is the maximum process resident size at the start of the three windows. M denotes a million completed requests.

| Workload · engine | QPS at 1 / 2 / 4 | p50 / p95 / p99 µs | Efficiency | CPU s/M | RSS MiB | M queries/$ | $/M |
|---|---:|---:|---:|---:|---:|---:|---:|
| NQ · fast-bm25 | 4,700 / 9,502 / 19,184 | 200 / 290 / 371 | 102.0% | 208.4 | 987 | 384.5 | 0.00260 |
| NQ · Infino | 1,823 / 3,658 / 7,465 | 489 / 998 / 1,380 | 102.4% | 535.5 | 174 | 149.6 | 0.00668 |
| NQ · Lucene | 988 / 2,009 / 4,068 | 892 / 1,835 / 2,578 | 102.9% | 980.6 | 694 | 81.5 | 0.01226 |
| Game · fast-bm25 | 11,122 / 22,546 / 46,089 | 55 / 114 / 439 | 103.6% | 86.7 | 992 | 923.8 | 0.00108 |
| Game · Infino | 15,251 / 30,680 / 62,143 | 36 / 168 / 468 | 101.9% | 64.3 | 171 | 1,245.6 | 0.00080 |
| Game · Lucene | 7,737 / 15,643 / 31,196 | 73 / 312 / 774 | 100.8% | 127.3 | 659 | 625.3 | 0.00160 |

**The throughput order held in every round.** Each engine ran alone with one shared index and a thread per caller. Both rivals used their faster phase 1 layouts. After warm-up we rotated caller counts across three rounds. Each window used the same shuffled mix across engines and counts, covering 16 full NQ passes or 400 Game passes. The 54 windows lasted 1.7–32.7 seconds each and contained a total of 4,125,600 calls, all checked against the corresponding phase 1 answers. QPS divides completions by aggregate elapsed time. Elapsed time and whole-process CPU include validation between calls. Ranker times exclude it. With four callers on additional NQ, fast-bm25 used 61% less CPU per completion than Infino and 79% less than Lucene. On Game, fast-bm25 used 35% more CPU than Infino and 32% less than Lucene. [All caller counts](results/axion/phase2/summary.csv) · [Individual windows](results/axion/phase2/windows.csv) · [Round comparisons](results/axion/phase2/paired-rounds.csv)

Ranker timers accounted for at least 99.51% of available caller time. The 18 controls without ranking handled at least 171× measured throughput. Four callers used 3.97–4.00 CPUs with no observed steal, throttling, major faults or swap. Treat the 0.8–3.6% above linear scaling as a feature of these short runs. [Load diagnostics](results/axion/docs/load-diagnostics.txt)

The [2 ms p99 check](results/axion/phase2/p99-screen.csv) required all three windows to pass. On NQ, fast-bm25 and Infino passed at all counts and Lucene at none. On Game all three passed at all counts. The highest qualifying rates were therefore the four-caller figures where available. Each caller immediately issued the next request. These measurements exclude service queues, network delay and external arrivals. They cannot establish an open-loop SLO.

At the [Oregon on-demand price recorded for this run](https://cloud.google.com/products/compute/pricing/general-purpose?hl=en) of $0.1796/h for the entire VM, compute-only queries per dollar equal measured QPS × 3,600 / 0.1796. Dividing one million by that figure gives $/M. At this common rate, the queries-per-dollar ratio is the throughput ratio expressed in another unit. The estimates assume continuous utilization at the measured load and exclude storage, indexing, transfers and service overhead. They cannot establish savings on a cloud bill.

## Correctness, cost of memory and measurement checks

* **Exactness.** All 73,344 phase 1 fast-bm25 calls, including probes, matched a separate Linux exhaustive scorer in IDs, order and binary64 bits. The M4 and Linux references had identical ordered IDs. Of 79,178 Wikipedia scores, 60 across 33 questions changed by one or two representable steps. Recomputing the archived winners on Linux with macOS log values reproduced all 60. SciDocs matched entirely. [Unrounded deltas](results/axion/docs/score-deltas.csv) · [Score comparison](results/axion/src/compare_oracles.py)
* **Different answers.** On additional NQ, Infino and Lucene shared 95.3% and 96.8% of our IDs. Only 188 and 478 lists matched in order. Reordered Infino also returned [different ID sets from its own M4 run](results/axion/phase1/tables/cross-platform.csv) on 18 of those questions. Shared scores were unchanged. An answer alias appeared in 326 / 329 / 332 top tens. SciDocs nDCG@10 was 0.1509 / 0.1505 / 0.1493 and recall@10 was 0.1566 / 0.1558 / 0.1552. Scoring precision, length norms and tie rules differ. The alias check can reward incidental mentions. These diagnostics establish neither equal quality nor a relevance win. [Per-order details](results/axion/phase1/tables/by-run.csv)
* **Memory.** For the selected Wikipedia layouts, start RSS was 987 / 171–178 / 681–682 MiB, peak RSS through measurement 996 / 631–659 / 882–884 MiB. The C++ process retained its corpus buffer and dictionary. Reported components were 197.6 MB of postings, an 81.5 MB Superfile and a 77.5 MB Lucene index. Each reordered layout also reported a 4 MB ID map. These components cover different data. RSS includes mapped pages. The macOS footprint counter is different. [RSS, PSS and CPU](results/axion/phase1/tables/linux-resources.csv)
* **Process CPU.** Including the separate probes, Wikipedia cost 194 / 486 / 899 µs of CPU per request and SciDocs 22 / 64 / 143 µs. These are collection-wide process counters. The load experiment isolates individual workloads.
* **Stability.** Across 60 application panel, order and layout combinations, the largest absolute early-to-late mean change was 3.11%. No measured phase 1 window showed steal ticks, cgroup throttling, major faults or swap. JVM compilation continued and GC pauses totaled 12.7–13.3 ms per Wikipedia window. On SciDocs, reordered Infino’s RSS fell from 223 to about 52 MiB in both orders. The reduction was in anonymous memory, with unchanged file PSS and no memory pressure. Two roughly 2 ms calls occurred at different questions. The snapshots cannot attribute those pauses. All calls stayed in the analysis. [Diagnostics](results/axion/docs/diagnostics.txt)

## Setup and reproduction

We used one Google Axion `c4a-standard-4` with four Neoverse V2 cores and 16 GiB of memory, Ubuntu 24.04 ARM64 and Linux 7.0.0-1021-gcp. [Clang 18.1.3](results/axion/phase1/host.json) compiled C++20 with `-O3 -mcpu=native -fno-fast-math -ffp-contract=off`. The [NEON check](results/axion/src/neon.py) tests for TBL and UMAXV. Rust 1.95.0 and Infino 1.1.0 used native release ThinLTO with 16 codegen units. Lucene 10.6.1 ran on OpenJDK 27.0.1.1 with its 128-bit vector provider, 512–1,408 MiB heap and extra 20-second warm-up.

The `relative` ranker uses 20-bit IDs and a per-collection build. Larger collections remain untested. Each engine scored prepared OR queries at k1 = 1.2 and b = 0.75 on the same 1,000,000 Wikipedia passages or 25,657 SciDocs records. We timed native ranking through top ten IDs and scores, including BP remapping. Tokenization, query-object construction, text fetch and network are outside the clock. In phase 1, each configuration ran alone in both orders with three warm and four measured permutations. We kept the 64 misses and 64 singleton probes per collection separate. The 20 processes produced 366,720 recorded calls. No timed run was repeated.

The [Linux accounting patch](results/axion/src/linux.patch) reads process counters at the measurement barriers. A separate [load driver](results/axion/src/adapt.py) runs concurrent calls against each shared index. The scoring code is the same in both phases.

The archive includes the single-caller answers, per-call timings, process counters and shared-index validation records. To [check both phases offline](results/axion/REPRODUCE.md#verify-offline), run this from the repository root.

```sh
sh results/axion/replay.sh python3.12
```

To measure on another machine, follow the [Linux setup and run instructions](results/axion/REPRODUCE.md#repeat-on-a-fresh-machine).
