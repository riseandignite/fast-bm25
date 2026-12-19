# Read the ranker in three passes

A word can add a lot of work without adding much information. In a million passages, an everyday word can appear in hundreds of thousands of places. Do you visit those locations one by one, or put a slot at every possible location, including the misses? And when is it worth recomputing who could still finish tenth?

## 1. Encoding a count and an upper bound in four bits

Start in [Alphabet::build](../src/format.hpp). A term's contribution is bounded by its weight times 2.2. Divide that range into 15 equal steps and round up. A numerical code of zero means absent. The interesting snag is that several real counts can round to the same step.

For an average-length document and a word of weight 1, the rounded codes for five and six occurrences would **both** be 13. Six really scores 1.8333. If you need the code to tell you the exact count, raise the second code to 14. You now have an upper bound of 2.0533 instead of 1.9067. At a cutoff of two points that extra step costs an exact score calculation.

IMPACT01 walks counts in increasing order for each integer length. Choose the larger of the ordinary rounded bound and one more than the previous code. Stop at 15 and save the actual count out of line for entries marked 15. For codes 1 through 14 the length and build-time collection statistics pick an inverse table. The code is reversible **with** this context and the escape stream. Four bits do not store an arbitrary count by themselves.

[impact.cpp](../src/impact.cpp) contains the packed and split versions. Giving the count its own space lets the bound be tight even when several counts share it. The savings from packing depend on the rest of the record, including any unused bits in the document number. See [the historical arithmetic](../results/history/README.md) for the original smaller experiment. Its 1.46% refers to the **whole file in that experiment**, never the million-document posting arrays.

## 2. Separate rows for bounds and counts

Open [stream.cpp](../src/stream.cpp) at `Index::storePair`. The reproduction driver sets `cutoff = ceil(6 N / 125)`. At N = 1,000,000 this gives 48,000. At N = 57,638 it gives 2,767.

| Word document frequency | Physical record | Exact count |
| --- | --- | --- |
| Below cutoff | 32-bit entry with 20 document bits, eight count bits, four bound bits | 255 marks an overflow |
| At or above cutoff | One bound nibble and one count nibble per document, in different regions. Slots include zeros | 15 marks an overflow |

The sorted overflow records store a document ID and count. The arrays also have padding, alignment and headers. One million rows limit how many bits we need here. The 20-bit ID field cannot address more than 1,048,576 rows. A larger workload needs a change of representation or partitioning. Individual lengths fit in 16 bits and queries must have 1–249 tokens for the reference.

For a present word with frequency `f` in a document of length `L`, with `T` total tokens and `N` documents, build this safe ceiling by integer arithmetic.

```text
code = ceil(150 f T / ((10 f + 3) T + 9 L N))
```

The actual [scoring rule](native.md) is used only for candidates. The ranker computes a 16-entry lookup per distinct query word from these fractions and its current weight. Absent words contribute zero. Use `m` known token occurrences, including repetition, and let `cap` be their summed maximum scores. Scale by `(254 - m) / cap`, reserve room for rounding up per occurrence and add a small floating-point safety allowance. The code checks that even the sum of the largest table entries fits in one byte. No candidate's final score is rounded to that byte.

In `fill_sums`, one 16-byte load supplies the bounds for 32 documents. The low halves of the bytes cover the first 16 rows and the high halves the next 16. NEON table lookups turn codes into byte contributions. Eight vector accumulators hold 128 partial sums. Accumulate the dense words first, then scatter sparse contributions into the matching locations. Each sparse word keeps a scratch array of packed entries, checking the full ID when reusing a slot.

The loop still touches the document range on a normal nonempty search. It tests each 64-byte group **after** building its sums. If the maximum cannot pass the target, skip the finer tests. Otherwise, enumerate passing lanes and evaluate their true scores with the original counts and lengths, in query order. The top ten change immediately. The threshold used for screening changes less often.

## 3. How doing more work can win

The tenth score can only rise once ten winners exist. An older cutoff can admit a document that will lose. It cannot exclude one that a newer cutoff would admit. The first four groups use 256 rows apiece to establish the cutoff. Then the larger schedule uses up to 1,024 rows per group. That trades some additional exact evaluations for fewer trips through setup, threshold updates and word loops.

The reconstructed count in [count.cpp](../src/count.cpp) uses a separate posting walk, arrays of per-row bounds and scores, and three winner heaps. It predicts how many candidates each schedule admits, comparing both answers with exhaustive ranking. It does not instrument the timed executable. More exact work was a cost the faster schedule tolerated. The timing difference belongs to that change of schedule. No one counter proves which CPU instruction saved the time.

## Which programs isolate which changes?

`python3 run.py history` regenerates the source variants below, compiles each and compares their outputs with the exhaustive scorer. It verifies serialized posting hashes against [the original summaries](../results/history/summaries.csv). Timing tables are reconstructed from saved calls with `python3 run.py audit`. New timings depend on the computer.

| Build key | What to compare |
| --- | --- |
| `packed`, `early` | Original IMPACT01 dynamic scale with original startup vs checking for matches from the start |
| `one`, `pair` | Packed vs split representation under a fixed per-query scale, with early checking |
| `adaptive` | Split representation with dynamic scale, the baseline for the p90 comparison |
| `transpose` | Alternative layout with a simpler loop and the 125,001 threshold on one million rows |
| `equal`, `trans-equal` | `pair` and `transpose` using a cutoff of 48,000 |
| `high`, `small-high` | Cutoff 125,001 on one million rows. Large vs small groups |
| `fixed`, `small` | Cutoff 48,000. Large vs small groups |
| `basic`, `larger` | Small vs large groups without dense accumulation across terms or the 64-row maximum check |
| `fused`, `separate` | Large groups with only the dense fusion or only the maximum check enabled. Compare each with `larger` and `fixed` |
| `relative` | Existing proportional cutoff. Equal to `fixed` at 1M. Compare with `fixed` and `pair` on FiQA |

**Check the isolation.** In the matched experiment, all four programs keep space for 1,024 scores and the same circular address mask. The small versions change only `u32 len=first<group_size?256:group_size;` to `u32 len=256;`. The `basic` diagnostic also changes the workspace size. The generator verifies the four batch templates before adding the sampler.

See the [generation rules](../scripts/build.py) and [variant names](../scripts/history.py). On one million passages, `relative` and `fixed` have the same cutoff. Compare like-for-like group sizes to isolate the effect of the cutoff.

## What belongs to the field

See [SIMD filtering](https://research.engineering.nyu.edu/~suel/papers/filter.pdf), [quantized score bounds](https://www.antoniomallia.it/uploads/WSDM21.pdf#page=5), [Lucene WAND](https://github.com/apache/lucene/blob/releases/lucene/9.2.0/lucene/core/src/java/org/apache/lucene/search/WANDScorer.java), [IResearch block scoring](https://serenedb.com/blog/search-optimization-2) and [FlashRetrieve](https://arxiv.org/pdf/2612.04332#page=5). Safe pruning, SIMD and choosing dense or sparse layouts have precedents.
