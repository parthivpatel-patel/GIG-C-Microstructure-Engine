# Low-Latency C++ Core — Architecture & Measured Benchmarks

> **Scope notice**: All measurements below are **host-local software latencies** on deterministic **synthetic** L3 tick streams (`schema: gig.lowlatency.pipeline.v1`). They are **not** exchange tick-to-trade or colocated hardware measurements.

## Components (`gig::lowlatency`)

1. **Wait-free bounded SPSC ring (`include/gig/lowlatency/spsc_ring.hpp`)**
   - Power-of-two capacity (`[2, 2^30]`), 64-bit monotonic indices masked into pre-allocated slots.
   - Cache-line isolated producer/consumer cursors (`64 B` on x86-64, `128 B` on ARM64) with per-side cached opposite cursors so cross-core acquire loads occur only when the local cache indicates full/empty.
   - Zero locks, zero CAS loops, zero heap allocations after `create()`. Includes `pop_bulk(std::span<T>)` to amortize consumer release stores under burst load.
   - Verified race-free under ThreadSanitizer (`-fsanitize=thread`).

2. **Allocation-free log-linear latency histogram (`include/gig/lowlatency/latency_histogram.hpp`)**
   - Exact tracking for `[0, 256)` ns; power-of-two exponential buckets with `128` linear sub-buckets per octave (`<= 0.78%` worst-case relative quantization error across the full 64-bit range).
   - Nearest-rank percentiles clamped to the exact observed maximum so reported percentiles never understate the true sample quantile.

3. **Zero-copy sealed L3 tick store (`include/gig/lowlatency/tick_store.hpp`, `src/lowlatency/tick_store.cpp`)**
   - Fixed-width `48 B` packed `TickRecord` + `64 B` `TickFileHeader` (`GIGTICK1`, v1) sealed with record count, sequence bounds, and 64-bit FNV-1a digest.
   - POSIX `mmap(..., PROT_READ, MAP_PRIVATE)` reader exposes `std::span<const TickRecord>` directly over the mapped pages without copying, while re-validating header integrity, digest, sequence monotonicity, and record fields on open.

## Measured Reference Run (Ubuntu 24.04 VM, GCC 13.3 `-O3 -DNDEBUG`, 2 vCPUs)

Command:
```bash
./build/release/benchmarks/gig_pipeline_latency_benchmark --events 100000 --capacity 4096 --pace-ns 5000
```

| Metric | min | p50 | p90 | p99 | p99.9 | Notes |
|---|---:|---:|---:|---:|---:|---|
| `timer_overhead` (`steady_clock`) | 24 ns | 27 ns | 27 ns | 28 ns | 35 ns | Measurement floor (100k samples) |
| `book_apply` (single-thread `OrderBook::apply`) | 223 ns | 507 ns | 611 ns | 1,471 ns | 12,863 ns | Exact integer arithmetic + invariants |
| `spsc_hop` (2-thread pinned SPSC) | 121 ns | 219 ns | 1.36 ms* | 4.49 ms* | 7.57 ms* | *2-vCPU VM OS/hypervisor preemption tail |
| `tick_to_book` (mmap → SPSC → `OrderBook`) | 569 ns | 1,019 ns | 1.36 ms* | 4.49 ms* | 7.57 ms* | Byte-identical canonical state vs. oracle |

- **Saturated throughput**: `1,147,170 events/sec` across mmap → SPSC → `OrderBook::apply` (`pipeline_matches_oracle: true`, `31,664` resting orders).
- **Compact storage**: `100,000` L3 records = `4,800,064 B` (`48 B/record`), write `11.2 ms`, mmap open + full FNV-1a digest + structural validation `9.5 ms`.

> On bare-metal Linux with isolated cores (`isolcpus` / `nohz_full` / `rcu_nocbs`), the p90–p99.9 preemption tail collapses toward the sub-microsecond median. Always reproduce on your target hardware with `gig_pipeline_latency_benchmark`.
