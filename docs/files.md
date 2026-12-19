# From an input byte to a table cell

[The protocol](protocol.md) defines the workloads and metrics. [The adapters](native.md) describe the clocks and scoring rules. Find the commands in the [README](../README.md#reproduce-it).

## Reconstruct the dataset

[wiki.py](../scripts/wiki.py) names the exact upstream revisions and file hashes. Read the text column of English shards 0000 through 0010, 100,000 passages apiece. Each four-byte little-endian number in [source-rows.u32le](../inputs/source-rows.u32le) is the source row for that position in our original sample. Divide it by 100,000 for the zero-based shard, and use the remainder as the row within that shard. There are 1,000,000 distinct entries. The file is an explicit selection and order. It does not establish a representative probability sample of Wikipedia.

Lowercase each passage, extract runs matching `[a-z0-9]+` and join them with one space. Preserve empty rows. No title or embedding. The normalized Wikipedia stream must have SHA-256 `42e28c8523cb84a191995a74b188d4ee048801dedf5b568755958b688a87c19b`. The question files and shuffled orders have their own expected hashes in [common.py](../scripts/common.py).

For [BEIR](../scripts/prepare.py), preserve the JSONL order in each zip. Join title and text before normalization. Filter queries by official test judgments, in query-file order. No self-match removal is needed on SciDocs. FiQA questions and answers have independent ID spaces.

The combined Wikipedia queue has the following zero-based half-open ranges.

| Rows | Panel | Selection |
| --- | --- | --- |
| 0–3610 | nq | NQ-Open dev in file order |
| 3610–4610 | squad | First 1,000 [SQuAD IDs](../inputs/squad-ids.txt) |
| 4610–5610 | shortened | Other 1,000 IDs, shortened with the stop list in `wiki.questions` |
| 5610–5912 | game | Compatible queries in original file order |
| 5912–7912 | fresh | [Hash-selected](../scripts/prepare.py) normalized NQ-Open train questions |
| 7912–7976 | absent | 64 artificial words proved missing |
| 7976–8040 | singleton | 64 words occurring in exactly one document each |

SciDocs uses rows 0–1000 for the test topics, then 64 absent and 64 singleton queries. For each panel independently, `prepare.schedule` shuffles each warm and timed pass. A further shuffle interleaves panels without changing their internal order. Use the exact generator, **including the three warm permutations**, to reconstruct the order. The timing streams start with the first measured pass. Input metadata still include the two unused shuffle files C and D to preserve the original input digests. The [paired comparison](protocol.md) uses A and B only.

## Inspect one ranking

All numbers in binary files are little-endian. In the following table `u32` and `u64` are unsigned integers. `f64` is an IEEE 754 double.

| Object | Representation |
| --- | --- |
| Corpus | u32 count, then each string prefixed by its u32 byte length |
| Queries | Six legacy u32 fields, then u32 token count and length-prefixed ASCII strings, repeated to EOF. Ignore the six fields for ranking |
| Permutations | u32 question count, u32 warmup count, u32 timed count, then complete arrays of u32 question indices |
| Truth or native answers | Question order. One u32 hit count then ten pairs of u32 document ordinal and f64 score. Zero unused pairs. 124 bytes per question |
| Timed call | u32 question ordinal, u32 measured pass (0–3), u64 elapsed nanoseconds, then the 124-byte answer. Exactly 140 bytes |
| Rescored rows | Distinct u32 question, u32 document, f64 score under the reference formula. Lexicographic order by question and document |

For custom files, use [`prepare.encode`](../scripts/prepare.py). It writes six header fields in the format the reader expects. The ranker checks the header even though it scores only the tokens. Each query needs 1–249 tokens. Each normalized document may contain at most 65,535 words. Each query token and each normalized document must be shorter than 1 MiB. The packed postings must fit in fewer than 4 GiB.

A fresh run retains every `hits.bin` file in its own directory. The published archive stores each unique answer stream once, after verifying that every measured repeat in a process produced identical bits. `truth.gz` holds the exhaustive response. A different response uses its uncompressed SHA-256 as the filename stem. `A-bp.ns.gz`, for example, stores all u64 durations in execution order. `A-bp.json` gives their checksums, configuration, binary digests, process measurements and the hash of the original **uncompressed** 140-byte record stream. Each result is reproducible even when tie order differs across index builds.

To audit it by hand, take the next question ordinal from the regenerated schedule, read the next time from the timing stream and append that question's 124 bytes of answers at offset `124 * ordinal`. Hash all records including headers, in execution order. Compare with `sha256` in the JSON. [records.py](../scripts/records.py) performs this reconstruction, checks every hit and requires exact C++ reference equality. A checksum detects a change to the archive. It cannot independently certify the original stopwatches.

## Read the tables

| File in `results/native/tables` | Meaning |
| --- | --- |
| `comparisons.csv` | Per panel and rival, fastest single configuration by pooled mean, and the fastest separately in A and B. Ratio is rival time divided by candidate time. A value greater than one favors fast-bm25 |
| `pooled.csv` | All eight measured calls per query. One row per panel and configuration. Ranges for the response metrics show variation across index builds |
| `by-run.csv` | Four measured passes per process, dispersion, tail, pass drift, exact row overlap, rescoring and independent quality signals |
| `extremes.csv` | Longest single call and number of calls strictly over one millisecond across both orders. No trimming |
| `layout.csv` | Within each rival, ordered IDs, sets, changes in native scores by rank and scores of shared IDs for ordinary vs reordered indexes. Counts are questions per order |
| `resources.csv` | Per process, including the whole mixed queue. Byte fields are in bytes. CPU and window figures are milliseconds. Components differ across engines |
| `strata.csv` | Descriptive subgroups. Groups overlap across dimensions. `dense` counts distinct query terms passing the candidate's document-frequency cutoff |
| `preliminary.csv`, `preliminary-resources.csv`, `preliminary-answers.csv` | Seven additional completed processes from the original schedule, without matched repetitions. Reported separately from the paired comparison |
| `answers.csv` | Answer digest by corpus, order and engine variant. This covers IDs, order and score bits together. For direct Infino builds the final columns also check the NQ prefix against the old 1.0.1 library capture |

`quality.json.gz` contains hit bitmasks for each distinct response and the number of relevant documents per SciDocs topic. Bit 0 corresponds to rank 1. A value of −1 means that the query has no metric in this experiment. `rescore.gz` covers the union of returned rows, including truth. [rescore.py](../scripts/rescore.py) independently recounts word and document frequencies from the corpus. It checks that every native hit actually matches and asks what each hit would score by the reference formula. It verifies the reconstructed scores on the exhaustive top ten. A native answer can be entirely reasonable under its own scoring rule if it scores less under ours.

In `by-run.csv`, `changes_with_only_ties` means changed IDs with an unchanged exact reference score at every rank. `different_set_equal_sorted_scores` counts membership changes that disappear if you look at the multiset of actual reference scores, even if ordering changed too. The two can overlap. `different_set_lower_scores` counts the remaining membership changes. `top1_lower_under_reference` is deliberately narrower than a relevance judgment.

The Infino checks include the recorded number of nonempty indexed documents, 999,986 on Wikipedia and 25,657 on SciDocs. All layouts and the preliminary Infino builds are checked.

The published verification uses every call, including slower calls. `drop_slowest_1pct_us` is a diagnostic only. The paired bootstrap resamples query rows with all repeated measurements attached. The reported 95% interval is descriptive and conditional on the selected rival configuration. It cannot establish repeatability across computers.

## Running with a local supervisor

After `fixtures` and `compile`, an alternative to a single `measure` invocation is to run the following command repeatedly, one process per step, from the same checkout.

```sh
python3 run.py measure --next --out work/official
```

If you used `fixtures --cache PATH`, pass the same `--cache PATH` here. The last step reads the original text and labels. If it fails, restore the files or correct the path and repeat `measure --next` with the same `--out`. Completed calls are kept. The final `evidence/` directory appears only after the reports are complete.

The first step verifies the prepared files, then writes the binary and input manifest plus a host record. The runner checks the Java launcher, VM and module hashes before each Lucene job. Next come the two exhaustive scorers, then each configured program on each corpus in the registered order, then the reports. Stop after `Completed`. The scheduler checks the input files and executable hashes before each new run and requires completion markers for prior steps. It refuses to replace a partial attempt. Keep the entire attempt if a process fails. For a clean repetition, choose a new `--out` directory. In either form, `package` checks the raw records and builds the same compact archive.
