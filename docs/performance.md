# Performance and Scalability

Measured synthetic benchmark results, runner instructions, and raw JSON live in [benchmarks/README.md](../benchmarks/README.md), [benchmarks/REPORT.md](../benchmarks/REPORT.md), and [benchmarks/results/benchmark-results.json](../benchmarks/results/benchmark-results.json).

These are **synthetic benchmark results**, not production workload guarantees. All benchmark databases are temporary; the real `memory.db` is never used.

## Environment

- Date: `2026-12-26` (UTC)
- Python: `3.12.3`
- SQLite: `3.45.1`
- Platform: `Linux-7.0.0-56-generic-x86_64-with-glibc2.39`
- CPU: `11th Gen Intel(R) Core(TM) i3-1115G4 @ 3.00GHz` (4 logical CPUs)
- Memory: ~8 GB total
- Busy timeout: 5000 ms
- BM25 weights: title 5.0, content 1.0, tags 2.0
- Benchmark seed base: 42; 50 measured repetitions per query/operation after warm-up

## Dataset summary (actual measured)

| Dataset | Insertion time | Insertion rate | Single lookup mean | Active list mean | Baseline search mean | Prefix mean | Variants mean |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 | 0.304 s | 328.5/s | 0.498 ms | 0.755 ms | 0.712 ms | 0.718 ms | 0.805 ms |
| 1,000 | 3.233 s | 309.4/s | 0.568 ms | 2.284 ms | 1.134 ms | 1.209 ms | 1.299 ms |
| 10,000 | 33.634 s | 297.3/s | 0.677 ms | 30.826 ms | 9.118 ms | 8.477 ms | 7.859 ms |

## Query expansion overhead

Measured aggregate query latency across the five benchmark query types:

| Dataset | Baseline mean | Prefix mean / overhead | Variants mean / overhead | Errors |
|---:|---:|---|---|---:|
| 100 | 0.712 ms | 0.718 ms (+0.75%) | 0.805 ms (+13.08%) | 0 |
| 1,000 | 1.134 ms | 1.209 ms (+6.62%) | 1.299 ms (+14.58%) | 0 |
| 10,000 | 9.118 ms | 8.477 ms (-7.04%) | 7.859 ms (-13.81%) | 0 |

Negative measured overhead means the expanded query expressions happened to execute faster than the raw baseline queries in that run; it is not a claim that expansion inherently reduces SQLite work. Query expansion remains experimental and is not integrated into production retrieval.

## Concurrency and lock behavior

| Dataset | 4 readers throughput | Mixed readers/writers throughput | Errors | Short lock (0.20 s) writer elapsed |
|---:|---:|---:|---:|---:|
| 100 | 1522.3 ops/s | 970.7 ops/s | 0 | 0.239 s |
| 1,000 | 1147.5 ops/s | 937.5 ops/s | 0 | 0.233 s |
| 10,000 | 147.1 ops/s | 186.0 ops/s | 0 | 0.236 s |

A deliberate lock longer than the configured 5000 ms timeout on the 100-record dataset raised `OperationalError: database is locked` after ~5.009 s, confirming busy timeout behavior.

## Storage and backup/restore

| Dataset | DB size | FTS5 index size | FTS5 % of DB | Backup size | Backup mean | Verify mean | Restore mean |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 | 131,072 B | 61,440 B | 46.88% | 131,072 B | 11.163 ms | 2.916 ms | 13.486 ms |
| 1,000 | 700,416 B | 245,760 B | 35.09% | 700,416 B | 20.290 ms | 6.910 ms | 29.079 ms |
| 10,000 | 6,164,480 B | 1,925,120 B | 31.23% | 6,164,480 B | 209.877 ms | 73.638 ms | 359.809 ms |

WAL size measured 0 bytes before/after checkpoint because per-call connection close/auto-checkpoint behavior left no retained WAL frames in this benchmark flow. WAL recovery behavior is separately tested in `tests/test_backup_restore.py` with open writer connections and `wal_autocheckpoint=0`.

## Observed bottlenecks

1. **Bulk insertion** is dominated by `memory.create_memory()` per-record connection open/close and commit overhead (~300 records/sec), not raw FTS indexing.
2. **`list_active_memories(limit=20)`** scales with table size due to `ORDER BY created_at DESC` over the active view without an explicit supporting index (30.8 ms mean at 10k records).
3. **FTS5 search** remains millisecond-scale at 10k synthetic records (about 5.6-13.4 ms per baseline query type in this run).
4. **Backup/restore** scale with database/FTS index size; restore includes verification and content-digest checks.
5. **FTS5 index overhead** is roughly 31-47% of the database file for these synthetic records.

## Recommendations (not implemented in Day 7)

- Add an index for active-memory listing/created_at ordering if list latency matters.
- Consider batching insertion only if a separate bulk API is desired; preserve single-record API semantics.
- Evaluate query expansion adoption separately from performance (retrieval quality evidence is Day 5).
- Keep manual backup/restore verification; add scheduled/retention tooling only in a future approved change.

## Reproduce

```bash
python benchmarks/run_benchmarks.py --smoke --output-dir /tmp/agent-memory-bench-smoke
python benchmarks/run_benchmarks.py
```
