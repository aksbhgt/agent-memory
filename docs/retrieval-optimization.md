# Retrieval Optimization: BM25 Weight Experiments

## 1. Objective

Evaluate whether changing SQLite FTS5 BM25 column weights improves
the ranking quality of agent-memory retrieval.

The existing production configuration is:

- Title: 5.0
- Content: 1.0
- Tags: 2.0

The experiment compares alternative configurations against this baseline.
The production search implementation remains unchanged.

## 2. Methodology

- Used the isolated retrieval evaluation database.
- Evaluated the same five queries and relevance labels used in the
  retrieval evaluation baseline.
- Retrieved the top five results for each query.
- Verified that superseded memories were excluded.
- Calculated macro Precision@5, Recall@5, and Mean Reciprocal Rank (MRR).
- Tested five configurations, including the existing baseline.

No production database records were modified.

## 3. Results

| Configuration | Title | Content | Tags | Precision@5 | Recall@5 | MRR |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 5.0 | 1.0 | 2.0 | 0.400 | 1.000 | 0.800 |
| Title-heavy | 8.0 | 1.0 | 2.0 | 0.400 | 1.000 | 0.650 |
| Balanced | 3.0 | 2.0 | 2.0 | 0.400 | 1.000 | 0.800 |
| Content-heavy | 3.0 | 4.0 | 2.0 | 0.400 | 1.000 | 0.800 |
| Tags-heavy | 3.0 | 1.0 | 5.0 | 0.400 | 1.000 | 0.700 |

## 4. Analysis and Decision

The existing baseline achieved an MRR of 0.800.

- Increasing title weight reduced MRR to 0.650.
- Increasing tags weight reduced MRR to 0.700.
- Balanced and content-heavy configurations matched the baseline.
- Precision@5 and Recall@5 remained unchanged across all configurations.

The baseline configuration (5.0, 1.0, 2.0) is retained.

There is no measured improvement that justifies changing the production
search implementation.

## 5. Evaluation Limitations

This experiment is preliminary.

- Only five queries were evaluated.
- The relevance labels were manually assigned.
- The dataset contains a limited number of seeded memories.
- Precision@5 and Recall@5 do not distinguish ranking quality when
  every relevant record appears in the top five.
- Results may not represent retrieval performance on larger,
  real-world memory collections.

These measurements should not be interpreted as proof of general
retrieval quality.

## 6. Future Improvements

Future evaluation work should consider:

1. Precision@1 to measure whether the first result is relevant.
2. NDCG@5 to evaluate ranking quality across the top five results.
3. A larger and more diverse query dataset.
4. More varied memory types, projects, agents, and query formulations.
5. Evaluation of ambiguous, partial, and natural-language queries.
6. Repeated experiments with a documented relevance-judgment process.

Any future optimization should be supported by measurable improvements
on a broader evaluation dataset.

## 7. Conclusion

The BM25 weight experiment did not demonstrate an improvement over the
existing configuration.

The current production weights remain:

`bm25(memories_fts, 5.0, 1.0, 2.0)`

No changes were made to `src/agent_memory/search.py`.
