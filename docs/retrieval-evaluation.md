
# Retrieval Quality Evaluation

## 1. Objective

Evaluate the retrieval quality of the Agent Memory system using a controlled dataset and standard information retrieval metrics.

The evaluation measures:
- Precision@5
- Recall@5
- Mean Reciprocal Rank (MRR)

The existing search implementation is evaluated without changing its BM25 ranking configuration.

## 2. Evaluation Dataset

| Property | Value |
|---|---:|
| Total seeded memories | 26 |
| Active memories | 25 |
| Superseded memories | 1 |
| Evaluation queries | 5 |
| Relevant memories per query | 2 |
| Results requested per query | 5 |

### Query categories

1. PostgreSQL connection pooling
2. Python virtual environments
3. MCP server integration
4. SQLite transaction handling
5. Memory supersession history

Each query has manually labelled relevant and non-relevant records.

The supersession evaluation verifies that outdated memories are excluded from active search results.

## 3. Evaluation Metrics

### Precision@5

Measures the proportion of relevant results among the five returned results.

### Recall@5

Measures the proportion of all known relevant memories retrieved within the top five results.

### Mean Reciprocal Rank (MRR)

Measures how highly the first relevant result is ranked.

## 4. Baseline Results

| Metric | Macro Average |
|---|---:|
| Precision@5 | 0.400 |
| Recall@5 | 1.000 |
| MRR | 0.800 |

### Per-query results

| Query | Precision@5 | Recall@5 | MRR |
|---|---:|---:|---:|
| PostgreSQL connection pooling | 0.400 | 1.000 | 0.500 |
| Python virtual environment | 0.400 | 1.000 | 1.000 |
| MCP server integration | 0.400 | 1.000 | 0.500 |
| SQLite transaction handling | 0.400 | 1.000 | 1.000 |
| Memory supersession history | 0.400 | 1.000 | 1.000 |

## 5. Analysis

- All known relevant memories were retrieved across the five queries.
- Two of the five returned results were relevant for each query.
- The first relevant result appeared at rank 1 for three queries and rank 2 for two queries.
- Superseded memories were excluded from active search results.

The baseline indicates strong recall and reasonably good early ranking, while precision leaves room for improvement.

## 6. Test Results

Historical Day 1 regression suite:

- 28 tests passed.
- 57 subtests passed.
- No failures.

Current suite status and expanded evaluation details are maintained in the repository tests and `benchmarks/REPORT.md`.

The evaluation tests use an isolated temporary SQLite database created from the existing schema. The real project database is not modified.

## 7. Limitations

This is a controlled preliminary benchmark, not a representative production evaluation.

- The dataset is small.
- Relevance labels are manually assigned.
- Queries are limited to five technical categories.
- Results do not establish general retrieval quality across arbitrary user queries.

Larger and more diverse datasets are required for stronger conclusions.

## 8. Next Steps

- Evaluate retrieval performance on a larger dataset.
- Investigate ranking errors.
- Compare alternative BM25 field weights.
- Measure retrieval latency.
- Preserve this baseline for comparison with future search improvements.
