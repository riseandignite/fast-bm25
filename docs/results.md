# How fast is that beside another ranker?

The useful comparison is a particular job. On one Apple M4 Mac mini, hand a warm in-memory ranker the words of a question and ask for ten passage IDs with scores. One caller, no writes. Any word can match. The data fit in memory. Time index lookups through the ranked answer, including any mapping back to input IDs. Exclude splitting the question, preparing library query objects, building the index, fetching text and network time. [The three boundaries differ in detail](native.md).

## The numbers

Each cell shows **mean / median microseconds** over eight calls per question, four in each of two process orders. Each rival gets its fastest tested setting by pooled mean on that row. The median uses that same setting. Lower is faster.

| Requests | fast-bm25 | Infino 1.1.0 | Lucene 10.6.1 |
| --- | ---: | ---: | ---: |
| 3,610 NQ-Open dev questions | 122.6 / 117.5 | 360.0 / 334.2 | 625.2 / 564.8 |
| 2,000 additional NQ-Open questions | 122.3 / 117.5 | 360.3 / 333.0 | 622.0 / 560.5 |
| 1,000 full SQuAD questions | 137.6 / 130.5 | 396.5 / 357.7 | 740.7 / 650.5 |
| 1,000 other SQuAD questions shortened | 53.3 / 53.2 | 101.6 / 99.5 | 143.1 / 127.9 |
| 302 Game term and union queries | 57.1 / 41.0 | 48.7 / 28.3 | 78.2 / 44.2 |
| 1,000 SciDocs test queries | 16.7 / 15.8 | 46.7 / 45.2 | 72.8 / 69.8 |

The first five rows use the same million Wikipedia passages. The last uses all 25,657 SciDocs records. The unit is one query. Comparing the two SQuAD rows does not isolate shortening because the question IDs differ. We borrowed only the compatible requests from [Search Benchmark, the Game](native.md#search-benchmark-the-game). These times aren't results on its benchmark.

We tested ordinary and reordered indexes for both rivals. Reordering gave the lowest mean for both on every Wikipedia panel and for Infino on SciDocs. Lucene's ordinary index was faster on SciDocs. Infino uses the direct pretokenized API on a single memory-resident Superfile and a [ThinLTO build](../scripts/infino.py) of the published modules. Lucene uses JDK 27 with the vector module enabled, an additional 20-second warm-up and a hit-count threshold of ten. It can do work beyond finding ten IDs. Our C++ code has a fixed collection size and a 20-bit document ID. Read the [protocol](protocol.md) and [full table](../results/native/tables/pooled.csv).

### What survived the change of order?

On the NQ dev questions the best Infino mean was **2.91–2.96 times** ours and the best Lucene mean **5.10 times** ours in the two orders. The pooled ratios were 2.94 and 5.10. Averaging each question's eight calls, we were faster on 3,601 of 3,610 against Infino and 3,608 against Lucene. For the additional 2,000 NQ questions we got 1,992 and 2,000 respectively. Those were [selected from the training file](../scripts/prepare.py) before timing. They test the same question family on the same index. They are new to the comparison, with no identical normalized text in the other Wikipedia panels.

On five of the six panels, our 99th percentile was below both selected rivals' medians. On NQ dev, for example, **99% of our recorded calls finished in about 212 µs or less**. The halfway marks for the other two were 334 and 565 µs. These are distributions of calls. A paired question comparison answers a different question. Even on the shortened SQuAD panel, where our mean was lower, Infino was faster on 157 questions and Lucene on 116.

All rows except the 302 met our descriptive screen against both rivals, including the 10% ratio margin in each order and the late-pass check. Both paired intervals for the 302 crossed equality. [Order-specific ratios and intervals](../results/native/tables/comparisons.csv) · [Pass and answer details](../results/native/tables/by-run.csv)

The [seven additional observations](../results/native/tables/preliminary.csv) include three Tantivy settings with one order only. None reverses the lowest observed mean on any of the five Wikipedia panels in that order. All three Tantivy medians on the 302 were lower than ours in order A (37.6–38.9 vs 40.9 µs). All three means were higher (112.8–119.8 vs 56.9 µs). The paired comparison makes no claim about Tantivy.

## An expensive two-word query

Infino had the lower observed mean and median for the 302. It beat our per-question average on **200 of 302**. We had the lower p90, 63.7 versus 107.6 µs. Even the choice of Infino layout matters. Its ordinary index averaged 61.0 µs here, the reordered one 48.7. Both had lower medians than ours, 37.4 and 28.3 versus 41.0 µs.

Reordered Infino cleared our 10% margin in both orders (mean ratios 0.846 and 0.859) and both late halves. The paired 95% bootstrap interval ranged from 0.587 to 1.160. For Lucene it was 0.943 to 1.877. So `close` in the table means that the mean comparison remains unresolved under the full rule. It does not mean the two programs were generally equally fast.

Our slowest request was [row 463 of the Game file](https://github.com/infino-ai/search-benchmark-game/blob/d970277e51ad85ba6c507cd0e1c8265b797f4084/queries-full.txt#L463), the two words *the incredibles*. This was an OR search. The selected configurations returned the same set of ten IDs, with means of **2,864.3 µs for fast-bm25, 4.9 for Infino and 140.5 for Lucene**. All eight of our calls took between 2.84 and 2.89 milliseconds.

In this index, 867,061 passages contain *the*. Just 13 contain *incredibles*. Our scan reaches the tenth of those 13 at passage 760,049. Once that batch ends, the score in tenth place is about 3.917. Even infinitely many repetitions of *the* alone could earn at most 0.314 under our formula. In the integer filter, *the* can supply at most four points, while the next batch requires 40.

The problem is the long stretch before that. Reconstructing the filter gives **583,720 full scores**, including 583,707 passages containing only the common word of the two. A separate C++ reconstruction agreed. Refreshing the threshold every 256 rows would still admit 583,148. This failure comes mostly from waiting for ten good candidates in document order. We did not trace which instructions account for Infino's time.

Keep the query. Without it, purely as a sensitivity check, our mean would be 47.75 and Infino's 48.81. The apparent reversal is why we report the actual sample, the median and the per-question losses. A different mix of requests can move the mean substantially.

```sh
python3 scripts/outlier.py
# After running fixtures or labels, reconstruct the screening pass too.
python3 scripts/outlier.py --trace
```

### The cost of finding one passage

On 64 one-word queries with a single posting each in the million passages, we averaged **14.93 µs**. Reordered Infino needed **1.27** and reordered Lucene **3.48**. The C++ loop still walks the document range. With an absent word it can stop immediately. The respective means on 64 absent probes were 0.50, 1.14 and 1.69 µs. The [longest calls and counts above 1 ms](../results/native/tables/extremes.csv) include every outlier.

## What the returned IDs mean

Our 73,344 recorded rankings across both collections, including probes, matched [exhaustive scoring](../src/oracle.cpp) on this platform, including order and binary64 score bits. The [other systems](native.md#why-the-scores-differ) have their own precision, length normalization and tie rules. On NQ dev our top tens shared 95.3% of IDs with Infino and 96.8% with Lucene, but only 325 and 761 of 3,610 lists matched in order. Recomputing the returned rows under our formula showed 1,513 and 1,085 lists with different membership and a lower sorted score sequence respectively. Agreement with our scorer is a diagnostic, never a relevance judgment.

Changing the index layout could change a rival's results too. Infino's ordinary and reordered builds returned different ID sets on 52 NQ dev questions and Lucene's on 25. [Comparing each program with itself](../results/native/tables/layout.csv), the native scores at every returned rank agreed and every ID appearing in both lists kept its score, across both orders on all panels. The changes are consistent with different tie choices. We did not independently enumerate all ties under either library's rules.

| Independent check at ten | fast-bm25 | Infino | Lucene |
| --- | ---: | ---: | ---: |
| NQ dev with a listed answer string somewhere in the passages | 673 | 677 | 678 |
| Additional NQ sample, same check | 326 | 329 | 332 |
| SciDocs mean nDCG | 0.1509 | 0.1505 | 0.1493 |
| SciDocs mean recall | 0.1566 | 0.1558 | 0.1552 |

The string check can reward incidental mentions and misses paraphrases. SciDocs has judged positives. Unjudged results count as zero in these metrics. These observations establish neither equal quality nor a relevance improvement. There is no comparable judgment here for SQuAD or the 302.

## What we paid

On Wikipedia the C++ process retained the input buffer as well as its dictionary and 197.6 MB of postings. After warm-up, its physical footprint was about **712 MiB**, compared with **147 MiB** for reordered Infino and **589–609 MiB** for reordered Lucene. The C++ high-water footprint was about 996 MiB. Lucene had a 512 MiB heap floor and mapped its index. Resident sizes at the start were about 995, 690 and 706–708 MiB respectively. The OS counts shared and file-backed pages differently. These are process observations with different retained data, not the minimum RAM for three equivalent services. The common test ceiling was 3 GiB. The experiment demonstrates speed at different memory costs. [Build times, sizes and process counters](../results/native/tables/resources.csv)

No application panel in the paired runs changed its mean by over 10% from the first two to the last two measured passes. The lowest process-wide performance-core cycle fraction was above 99.4%. We observed at most one page-in per window. The JVM still compiled code and collected garbage. On Wikipedia its recorded pauses totaled about 13 ms in each 17.6–19.7 second measurement window. Whole-process CPU on SciDocs exceeded wall time for Java, consistent with auxiliary work. A single caller does not imply one operating-system thread. Both run orders, including pauses and outliers, count.

On SciDocs the direct Lucene means went from 71.7 to 72.2 µs in order A and 72.6 to 73.6 in B between the first and fourth recorded passes. The reordered equivalents were 74.8 to 75.2 and 74.5 to 74.7. There is no sign here that an exceptionally slow first pass decided the comparison. The shortest measurement window was only 67 ms. Both orders include every recorded call.

The 452 to 155–156 µs p90 comparison belongs to [a separate experiment on our own variants](ranker.md). Here we timed interleaved panels and different programs. Do not multiply the speed ratios or interpret them as a service-level improvement.
