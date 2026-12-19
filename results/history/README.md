# Variant measurements

Run `python3 results/history/recount.py` from the repository root to check the file hashes, timing distributions, comparison ratios, storage percentages and candidate counts. The main `python3 run.py audit` command includes this calculation.

To check the FiQA results directly, download the [BEIR FiQA archive](https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/fiqa.zip) and run `python3 results/history/fiqa.py /path/to/fiqa.zip`. The script verifies the archive, ranks the test questions and checks document IDs and scores. Math libraries can differ in the last bits of a logarithm.

## Reading the files

| File | Unit and scope |
|---|---|
| durations.csv.gz | One row per question, program and order on the recorded NQ and transfer panels. All four elapsed times are in ns. |
| summaries.csv | Mean, nearest ranks, posting-array bytes and consistency fields. One program in one order per row. Answer hashes cover one result per question in input order. |
| storage.json | Counts and byte sizes from the 100,000-passage trial. The count of escapes below 15 and the raised ceilings came from independent re-encoding. |
| cpu.csv.gz | Measured ranking CPU time for matched reversible and split layouts with 256 replacements. IDs 0–119 and 240–359 are full questions. IDs 120–239 are shortened. |
| keyword.csv.gz | Matched and early rejection, both on the original reversible format with changes kept separately. The panel contains 5,000 different 2–4-token keyword queries. Four measured elapsed times per question per order, before text delivery. |
| admissions.csv | One conceptual pass of the Wikipedia workload. Two batch policies. Offline arithmetic over saved text and query order. No engine counters. The final column counts distinct question words present in 48,000 through 125,000 passages, inclusive. |
| overlap.csv | VM1 question-level top-ten intersection count and ordered equality flag. |
| rivals.csv.gz | M4 native calls. “one” is the fixed-scale packed control, i Infino, j Lucene and t Tantivy. “public” selects the term/union group on the same million passages. |
| updates.csv.gz | Individual reads and updates in replay order. Initial build and restart are excluded. |

`factorial` crosses a cutoff of 48,000 or 125,001 with fixed 256-row windows or four 256-row windows followed by windows of up to 1,024. `pair` stores counts separately and uses a fixed scale. `splitdyn` refreshes the scale as the threshold rises. `stream` uses a cutoff of 48,000. `relative` uses the ceiling of 4.8% of the collection. See the [variant map](../../docs/ranker.md) and [two-order commands](../../README.md#data-and-builds).

The [static ranking replay](../replay/README.md) covers Wikipedia and FiQA. The 100,000-passage storage and update measurements support arithmetic checks only. This package has no update engine.
