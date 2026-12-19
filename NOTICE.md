# Sources and rights

Copyright 2026 the fast-bm25 contributors.

The original code and documentation in this repository are licensed under the [Apache License, Version 2.0](LICENSE). Third-party software and data retain their own terms. This notice grants no additional rights to third-party materials or trademarks. No vendor endorsement or public leaderboard entry is implied.

## What is included

- Original experimental C++ rankers, a separate exhaustive scorer, adapters, reconstruction scripts and numerical measurements. The launcher generates standalone builds under `work/`.
- Numeric row selectors for one million passages in eleven public Parquet shards and 2,000 SQuAD question identifiers to reconstruct the benchmark sample. The README and results discuss individual example queries from FiQA and the Game, credited below. No query collections, source passages, answer keys, embeddings, native binaries, third-party source trees, index images or original judgment files are distributed here.
- Recorded measurements and derived statistics, including document ordinals, native scores, relevance indicators and timing streams. Treat source-derived information with the same care as the inputs.

## Data and benchmark design

Fetch and verify the original inputs locally. Access remains subject to the original providers' terms. A download URL and a checksum identify a file, not a license.

| Input | Credit and provenance | Use here |
| --- | --- | --- |
| English Wikipedia | Wikipedia contributors and [Cohere Labs, Wikipedia 2023-11 collection](https://huggingface.co/datasets/CohereLabs/wikipedia-2023-11-embed-multilingual-v3/tree/ade45fb52bd549f5e8c065636fe4160a43c2af36). See [Wikimedia terms](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use) and the dataset card for the respective materials | English text only, identifiers determined by [row offsets](inputs/source-rows.u32le). The downloaded source shards also contain unused vectors |
| NQ-Open | [Google Research, Natural Questions Open](https://github.com/google-research-datasets/natural-questions/tree/fb26a3073b1fe636c97302890a27b491d6530130/nq_open). Kwiatkowski et al., 2019 and Lee, Chang and Toutanova, 2019 | Full dev queries, a deterministic train sample and listed answer strings for a containment check |
| SQuAD 2.0 | Rajpurkar, Jia and Liang, [SQuAD](https://rajpurkar.github.io/SQuAD-explorer/), CC BY-SA 4.0 | Disjoint lists of 1,000 IDs each from the train file, one retained in full and one shortened by the stop list in `scripts/wiki.py` |
| Search Benchmark, the Game | [Infino project at d970277](https://github.com/infino-ai/search-benchmark-game/tree/d970277e51ad85ba6c507cd0e1c8265b797f4084), based on the benchmark credited to Jason Wolfe, copyright 2023. See the [upstream MIT license](https://github.com/infino-ai/search-benchmark-game/blob/d970277e51ad85ba6c507cd0e1c8265b797f4084/LICENSE) | Select the term and union queries locally, compare native configurations and document differences. No borrowed adapter code |
| SciDocs and FiQA | [BEIR](https://github.com/beir-cellar/beir#available-datasets), Thakur et al., 2021. [SciDocs](https://huggingface.co/datasets/BeIR/scidocs), Cohan et al., 2020. [FiQA](https://huggingface.co/datasets/BeIR/fiqa), Maia et al., 2018. The BEIR cards identify CC BY-SA 4.0 | Full public BEIR test splits. FiQA is part of the reconstruction, SciDocs is the separate comparison |

See [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) for attribution and share-alike conditions. Normalization, passage selection, shortening and metrics are described in [the protocol](docs/protocol.md), [preparation](scripts/prepare.py) and [Wikipedia sampling](scripts/wiki.py). Other named collections in the variant measurements appear as summary statistics only.

## Software

Install dependencies from their original publishers. The repository tracks dependency resolutions and checksums. It does not distribute the libraries.

- [Apache Lucene](https://lucene.apache.org/) core and misc 10.6.1 and 10.6.0, Apache-2.0. Download from Maven Central and verify [SHA-512](bench/java/jars.sha512).
- [Infino](https://github.com/infino-ai/infino), releases 1.1.0 and 1.0.1, Apache-2.0. [Tantivy](https://github.com/quickwit-oss/tantivy) 0.27.0, MIT. See the two locked Cargo dependency graphs for resolved transitive dependencies and the corresponding package metadata for individual licenses.
- [Apache Arrow](https://arrow.apache.org/) for local data extraction, Apache-2.0. Use your own C++ toolchain, Rust toolchain, JDK and Python installation. Rust crate checksums and pinned Maven downloads are independent of local build flags.

The code uses standard BM25 and established ideas in upper-bound pruning, integer packing, document reordering and SIMD. See [the implementation guide](docs/ranker.md) for differences between the variants and links to prior work.
