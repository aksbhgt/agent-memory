#!/usr/bin/env python3
"""Reproducible benchmark runner for Agent Memory.

All benchmark databases are created inside temporary directories. The real
memory.db is never opened for writing or used as a benchmark dataset.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from unittest.mock import patch

# Make sibling benchmark modules importable when run as a script.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dataset  # noqa: E402

from agent_memory import backup, database, memory, query_expansion, search  # noqa: E402


QUERY_SPECS = [
    {
        "name": "exact_phrase",
        "query": '"connection pooling"',
        "limit": 5,
    },
    {
        "name": "multi_term",
        "query": "python virtual environment",
        "limit": 5,
    },
    {
        "name": "content_heavy",
        "query": "configure pgbouncer reuse database sessions efficiently",
        "limit": 5,
    },
    {
        "name": "broad_limit_1",
        "query": "database",
        "limit": 1,
    },
    {
        "name": "broad_limit_50",
        "query": "database",
        "limit": 50,
    },
]


def percentile(sorted_values: list[float], fraction: float) -> float | None:
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return sorted_values[0]

    position = (len(sorted_values) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    weight = position - lower
    return (
        sorted_values[lower] * (1 - weight)
        + sorted_values[upper] * weight
    )


def summarize(samples_ms: list[float], errors: int = 0) -> dict:
    if not samples_ms:
        return {
            "sample_count": 0,
            "error_count": errors,
            "error_rate": 1.0 if errors else 0.0,
            "mean_ms": None,
            "median_ms": None,
            "p95_ms": None,
            "p99_ms": None,
            "min_ms": None,
            "max_ms": None,
        }

    ordered = sorted(samples_ms)
    return {
        "sample_count": len(ordered),
        "error_count": errors,
        "error_rate": errors / (len(ordered) + errors),
        "mean_ms": mean(ordered),
        "median_ms": percentile(ordered, 0.50),
        "p95_ms": percentile(ordered, 0.95),
        "p99_ms": percentile(ordered, 0.99),
        "min_ms": ordered[0],
        "max_ms": ordered[-1],
    }


def cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def memory_total_bytes() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        pass
    return None


def environment_info() -> dict:
    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "python_version": sys.version.split()[0],
        "python_full_version": sys.version,
        "sqlite_version": sqlite3.sqlite_version,
        "sqlite_threadsafety": sqlite3.threadsafety,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_model": cpu_model(),
        "cpu_count": os.cpu_count(),
        "memory_total_bytes": memory_total_bytes(),
        "busy_timeout_ms": database.BUSY_TIMEOUT_MS,
        "bm25_weights": {"title": 5.0, "content": 1.0, "tags": 2.0},
    }


def make_connection_factory(db_path: Path):
    def factory():
        return database.get_connection(db_path)

    return factory


def file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def measure_call(function, iterations: int):
    durations = []
    errors = 0
    results = []
    for _ in range(iterations):
        start = time.perf_counter()
        try:
            results.append(function())
        except Exception:
            errors += 1
        durations.append((time.perf_counter() - start) * 1000)
    return durations, errors, results


def run_concurrency_benchmarks(db_path: Path, repeats: int, include_timeout_test: bool) -> dict:
    factory = make_connection_factory(db_path)
    results = {}

    # 1. Multiple simultaneous readers.
    reader_count = 4
    ops_per_reader = max(5, repeats // 5)
    barrier = threading.Barrier(reader_count)
    reader_samples = [[] for _ in range(reader_count)]
    reader_errors = [[] for _ in range(reader_count)]
    reader_results = [0] * reader_count

    def reader_worker(index):
        try:
            barrier.wait()
            for op in range(ops_per_reader):
                spec = QUERY_SPECS[op % len(QUERY_SPECS)]
                start = time.perf_counter()
                try:
                    rows = search.search_memories(
                        spec["query"],
                        limit=spec["limit"],
                        project=None,
                    )
                    reader_results[index] += len(rows)
                except Exception as error:
                    reader_errors[index].append(f"{type(error).__name__}: {error}")
                reader_samples[index].append(
                    (time.perf_counter() - start) * 1000
                )
        except Exception as error:
            reader_errors[index].append(f"{type(error).__name__}: {error}")

    with patch.object(search, "get_connection", new=factory), patch.object(
        memory, "get_connection", new=factory
    ):
        start_wall = time.perf_counter()
        threads = [
            threading.Thread(target=reader_worker, args=(index,))
            for index in range(reader_count)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        elapsed = time.perf_counter() - start_wall

    all_reader_samples = [
        sample for samples in reader_samples for sample in samples
    ]
    all_reader_errors = [
        error for errors in reader_errors for error in errors
    ]
    total_ops = reader_count * ops_per_reader
    results["simultaneous_readers"] = {
        "threads": reader_count,
        "operations_per_thread": ops_per_reader,
        "total_operations": total_ops,
        "elapsed_seconds": elapsed,
        "throughput_ops_per_second": total_ops / elapsed if elapsed else None,
        "latency": summarize(
            all_reader_samples,
            errors=len(all_reader_errors),
        ),
        "errors": all_reader_errors[:20],
        "total_rows_returned": sum(reader_results),
    }

    # 2. Mixed readers and writers.
    mixed_barrier = threading.Barrier(4)
    mixed_reader_samples = [[], []]
    mixed_writer_samples = [[], []]
    mixed_errors = []
    writer_count = 2
    mixed_reader_ops = max(5, repeats // 5)
    mixed_writer_ops = max(3, repeats // 10)

    def mixed_reader_worker(index):
        try:
            mixed_barrier.wait()
            for op in range(mixed_reader_ops):
                spec = QUERY_SPECS[op % len(QUERY_SPECS)]
                start = time.perf_counter()
                try:
                    search.search_memories(
                        spec["query"],
                        limit=spec["limit"],
                    )
                except Exception as error:
                    mixed_errors.append(
                        f"reader-{index} {type(error).__name__}: {error}"
                    )
                mixed_reader_samples[index].append(
                    (time.perf_counter() - start) * 1000
                )
        except Exception as error:
            mixed_errors.append(f"reader-{index} {type(error).__name__}: {error}")

    def mixed_writer_worker(index):
        try:
            mixed_barrier.wait()
            for op in range(mixed_writer_ops):
                start = time.perf_counter()
                try:
                    memory.create_memory(
                        agent=f"benchmark-writer-{index}",
                        project="BenchmarkConcurrency",
                        memory_type="fact",
                        title=f"Mixed concurrent writer {index}-{op}",
                        content=(
                            f"Synthetic concurrent write {index}-{op} "
                            "database benchmark record."
                        ),
                        tags="benchmark,concurrency,writer",
                        source="benchmark://concurrency",
                    )
                except Exception as error:
                    mixed_errors.append(
                        f"writer-{index} {type(error).__name__}: {error}"
                    )
                mixed_writer_samples[index].append(
                    (time.perf_counter() - start) * 1000
                )
        except Exception as error:
            mixed_errors.append(f"writer-{index} {type(error).__name__}: {error}")

    with patch.object(search, "get_connection", new=factory), patch.object(
        memory, "get_connection", new=factory
    ):
        start_wall = time.perf_counter()
        threads = [
            threading.Thread(target=mixed_reader_worker, args=(0,)),
            threading.Thread(target=mixed_reader_worker, args=(1,)),
            threading.Thread(target=mixed_writer_worker, args=(0,)),
            threading.Thread(target=mixed_writer_worker, args=(1,)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        elapsed = time.perf_counter() - start_wall

    reader_latencies = [
        sample for samples in mixed_reader_samples for sample in samples
    ]
    writer_latencies = [
        sample for samples in mixed_writer_samples for sample in samples
    ]
    total_mixed_ops = (
        2 * mixed_reader_ops + writer_count * mixed_writer_ops
    )
    results["mixed_readers_writers"] = {
        "reader_threads": 2,
        "writer_threads": writer_count,
        "reader_operations": 2 * mixed_reader_ops,
        "writer_operations": writer_count * mixed_writer_ops,
        "total_operations": total_mixed_ops,
        "elapsed_seconds": elapsed,
        "throughput_ops_per_second": (
            total_mixed_ops / elapsed if elapsed else None
        ),
        "reader_latency": summarize(
            reader_latencies,
            errors=sum(1 for item in mixed_errors if item.startswith("reader")),
        ),
        "writer_latency": summarize(
            writer_latencies,
            errors=sum(1 for item in mixed_errors if item.startswith("writer")),
        ),
        "error_count": len(mixed_errors),
        "error_rate": (
            len(mixed_errors) / total_mixed_ops if total_mixed_ops else None
        ),
        "errors": mixed_errors[:20],
    }

    # 3. Short lock wait behavior (busy timeout allows the writer to succeed).
    hold_seconds = 0.20
    acquired = threading.Event()
    release_result = {}

    def short_lock_holder():
        connection = sqlite3.connect(str(db_path), timeout=5)
        try:
            connection.execute("PRAGMA busy_timeout = 5000")
            connection.execute("BEGIN IMMEDIATE")
            release_result["acquired"] = True
            acquired.set()
            time.sleep(hold_seconds)
            connection.rollback()
        finally:
            connection.close()

    with patch.object(memory, "get_connection", new=factory):
        holder = threading.Thread(target=short_lock_holder)
        holder.start()
        acquired.wait(timeout=5)
        start = time.perf_counter()
        short_error = None
        try:
            memory.create_memory(
                agent="benchmark-lock-writer",
                project="BenchmarkContention",
                memory_type="fact",
                title="Short lock wait writer",
                content="Waited for a short write lock then succeeded.",
                tags="benchmark,contention",
                source="benchmark://contention",
            )
        except Exception as error:
            short_error = f"{type(error).__name__}: {error}"
        short_elapsed = time.perf_counter() - start
        holder.join(timeout=5)

    results["short_lock_wait"] = {
        "lock_hold_seconds": hold_seconds,
        "writer_elapsed_seconds": short_elapsed,
        "error": short_error,
        "succeeded": short_error is None,
    }

    # 4. Deliberate busy-timeout expiration (optional; adds ~5s once per run).
    results["busy_timeout_test"] = None
    if include_timeout_test:
        acquired = threading.Event()
        release_result = {}

        def long_lock_holder():
            connection = sqlite3.connect(str(db_path), timeout=5)
            try:
                connection.execute("PRAGMA busy_timeout = 5000")
                connection.execute("BEGIN IMMEDIATE")
                release_result["acquired"] = True
                acquired.set()
                time.sleep(database.BUSY_TIMEOUT_MS / 1000 + 0.5)
                connection.rollback()
            finally:
                connection.close()

        with patch.object(memory, "get_connection", new=factory):
            holder = threading.Thread(target=long_lock_holder)
            holder.start()
            acquired.wait(timeout=5)
            start = time.perf_counter()
            timeout_error = None
            try:
                memory.create_memory(
                    agent="benchmark-timeout-writer",
                    project="BenchmarkTimeout",
                    memory_type="fact",
                    title="Busy timeout writer",
                    content="This write should hit the configured busy timeout.",
                    tags="benchmark,timeout",
                    source="benchmark://timeout",
                )
            except Exception as error:
                timeout_error = f"{type(error).__name__}: {error}"
            timeout_elapsed = time.perf_counter() - start
            holder.join(timeout=10)

        results["busy_timeout_test"] = {
            "configured_busy_timeout_ms": database.BUSY_TIMEOUT_MS,
            "elapsed_seconds": timeout_elapsed,
            "error": timeout_error,
            "timed_out": timeout_error is not None,
        }

    return results


def run_dataset(size: int, seed: int, repeats: int, include_timeout_test: bool) -> dict:
    temp_root = tempfile.TemporaryDirectory(prefix=f"agent-memory-bench-{size}-")
    base = Path(temp_root.name)
    data_dir = base / "data"
    data_dir.mkdir(mode=0o700)
    db_path = data_dir / "memory.db"
    backup_dir = base / "backups"
    restore_dir = base / "restores"
    restore_dir.mkdir(mode=0o700)

    dataset.create_schema(db_path)
    records = dataset.generate_records(size, seed)
    supersession_pairs = dataset.generate_supersession_pairs(size, seed)
    factory = make_connection_factory(db_path)

    result = {
        "dataset_size": size,
        "seed": seed + size,
        "temp_directory": str(base),
    }

    try:
        with patch.object(memory, "get_connection", new=factory), patch.object(
            search, "get_connection", new=factory
        ):
            # Warm up engine connection and FTS trigger path before measuring.
            warmup_ids = []
            for index in range(2):
                warmup_ids.append(
                    memory.create_memory(
                        agent="benchmark-warmup",
                        project="BenchmarkWarmup",
                        memory_type="fact",
                        title=f"Warmup record {index}",
                        content="Warmup record for benchmark engine initialization.",
                        tags="warmup",
                    )
                )
            with database.get_connection(db_path) as connection:
                for memory_id in warmup_ids:
                    connection.execute(
                        "DELETE FROM memories WHERE id = ?",
                        (memory_id,),
                    )

            # 1. Measured insertion through the production memory API.
            memory_ids = []
            insert_start = time.perf_counter()
            insert_errors = 0
            for record in records:
                try:
                    memory_ids.append(
                        memory.create_memory(
                            agent=record["agent"],
                            project=record["project"],
                            memory_type=record["memory_type"],
                            title=record["title"],
                            content=record["content"],
                            tags=record["tags"],
                            source=record["source"],
                        )
                    )
                except Exception:
                    insert_errors += 1
            insertion_seconds = time.perf_counter() - insert_start

            result["insertion"] = {
                "count": size,
                "total_seconds": insertion_seconds,
                "memories_per_second": size / insertion_seconds if insertion_seconds else None,
                "error_count": insert_errors,
            }

            # Supersession setup is separate from insertion measurement.
            supersede_start = time.perf_counter()
            supersede_errors = 0
            for old_index, new_index, reason in supersession_pairs:
                try:
                    memory.supersede_memory(
                        memory_ids[old_index],
                        memory_ids[new_index],
                        reason,
                    )
                except Exception:
                    supersede_errors += 1
            supersede_seconds = time.perf_counter() - supersede_start
            result["supersession_setup"] = {
                "count": len(supersession_pairs),
                "total_seconds": supersede_seconds,
                "error_count": supersede_errors,
            }

            final_counts = {}
            with database.get_connection(db_path) as connection:
                final_counts = {
                    "memories": connection.execute(
                        "SELECT COUNT(*) FROM memories"
                    ).fetchone()[0],
                    "active": connection.execute(
                        "SELECT COUNT(*) FROM active_memories"
                    ).fetchone()[0],
                    "supersessions": connection.execute(
                        "SELECT COUNT(*) FROM supersessions"
                    ).fetchone()[0],
                }
            result["record_counts"] = final_counts

            # 2. Single lookup and active list retrieval.
            lookup_id = memory_ids[0]
            for _ in range(3):
                memory.get_memory(lookup_id)
            lookup_durations, lookup_errors, _ = measure_call(
                lambda: memory.get_memory(lookup_id),
                repeats,
            )
            result["retrieval"] = {
                "single_lookup": summarize(lookup_durations, lookup_errors),
            }

            for _ in range(3):
                memory.list_active_memories(limit=20)
            list_durations, list_errors, _ = measure_call(
                lambda: memory.list_active_memories(limit=20),
                repeats,
            )
            result["retrieval"]["active_memory_list_limit_20"] = summarize(
                list_durations,
                list_errors,
            )

            # 3/4. FTS5 queries and query-expansion comparisons.
            approach_functions = {
                "baseline": lambda spec: search.search_memories(
                    spec["query"],
                    limit=spec["limit"],
                ),
                "prefix_expansion": lambda spec: query_expansion.search_memories_expanded(
                    spec["query"],
                    limit=spec["limit"],
                ),
                "conservative_variants": lambda spec: query_expansion.search_memories_variants(
                    spec["query"],
                    limit=spec["limit"],
                ),
            }

            approach_results = {}
            fts_results = {}

            for approach_name, function in approach_functions.items():
                aggregate_samples = []
                aggregate_errors = 0
                per_query = {}

                for spec in QUERY_SPECS:
                    for _ in range(2):
                        function(spec)

                    samples = []
                    errors = 0
                    result_count = None
                    for iteration in range(repeats):
                        start = time.perf_counter()
                        try:
                            rows = function(spec)
                            if iteration == 0:
                                result_count = len(rows)
                        except Exception:
                            errors += 1
                        samples.append((time.perf_counter() - start) * 1000)

                    aggregate_samples.extend(samples)
                    aggregate_errors += errors
                    per_query[spec["name"]] = {
                        "query": spec["query"],
                        "limit": spec["limit"],
                        "result_count": result_count,
                        "latency": summarize(samples, errors),
                    }

                    if approach_name == "baseline":
                        fts_results[spec["name"]] = {
                            "query": spec["query"],
                            "limit": spec["limit"],
                            "result_count": result_count,
                            "latency": summarize(samples, errors),
                        }

                approach_results[approach_name] = {
                    "aggregate": summarize(aggregate_samples, aggregate_errors),
                    "per_query": per_query,
                }

            baseline_mean = approach_results["baseline"]["aggregate"]["mean_ms"]
            baseline_median = approach_results["baseline"]["aggregate"]["median_ms"]
            for approach_name in ("prefix_expansion", "conservative_variants"):
                aggregate = approach_results[approach_name]["aggregate"]
                aggregate["overhead_by_mean_percent"] = (
                    (aggregate["mean_ms"] - baseline_mean)
                    / baseline_mean
                    * 100
                    if baseline_mean
                    else None
                )
                aggregate["overhead_by_median_percent"] = (
                    (aggregate["median_ms"] - baseline_median)
                    / baseline_median
                    * 100
                    if baseline_median
                    else None
                )

            result["fts_queries"] = fts_results
            result["query_expansion"] = approach_results

            # 5. Concurrent access and lock behavior.
            result["concurrency"] = run_concurrency_benchmarks(
                db_path,
                repeats,
                include_timeout_test,
            )

            # 6. Storage measurements before and after checkpoint.
            wal_path = db_path.with_name(db_path.name + "-wal")
            shm_path = db_path.with_name(db_path.name + "-shm")
            before_checkpoint = {
                "database_size_bytes": file_size(db_path),
                "wal_size_bytes": file_size(wal_path),
                "shm_size_bytes": file_size(shm_path),
            }

            checkpoint_start = time.perf_counter()
            checkpoint_result = backup.checkpoint_database(db_path, "TRUNCATE")
            checkpoint_seconds = time.perf_counter() - checkpoint_start

            with database.get_connection(db_path) as connection:
                fts_index_bytes = connection.execute(
                    """
                    SELECT COALESCE(SUM(pgsize), 0)
                    FROM dbstat
                    WHERE name LIKE 'memories_fts%'
                    """
                ).fetchone()[0]
                total_pages_bytes = connection.execute(
                    "SELECT COALESCE(SUM(pgsize), 0) FROM dbstat"
                ).fetchone()[0]
                text_payload_bytes = connection.execute(
                    """
                    SELECT COALESCE(SUM(
                        length(CAST(title AS BLOB)) +
                        length(CAST(content AS BLOB)) +
                        length(CAST(tags AS BLOB))
                    ), 0)
                    FROM memories
                    """
                ).fetchone()[0]
                storage_counts = {
                    "memories": connection.execute(
                        "SELECT COUNT(*) FROM memories"
                    ).fetchone()[0],
                    "active": connection.execute(
                        "SELECT COUNT(*) FROM active_memories"
                    ).fetchone()[0],
                    "supersessions": connection.execute(
                        "SELECT COUNT(*) FROM supersessions"
                    ).fetchone()[0],
                }

            result["storage"] = {
                "before_checkpoint": before_checkpoint,
                "checkpoint_seconds": checkpoint_seconds,
                "checkpoint_result": checkpoint_result,
                "database_size_bytes": file_size(db_path),
                "wal_size_bytes": file_size(wal_path),
                "shm_size_bytes": file_size(shm_path),
                "fts_index_bytes": fts_index_bytes,
                "total_pages_bytes": total_pages_bytes,
                "text_payload_bytes": text_payload_bytes,
                "fts_index_percent_of_database": (
                    fts_index_bytes / file_size(db_path) * 100
                    if file_size(db_path)
                    else None
                ),
                "counts_after_concurrency": storage_counts,
            }

            # 7. Backup and restore measurements.
            backup_repetitions = 1 if repeats <= 5 else 3
            backup_durations = []
            verify_durations = []
            restore_durations = []
            backup_sizes = []
            backup_errors = 0
            restore_errors = 0
            backup_details = []

            for index in range(backup_repetitions):
                start = time.perf_counter()
                try:
                    backup_result = backup.backup_database(
                        db_path,
                        backup_dir,
                        search_query="database",
                    )
                    backup_seconds = time.perf_counter() - start
                    backup_durations.append(backup_seconds * 1000)

                    verify_start = time.perf_counter()
                    verified = backup.verify_database(
                        backup_result["backup"],
                        search_query="database",
                    )
                    verify_durations.append(
                        (time.perf_counter() - verify_start) * 1000
                    )
                    backup_sizes.append(backup_result["size_bytes"])

                    destination = restore_dir / f"restored-{index}.db"
                    restore_start = time.perf_counter()
                    restored = backup.restore_database(
                        backup_result["backup"],
                        destination,
                        active_db_path=db_path,
                        search_query="database",
                    )
                    restore_durations.append(
                        (time.perf_counter() - restore_start) * 1000
                    )
                    backup_details.append(
                        {
                            "backup_bytes": backup_result["size_bytes"],
                            "backup_permissions": backup_result["permissions"],
                            "backup_directory_permissions": backup_result[
                                "directory_permissions"
                            ],
                            "backup_memory_count": verified["memory_count"],
                            "restored_memory_count": restored[
                                "restored_summary"
                            ]["memory_count"],
                            "restored_fts_search_match_count": restored[
                                "restored_summary"
                            ]["search_match_count"],
                        }
                    )
                except Exception as error:
                    backup_errors += 1
                    backup_details.append(
                        {"error": f"{type(error).__name__}: {error}"}
                    )

            result["backup_restore"] = {
                "repetitions": backup_repetitions,
                "backup_duration": summarize(backup_durations, backup_errors),
                "verify_duration": summarize(verify_durations, backup_errors),
                "restore_duration": summarize(restore_durations, backup_errors),
                "backup_size_bytes": backup_sizes[0] if backup_sizes else None,
                "backup_size_median_bytes": (
                    sorted(backup_sizes)[len(backup_sizes) // 2]
                    if backup_sizes
                    else None
                ),
                "details": backup_details,
            }

    finally:
        temp_root.cleanup()

    return result


def format_ms(value) -> str:
    if value is None:
        return "n/a"
    return f"{value:.3f}"


def write_markdown_report(results: dict, path: Path) -> None:
    env = results["environment"]
    lines = []
    lines.append("# Agent Memory Benchmark Report")
    lines.append("")
    lines.append(
        "This report contains **measured synthetic benchmark results** generated "
        "by `benchmarks/run_benchmarks.py`. It is not a production workload "
        "profile. All benchmark databases are temporary SQLite databases; the "
        "real `memory.db` is never used as a benchmark dataset."
    )
    lines.append("")
    lines.append("## Environment")
    lines.append("")
    lines.append(f"- Timestamp (UTC): `{env['timestamp_utc']}`")
    lines.append(f"- Python: `{env['python_version']}`")
    lines.append(f"- SQLite: `{env['sqlite_version']}`")
    lines.append(f"- Platform: `{env['platform']}`")
    lines.append(f"- CPU: `{env['cpu_model']}` ({env['cpu_count']} logical CPUs)")
    lines.append(
        f"- Memory: `{env['memory_total_bytes']}` bytes"
        if env.get("memory_total_bytes") is not None
        else "- Memory: unknown"
    )
    lines.append(
        f"- Busy timeout: `{env['busy_timeout_ms']}` ms"
    )
    lines.append(
        f"- BM25 weights: title={env['bm25_weights']['title']}, "
        f"content={env['bm25_weights']['content']}, "
        f"tags={env['bm25_weights']['tags']}"
    )
    lines.append(f"- Benchmark seed base: `{results['config']['seed']}`")
    lines.append(f"- Query repeats per measurement: `{results['config']['repeats']}`")
    lines.append("")

    lines.append("## Dataset summary")
    lines.append("")
    lines.append(
        "| Dataset | Insertion seconds | Memories/sec | Single lookup mean (ms) | "
        "Active list mean (ms) | Baseline search mean (ms) | "
        "Prefix mean (ms) | Variants mean (ms) |"
    )
    lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|")
    for item in results["datasets"]:
        lines.append(
            f"| {item['dataset_size']} "
            f"| {item['insertion']['total_seconds']:.3f} "
            f"| {item['insertion']['memories_per_second']:.1f} "
            f"| {format_ms(item['retrieval']['single_lookup']['mean_ms'])} "
            f"| {format_ms(item['retrieval']['active_memory_list_limit_20']['mean_ms'])} "
            f"| {format_ms(item['query_expansion']['baseline']['aggregate']['mean_ms'])} "
            f"| {format_ms(item['query_expansion']['prefix_expansion']['aggregate']['mean_ms'])} "
            f"| {format_ms(item['query_expansion']['conservative_variants']['aggregate']['mean_ms'])} |"
        )
    lines.append("")

    for item in results["datasets"]:
        size = item["dataset_size"]
        lines.append(f"## Dataset size {size}")
        lines.append("")
        lines.append(
            f"Seed: `{item['seed']}`; final counts: "
            f"memories={item['storage']['counts_after_concurrency']['memories']}, "
            f"active={item['storage']['counts_after_concurrency']['active']}, "
            f"supersessions={item['storage']['counts_after_concurrency']['supersessions']}."
        )
        lines.append("")
        lines.append("### Insertion")
        lines.append("")
        lines.append(
            f"- Errors: {item['insertion']['error_count']}"
        )
        lines.append(
            f"- Supersession setup: {item['supersession_setup']['total_seconds']:.3f}s "
            f"for {item['supersession_setup']['count']} relationships "
            f"({item['supersession_setup']['error_count']} errors)"
        )
        lines.append("")
        lines.append("### Retrieval latency (ms)")
        lines.append("")
        lines.append("| Operation | Samples | Mean | p50 | p95 | p99 | Errors |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|")
        for name, stats in item["retrieval"].items():
            lines.append(
                f"| {name} | {stats['sample_count']} | {format_ms(stats['mean_ms'])} "
                f"| {format_ms(stats['median_ms'])} | {format_ms(stats['p95_ms'])} "
                f"| {format_ms(stats['p99_ms'])} | {stats['error_count']} |"
            )
        lines.append("")
        lines.append("### FTS5 query latency (baseline)")
        lines.append("")
        lines.append("| Query | Results | Mean ms | p50 ms | p95 ms | p99 ms | Errors |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|")
        for name, data in item["fts_queries"].items():
            stats = data["latency"]
            lines.append(
                f"| {name} | {data['result_count']} | {format_ms(stats['mean_ms'])} "
                f"| {format_ms(stats['median_ms'])} | {format_ms(stats['p95_ms'])} "
                f"| {format_ms(stats['p99_ms'])} | {stats['error_count']} |"
            )
        lines.append("")
        lines.append("### Query expansion overhead")
        lines.append("")
        lines.append("| Approach | Mean ms | p50 ms | p95 ms | p99 ms | Overhead mean % | Overhead median % | Errors |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
        for approach_name, data in item["query_expansion"].items():
            stats = data["aggregate"]
            lines.append(
                f"| {approach_name} | {format_ms(stats['mean_ms'])} "
                f"| {format_ms(stats['median_ms'])} | {format_ms(stats['p95_ms'])} "
                f"| {format_ms(stats['p99_ms'])} "
                f"| {stats.get('overhead_by_mean_percent') and f'{stats['overhead_by_mean_percent']:.2f}' or 'n/a'} "
                f"| {stats.get('overhead_by_median_percent') and f'{stats['overhead_by_median_percent']:.2f}' or 'n/a'} "
                f"| {stats['error_count']} |"
            )
        lines.append("")
        lines.append("### Concurrency")
        lines.append("")
        conc = item["concurrency"]
        readers = conc["simultaneous_readers"]
        mixed = conc["mixed_readers_writers"]
        lines.append(
            f"- Simultaneous readers: {readers['threads']} threads × "
            f"{readers['operations_per_thread']} ops = {readers['total_operations']} ops "
            f"in {readers['elapsed_seconds']:.3f}s "
            f"({readers['throughput_ops_per_second']:.1f} ops/s), "
            f"errors={readers['latency']['error_count']}, "
            f"mean={format_ms(readers['latency']['mean_ms'])}ms."
        )
        lines.append(
            f"- Mixed readers/writers: {mixed['reader_operations']} reads + "
            f"{mixed['writer_operations']} writes in {mixed['elapsed_seconds']:.3f}s "
            f"({mixed['throughput_ops_per_second']:.1f} ops/s), "
            f"errors={mixed['error_count']}, error_rate={mixed['error_rate']:.4f}, "
            f"reader mean={format_ms(mixed['reader_latency']['mean_ms'])}ms, "
            f"writer mean={format_ms(mixed['writer_latency']['mean_ms'])}ms."
        )
        short = conc["short_lock_wait"]
        lines.append(
            f"- Short lock contention: lock held {short['lock_hold_seconds']:.2f}s; "
            f"writer elapsed {short['writer_elapsed_seconds']:.3f}s; "
            f"succeeded={short['succeeded']}; error={short['error']}."
        )
        timeout = conc.get("busy_timeout_test")
        if timeout:
            lines.append(
                f"- Busy timeout test: configured={timeout['configured_busy_timeout_ms']}ms; "
                f"elapsed={timeout['elapsed_seconds']:.3f}s; "
                f"timed_out={timeout['timed_out']}; error={timeout['error']}."
            )
        lines.append("")
        lines.append("### Storage")
        lines.append("")
        storage = item["storage"]
        lines.append(
            f"- Before checkpoint: database={storage['before_checkpoint']['database_size_bytes']} bytes, "
            f"WAL={storage['before_checkpoint']['wal_size_bytes']} bytes."
        )
        lines.append(
            f"- Checkpoint (`TRUNCATE`) took {storage['checkpoint_seconds']:.4f}s; "
            f"after checkpoint database={storage['database_size_bytes']} bytes, "
            f"WAL={storage['wal_size_bytes']} bytes."
        )
        lines.append(
            f"- FTS5 index size: {storage['fts_index_bytes']} bytes "
            f"({storage['fts_index_percent_of_database']:.2f}% of database file); "
            f"text payload bytes={storage['text_payload_bytes']}."
        )
        lines.append("")
        lines.append("### Backup and restore")
        lines.append("")
        br = item["backup_restore"]
        lines.append(
            f"- Repetitions: {br['repetitions']}; backup size: {br['backup_size_bytes']} bytes"
        )
        for label, key in (
            ("Backup duration", "backup_duration"),
            ("Verification duration", "verify_duration"),
            ("Restore duration", "restore_duration"),
        ):
            stats = br[key]
            lines.append(
                f"- {label}: mean={format_ms(stats['mean_ms'])}ms, "
                f"p50={format_ms(stats['median_ms'])}ms, "
                f"p95={format_ms(stats['p95_ms'])}ms, "
                f"errors={stats['error_count']}."
            )
        lines.append("")

    lines.append("## Bottlenecks and interpretation")
    lines.append("")
    lines.append(
        "- Results are synthetic and measured on the environment above; they "
        "should not be treated as production workload guarantees."
    )
    lines.append(
        "- Insertion through the production `memory.create_memory()` API "
        "includes per-record connection open/close and commit overhead, which "
        "dominates bulk insertion time."
    )
    lines.append(
        "- Query expansion adds Python parsing/formatting plus a larger FTS5 "
        "expression; measured overhead is shown explicitly above and production "
        "retrieval was not changed."
    )
    lines.append(
        "- Backup and restore durations include the module's verification "
        "steps; durations scale with database size and FTS5 index size."
    )
    lines.append("")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run reproducible Agent Memory performance benchmarks."
    )
    parser.add_argument(
        "--sizes",
        type=int,
        nargs="+",
        default=[100, 1000, 10000],
        help="Synthetic dataset sizes to benchmark.",
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--repeats",
        type=int,
        default=50,
        help="Repeated measurements per query/operation.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(Path(__file__).resolve().parent / "results"),
        help="Directory for JSON results and Markdown report.",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Run a small smoke benchmark (100 memories, 5 repeats).",
    )
    parser.add_argument(
        "--skip-timeout-test",
        action="store_true",
        help="Skip the ~5 second busy-timeout expiration check.",
    )
    args = parser.parse_args()

    sizes = [100] if args.smoke else args.sizes
    repeats = 5 if args.smoke else args.repeats
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    results = {
        "config": {
            "sizes": sizes,
            "seed": args.seed,
            "repeats": repeats,
            "smoke": args.smoke,
        },
        "environment": environment_info(),
        "datasets": [],
    }

    for index, size in enumerate(sizes):
        print(f"Running benchmark dataset size={size}...", flush=True)
        include_timeout = (
            not args.skip_timeout_test
            and not args.smoke
            and index == 0
        )
        dataset_result = run_dataset(
            size,
            args.seed,
            repeats,
            include_timeout_test=include_timeout,
        )
        results["datasets"].append(dataset_result)
        print(
            f"  done: insertion={dataset_result['insertion']['total_seconds']:.3f}s, "
            f"baseline_mean={dataset_result['query_expansion']['baseline']['aggregate']['mean_ms']:.3f}ms",
            flush=True,
        )

    json_path = output_dir / "benchmark-results.json"
    json_path.write_text(
        json.dumps(results, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    report_path = output_dir / ".." / "REPORT.md" if not args.smoke else output_dir / "SMOKE-REPORT.md"
    report_path = report_path.resolve()
    write_markdown_report(results, report_path)
    print(f"Wrote {json_path}")
    print(f"Wrote {report_path}")


if __name__ == "__main__":
    main()
