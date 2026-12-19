# Benchmark method

The task is warm, in-memory BM25 top ten with one caller. The input is a sequence of normalized words, including repeats. A match on any word counts. Each engine returns its own ordered IDs and scores. See [scoring and timing boundaries](native.md) for the work inside each call.

## Workloads

- The [row selectors](../inputs/source-rows.u32le) fix both the sample and the order of one million English Wikipedia passages. The five query sets are NQ-Open dev, additional NQ-Open, full and shortened SQuAD questions from disjoint samples, and 302 term or union queries from Search Benchmark, the Game.
- To select the 2,000 additional questions, [prepare.py](../scripts/prepare.py) lowercases and tokenizes NQ-Open training questions, removes duplicates and skips normalized text present in the other panels. It sorts the remaining strings by SHA-256 of `tenth-place/1|` followed by the ASCII string, breaking ties by text, and takes the first 2,000.
- SciDocs uses all 25,657 records and 1,000 test topics. Each collection also has 64 absent terms and 64 singletons. The probe queries count toward correctness checks and process counters. They stay out of the six application means.

The [input guide](files.md) lists exact row ranges, file formats and checksums. The [source list](../NOTICE.md) credits the data providers. The setup scripts download and verify the public collections.

## Orders and clocks

In order A, Wikipedia precedes SciDocs. Each runs `lucene`, `relative` (fast-bm25), `compact-lto`, `infino-lto` and `bp` in that order. The first and last entries are Lucene, ordinary and reordered. The two Infino builds use the same binary with reordered and ordinary indexes. Order B reverses the collections, the configurations and each shuffled query pass. See the [Mac](../results/native/lock.json) and [Axion](../results/axion/phase1/lock.json) locks.

Each process runs alone. There are three warm-up passes and four measured passes per order. The current Lucene build also gets 20 seconds of warm-up. We keep every timed call, including zeros and outliers. A question contributes eight calls to its panel. The M4 comparison covers A and B of four planned orders. [Seven additional M4 processes](../results/native/tables/preliminary.csv) have no paired reverse run and do not enter the comparison.

## Reading the ratios

The [table generator](../scripts/tables.py) selects the lower pooled mean of the two layouts for each rival on each panel. The ratio is that rival mean divided by the fast-bm25 mean. A ratio of 2 means fast-bm25 took half as long. Per-question wins compare sums over all eight calls. Latency percentiles use individual calls.

For a paired 95% interval we draw as many questions as there are in the panel, with replacement. Each draw carries all eight times for each engine. We repeat 2,000 times with seed `991278` and take the 50th and 1,950th sorted ratios. The interval is conditional on the selected layout and this machine.

For the `lower mean` label, the ratio against the fastest rival layout in **each** order must be at least 1.10. The lower interval bound and both ratios on just the last two measured passes must exceed one. For `higher mean`, a single rival layout must beat fast-bm25 by the same factor in both orders, the upper interval bound must be below one and both late-pass comparisons must favor the rival. Other rows are `close`.

## Verification and load

The [exhaustive scorer](../src/oracle.cpp) visits every document. Every fast-bm25 response must match its local reference in count, IDs, order and binary64 scores. Rivals have different scoring rules. The archive records their own answers for stability, overlap and relevance checks.

The [shared-index test](../results/axion/REPRODUCE.md#shared-index-measurement) uses one, two and four callers. Its throughput includes response checks. The per-call ranker clock excludes them. The [Axion tables](../CLOUD_VALIDATION.md) report both.
