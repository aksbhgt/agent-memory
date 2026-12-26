# Agent Memory Benchmarks

Reproducible performance benchmarks for the local Agent Memory engine.

All benchmark data is synthetic and all databases are created in temporary directories. The real `~/agent-memory/memory.db` is never used as a benchmark dataset.

## Files

- `dataset.py` — deterministic synthetic memory/dataset generator and temporary schema setup.
- `generate_dataset.py` — CLI wrapper to generate a temporary synthetic database.
- `run_benchmarks.py` — benchmark runner measuring insertion, retrieval, FTS5, query expansion, concurrency, storage, backup and restore.
- `results/benchmark-results.json` — machine-readable results from the latest full run.
- `REPORT.md` — generated Markdown report from the latest full run.

## Requirements

- Python 3.12+
- The project package available in the environment (`python -m pip install -e ".[dev]"`)
- No external benchmarking dependencies are required.

## Quick smoke benchmark

```bash
python benchmarks/run_benchmarks.py --smoke --output-dir /tmp/agent-memory-bench-smoke
```

This runs a 100-memory dataset with 5 repetitions and writes `benchmark-results.json` and `SMOKE-REPORT.md` under the output directory.

## Full benchmark

```bash
python benchmarks/run_benchmarks.py
```

Defaults:

- Dataset sizes: 100, 1,000 and 10,000 memories.
- Base seed: 42 (dataset seed is `seed + size`).
- 50 measured repetitions per query/operation after warm-up.
- Full run includes one deliberate 5-second busy-timeout check on the smallest dataset.

Results are written to:

- `benchmarks/results/benchmark-results.json`
- `benchmarks/REPORT.md`

Useful options:

```bash
python benchmarks/run_benchmarks.py \
  --sizes 100 1000 \
  --seed 42 \
  --repeats 20 \
  --output-dir /tmp/agent-memory-bench

python benchmarks/run_benchmarks.py --smoke --skip-timeout-test
```

## Synthetic dataset generator

Generate a temporary synthetic SQLite database directly:

```bash
python benchmarks/generate_dataset.py --size 1000 --db /tmp/agent-memory-synthetic.db
```

The generator creates realistic templates across projects, agents, memory types and tags. Approximately 10% of records are deterministically marked as superseded with non-overlapping replacement relationships.

## Measurements

For each dataset size, the runner measures:

1. Insertion through the production `memory.create_memory()` API (total time and records/sec).
2. Single memory lookup and active-memory list latency.
3. FTS5 query latency across exact phrase, multi-term, content-heavy, small-limit and broad-limit queries.
4. Baseline search, prefix query expansion and conservative singular/plural variant latency and overhead.
5. Simultaneous readers, mixed readers/writers, short lock contention and busy-timeout behavior.
6. Storage size, checkpoint behavior and FTS5 index size via SQLite `dbstat`.
7. Backup duration, verification duration, restore duration and backup size using the real backup module.

Latency summaries use `time.perf_counter()`, include mean, median (p50), p95, p99, minimum and maximum, and distinguish setup time from measured work.

## Reproducibility and limitations

- Results are synthetic and hardware-dependent; they are not production workload guarantees.
- Warm-up calls are performed before query/lookup measurements so cache effects are reduced.
- Bulk insertion is measured once per dataset using the production API, including per-record connection/commit overhead.
- Backup/restore timings include verification work performed by the backup module.
- Results depend on Python/SQLite versions, CPU, storage speed, background load and filesystem state. The runner records environment metadata in every results JSON file.
