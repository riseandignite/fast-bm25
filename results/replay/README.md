# Checking 20 C++ configurations

The [M4 replay](history.csv) covers 17 Wikipedia configurations and three FiQA configurations, each in order A. All 253,256 recorded calls matched the exhaustive result in ordered IDs and binary64 scores. The posting byte counts and digests matched the [two-order measurements](../history/summaries.csv).

The [candidate counts](counts.csv) agree question by question with [the separate reconstruction](../history/admissions.csv). Over 3,610 NQ questions the two window schedules admit 1,506,675 and 1,536,708 candidates. Larger windows admit more candidates on 3,565 questions.

Each directory contains build hashes, normalized input metadata, reference answers, process records and nanosecond streams. See the [NQ builds](nq/builds.json), [FiQA builds](fiqa/builds.json) and [variant map](../../docs/ranker.md).

Run `python3 run.py audit` from the repository root to reconstruct the records and verify their hashes, posting digests, response equality, candidate counts and arithmetic. For a new measurement with both orders, use `python run.py history` after [setup](../../README.md#data-and-builds).
