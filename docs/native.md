# What is inside the clock?

The [paired comparison](protocol.md) uses fast-bm25, Lucene and Infino. The [unpaired measurements](../results/native/tables/preliminary.csv) also include Tantivy. All four implement BM25 top ten and can return different answers.

## One call

Give the ranker an already split query, including repetitions. All rows are eligible. Return up to ten positive-scoring matches in descending native score order, with their zero-based input row numbers. A missing word adds nothing. There is no exact total-hit requirement. No result cache or text fetch. Reuse the read-only index, prepared strings and, where the interface accepts them, native term and Boolean query objects. The drivers don't supply lists of matching documents or precomputed answers.

| Entrant | Inside | Outside |
| --- | --- | --- |
| [fast-bm25](../src/stream.cpp) | Dictionary, repeat counts, weights and tables, allocations, screening, exact scoring and winner list | Query string views, input validation, output log |
| [Infino](../bench/rust/src/main.rs) | `SuperfileReader::bm25_search_pretokenized` in OR mode, lookup through scored rows, including internal row remapping | Query term slices, runtime creation and ordinarily runtime entry. The earlier version also pays for `block_on` per request |
| [Tantivy](../bench/rust/src/main.rs) | `Searcher::search`, including weight construction, with score-ordered `TopDocs` | Boolean query objects and collector configuration. In the boost variant only, repeated terms have been grouped before the clock |
| [Lucene](../bench/java/MillionLucene.java) | `IndexSearcher.search`, including rewrite, a new top-score collector manager with a hit-count threshold of ten, and [remapping BP hits](../bench/java/BPMillion.java) to input rows | Building SHOULD clauses, a precomputed external-ID array for BP, mapping the index |

The stop time is taken when the ranker has the ID/score pairs. Logging them as a common binary record and widening float scores to double happen afterwards. Query validation and logging between calls, allocations on prior calls and runtime activity can still affect the next observation. This is a measurement of these interfaces. It is impossible to charge the same instruction sequence to four different libraries.

C++ uses `clock_gettime_nsec_np(CLOCK_UPTIME_RAW)` on Apple silicon, Java uses `System.nanoTime` and Rust uses `Instant`. We use elapsed time. Nanosecond storage does not imply nanosecond resolution. Keep zero durations. Capture the process at both barriers through Darwin `proc_pid_rusage`. Convert CPU ticks with `mach_timebase_info`. Check the conversion against the process CPU clock in [host.py](../scripts/host.py). The timed-window counter deltas also cover work between calls and auxiliary threads. Physical footprint, resident bytes, high-water mark, component bytes and wall time answer different questions. File-backed mappings, especially Lucene's, need separate consideration.

## Why the scores differ

For each query token occurring `f` times in a document of length `L`, fast-bm25 adds

```text
log((N + 1) / (df + 0.5)) * (f * 2.2) / (f + 1.2 * (0.25 + 0.75 * L / mean_length))
```

Here `df` counts distinct documents with that token. Repeat the addition in query order, including duplicate tokens. Use exact integer lengths, binary64 operations, natural logarithms and lower input IDs for tied scores. The [reference](../src/oracle.cpp) walks every document without using the bound or posting representation. "Exact" means agreement with that reference on this machine, down to the score bits. It says nothing about human relevance or cross-platform libm identity.

- [Lucene BM25Similarity](https://github.com/apache/lucene/blob/releases/lucene/10.6.1/lucene/core/src/java/org/apache/lucene/search/similarities/BM25Similarity.java) uses a byte length norm, field document count, float scores and no overall factor of 2.2. Its [Boolean rewrite](https://github.com/apache/lucene/blob/releases/lucene/10.6.1/lucene/core/src/java/org/apache/lucene/search/BooleanQuery.java) can combine identical SHOULD clauses by adding boosts. BP may resolve ties by its internal order before we restore external IDs.
- [Infino's formula](https://docs.rs/crate/infino/1.1.0/source/src/superfile/fts/bm25.rs) also drops that constant. It uses its own byte-quantized lengths, float scores and the column's scored-document count. The OR path [groups duplicates](https://docs.rs/crate/infino/1.1.0/source/src/superfile/fts/reader/search.rs) with a frequency multiplier. The merged index can change tie order.
- [Tantivy BM25](https://docs.rs/crate/tantivy/0.27.0/source/src/query/bm25.rs) includes the factor of 2.2, uses a byte field norm, float scores and counts every indexed row here. The usual query has one SHOULD TermQuery per occurrence. Our alternate form uses one term with a multiplicity boost, formed before timing. It can change floating-point addition and which optimizations apply.

A single positive multiplier would leave an ideal ranking unchanged. Quantization, term grouping, precision, ties and the 14 empty rows in this million-document sample can matter. With 60,550,778 tokens, the two natural denominators for the average are 1,000,000 and 999,986. A successful token and document-frequency check cannot make these formulas identical.

In addition to hit count, order, stability and overlap, check the output against independent signals. NQ measures a listed answer string in one of the returned original passages, after NFD lowercasing and Unicode word/punctuation tokenization. One listed string earns the same credit at ranks one and ten. It can be accidental and may miss a correct paraphrase. The extra sample pools the listed aliases for normalized duplicates in the train file. SciDocs uses the official test judgments. Binary nDCG divides discounted gains through rank ten by the best possible gain on that topic, with discount `1/log2(rank+1)`. Recall divides the number of judged relevant hits by all positives on the topic. Average the topic scores, including zeros. Unjudged items contribute zero. These checks do not establish equivalent retrieval quality. There is no comparable relevance label in this experiment for the SQuAD or Game slices.

## Search Benchmark, the Game

The [pinned benchmark](https://github.com/infino-ai/search-benchmark-game/tree/d970277e51ad85ba6c507cd0e1c8265b797f4084) tests more operations and another collection. Our panel uses all 302 rows whose first tag was `term` or `union` out of 962. Reuse those texts after our common normalization. No phrase, conjunction, counting or server mode. Our clock excludes IPC, and we keep every timed call. **These numbers are not Game results.**

[Infino’s Game configuration](https://github.com/infino-ai/search-benchmark-game/blob/d970277e51ad85ba6c507cd0e1c8265b797f4084/engines/infino-main/src/lib.rs) and [compaction](https://github.com/infino-ai/search-benchmark-game/blob/d970277e51ad85ba6c507cd0e1c8265b797f4084/engines/infino-main/src/bin/build_index.rs) differ from a direct in-memory build.

| Choice | Game Infino main adapter | This study |
| --- | --- | --- |
| Dependency | Development checkout, test helpers enabled | Pinned releases, test helpers enabled |
| Input | LargeUtf8 text, table assigns the ID | Normalized LargeUtf8 text, explicit decimal primary key equal to input row + 1 |
| FTS | Standard analyzer, positions on, stored off, default BM25 | Same analyzer, positions off, stored off, explicit 1.2 and 0.75 |
| Layout | One hash bucket, incremental appends, table optimize down to one Superfile | One direct Superfile or that file through the native FTS postings merge, no deletions. Both end with one in-memory file |
| Merge budget | 8,192 MiB target plus 2,048 MiB input headroom | Standalone `BuilderOptions::new`, library defaults. The default input setting is 3,072 MiB in 1.1.0. The actual test process has a separate footprint cap |
| Search | Table snapshot, in-memory reader cache and one-thread reader pool | Direct pretokenized Superfile reader. Also test moving the whole direct loop inside a one-thread pool |
| Query language | Multiple Boolean, phrase and counting modes | Top ten OR only |

The [native merge](https://docs.rs/crate/infino/1.1.0/source/src/superfile/builder.rs) can permute the inverted index while leaving table rows in input order. For `compact` we verify the V12 map is a non-identity permutation of every row, and verify singleton answers after the library maps them back. We never call its private methods or substitute our own scorer. This gives Infino its native document clustering without the overhead of table orchestration. The merge of one run is still a different build from a many-file table compaction. The direct and merged measurements establish results for these public Superfile calls only.

## Building Infino

The [build driver](../scripts/infino.py) compiles the registry release and the benchmark harness as one binary. It verifies the crate archive and extracted source files, then checks the reachable dependency versions, edges and features against the locked graph. The entry point resolves the published modules from their source directory. The adapter calls the public API. Infino supplies the index, BM25 scorer and document map. These timings apply to that native build with ThinLTO and 16 codegen units.

To check the adapter separately against the library’s public interface, run this from the repository root with the pinned Rust toolchain.

```sh
RUSTFLAGS="-C target-cpu=native" cargo check --manifest-path bench/rust/Cargo.toml --locked --release --features i --bin measured-lexical -j1
```
