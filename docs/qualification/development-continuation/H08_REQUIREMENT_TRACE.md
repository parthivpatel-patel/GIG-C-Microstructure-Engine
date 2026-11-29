# Recovered H08 master specification

The owner supplied the October 21, 2026 combined directive as a 19,062-byte attachment. Its SHA-256 is `449fec2f08d54bd957ba36645a069a0b4019e851f8681e02a21c1d8c3ceb7111`, matching the owner's supplied digest. Its repository, original development branch, standalone boundary, phase structure and source content agree with the H08 description and recorded secondary sources.

The historical catalog from audit commit `67ad42d08daf45d8c523c733587cdbd88852b81d` hashes to `bd7a75e9f9f08ee73c057af24ee7fd39d1ce03dc56fa7982c7312b0a5fe1d3d7`, matching the [Sprint 1 receipt](../../remediation/sprint-1/evidence/requirements-recovery.json). The H08 catalog entry has no original digest or byte count. This establishes the recovered owner-supplied text as the authority for this mapping. Historical bit-for-bit identity remains unproved. The opening read-only review and original design-only instruction describe the initial assignment. The current owner explicitly authorized continuation.

## Original sections

The locations below point to current implementation and retained acceptance evidence. Results recorded in earlier reports apply to the candidates identified in those reports.

| H08 section and obligation | Implementation, checks and evidence | Remaining acceptance |
| --- | --- | --- |
| 1. C++20; RAII and explicit ownership; const and strong types; deterministic operations; checked arithmetic; bounded memory and measured optimization; avoid unjustified concurrency | `CMakeLists.txt`, `include/gig/core`, `include/gig/memory`, `src/book/order_book.cpp`; `tests/test_types.cpp`, `tests/test_numeric.cpp`, `tests/test_book.cpp`; [contracts](../../decisions/0001-approved-contracts.md), [profiling](../../PHASE_7_REPORT.md). | Compiler and sanitizer evidence is configuration-specific. |
| 2. Typed order add/cancel/replace, trade, quote, book reset, snapshot and session data; instrument, venue, sequence, event and receive time, ID, side, price, quantity and provenance; reject ambiguity and malformed or excessive values | `include/gig/market_event.hpp`, `include/gig/events`, `src/events/validation.cpp`; `tests/test_events.cpp`, `tests/test_numeric.cpp`; [event contracts](../../PHASE_1_CONTRACTS.md), [market model](../../MARKET_MODEL.md). | Venue adapters retain their narrower contracts. |
| 3. Bid/ask levels, FIFO, order IDs, add/cancel/replace/partial/full fills, marketability/trades, time and sequence, replay, top/depth, spread/midpoint/microprice/imbalance and bounded snapshots | `src/book/order_book.cpp`, `src/replay/replay.cpp`, `src/simulation/simulator.cpp`, `src/analytics/book_metrics.cpp`; `tests/test_book.cpp`, `tests/test_replay.cpp`, `tests/test_book_metrics.cpp`, `tests/test_simulation.cpp`; [book scope](../../PHASE_2_BOOK.md), [matching and replay evidence](../../PHASE_2_REPORT.md). | Marketability is simulation-policy dependent. Observed L3 completeness still requires source evidence. |
| 4. Spread, midpoint, microprice, depth/order-book imbalance, OFI, conditional trade side, effective/realized spread, impact/Kyle, VPIN, trade/quote/cancel intensity, liquidity, volatility and adverse selection; definitions, units, timestamps, sampling, limits and unknown states | `src/analytics/book_metrics.cpp`, `src/analytics/flow_metrics.cpp`, `terminal/l2_research.py` and `terminal/stocks/historical_research.py`; `tests/test_book_metrics.cpp`, `tests/test_flow_metrics.cpp`; [metrics](../../MICROSTRUCTURE_METRICS.md), [analytics evidence](../../PHASE_3_REPORT.md), [flow evidence](../../PHASE_4_REPORT.md), [research methodology](../../CONTINUOUS_RESEARCH_METHODOLOGY.md). | Empirical fitness and independent observed validation remain open. Preserve conditional metric definitions. |
| 5. FIFO queue position and partial fills, fill probability, order/ack/cancel latency, stale risk, maker/taker behavior, crossing, slippage, impact and participation; simulated/observed separation | `src/simulation/simulator.cpp`, `src/execution/execution.cpp`; `tests/test_simulation.cpp`, `tests/test_execution.cpp`; [simulation contracts](../../PHASE_5_CONTRACTS.md), [simulation report](../../PHASE_5_REPORT.md). | Fill probability, latency and risk are model outputs. Independent observed calibration remains open. |
| 6. Offline TWAP, VWAP, POV, implementation shortfall, passive/aggressive scheduling, liquidity awareness and adaptive experiments; no live trading | `src/execution/execution.cpp`, `src/simulation/simulator.cpp`; `tests/test_execution.cpp`, `tests/test_simulation.cpp`; [execution contracts](../../PHASE_6_CONTRACTS.md), [execution evidence](../../PHASE_6_REPORT.md). | Policy-specific research evidence. No broker execution claim. |
| 7. Exact ticks/units, minimum/maximum, overflow, signedness, boundaries, timestamp precision, conservation, malformed values and floating-point stability where used | `include/gig/core`, `src/events/validation.cpp`, `src/book/order_book.cpp`; `tests/test_numeric.cpp`, `tests/test_events.cpp`, `tests/test_book.cpp`, `tests/test_flow_metrics.cpp`; [numeric and validation evidence](../../VALIDATION.md). | Numeric checks apply to the documented native and provider profiles. |
| 8. Measure events/orders/analytics/snapshots, memory/allocations and latency percentiles/worst; record CPU, architecture, OS, compiler/version/flags, build type, commit, workload, samples, warmup, repetitions and threads | `benchmarks/`, `scripts/check_itch_benchmark.py`, `tests/test_benchmark_metadata.py`; [methodology](../../BENCHMARK_METHODOLOGY.md), [baseline evidence](../../PHASE_2_BENCHMARKS.md), [optimization evidence](../../PHASE_7_REPORT.md). | Workload and machine specific. Current-head performance and any missing per-workload metadata require current receipts. |
| 9. Unit, invariant, replay, property/adversarial, numerical oracle, integration, benchmark and platform checks; ASan/UBSan and TSan where relevant; FIFO, conservation, chronology, valid depth, consistent snapshots and no unexplained crossing/overflow | `tests/`, `CMakePresets.json`, `.github/workflows/`; [validation index](../../VALIDATION.md), [independent book comparison](../../ORDER_BOOK_DIFFERENTIAL_VALIDATION.md). | Genuine native ARM64 and applicable current-candidate platform qualification remain separate. |
| 10. Python bindings with exact time, values, IDs, ordering and provenance; versioned consumer interface; standalone build | `python/gig_microstructure`, `schemas/`, `pyproject.toml`; `tests/test_python.py`, `tests/test_export_contracts.py`; [consumer contract](../../GIG_INTEGRATION.md), [interface evidence](../../PHASE_8_REPORT.md). | No sibling repository build dependency. |
| 11. CMake, x86_64 first then Linux ARM64, preferably Ubuntu 24.04; justified dependencies and no unjustified distributed/GPU infrastructure | `CMakeLists.txt`, `CMakePresets.json`, `THIRD_PARTY_NOTICES.md`, `.github/workflows/`; [x86 and portability](../../PHASE9_ARM64_PORTABILITY.md), [ARM64 evidence](../../NATIVE_ARM64_QUALIFICATION_EVIDENCE.json). | Historical ARM64 evidence identifies its own candidate. Current-head native ARM64 remains external. |
| 12. Deterministic fixtures and lawful public data, provenance and synthetic/real/reconstructed/broker/exchange/SIP separation; no restricted scraping or redistribution | `src/itch`, `src/lobster`, `terminal/providers`, `terminal/stocks`; `tests/test_observed_readiness.py`, `tests/test_lobster_workflow.py`; [provenance](../../DATASET_PROVENANCE_REQUIREMENTS.md), [retention](../../MARKET_DATA_RETENTION_AND_LICENSING.md). | Full observed Nasdaq and vendor qualification depend on appropriate source rights and evidence. |
| 13. README, architecture, market model, metrics, benchmark methodology, validation, integration and limitations; explain alternatives and decisions | `README.md` and the seven named `docs/` files are present; [design decisions](../../decisions/0001-approved-contracts.md), [interview guide](../../INTERVIEW_GUIDE.md). | Keep candidate-specific claims tied to receipts. |
| 14. No secrets/restricted data in Git, live orders or trading authority; explicit network and safe decoding | `terminal/verification/artifacts.py`, `terminal/providers/supervisor.py`, `terminal/stocks/sec_config.py`, `.gitignore`; `tests/test_export_failure_boundaries.py`, `terminal/stocks/test_python_json_ingress.py`; [limits and controls](../../SECURITY_RESIDUAL_RISKS.md). | This original offline mandate supplies no trading or provider authorization. Later separately scoped capabilities remain governed by their own gates. |
| 15. Distinguish implementation, test, numerical verification, benchmarks and production evidence; never fabricate markets, fills, metrics or outcomes | `schemas/`, `terminal/stocks/observation_store.py`, `src/simulation/simulator.cpp`; `tests/test_validation_evidence.py`, `tests/test_observed_readiness.py`; [validation](../../VALIDATION.md), [limits](../../LIMITATIONS.md). | Observed and external acceptance require their own receipts. |
| 16. Test, review, commit, push and verify each coherent checkpoint; use development branch and preserve history; exclude secrets, data and build outputs | `.gitignore`, `.github/workflows/`, `tests/test_sdist_patterns.py`; [Phase 0B baseline](../../PHASE_0B_REPORT.md), [reproducibility](../../REPRODUCIBILITY.md). | Verify each new remote SHA. |
| 17. Phases 0–9, with correctness/dependencies ahead of labels | Phase evidence and original deliverable pointers below. | Phase 9 platform, reproducibility and release claims are candidate-specific. |

## Phases and first-task deliverables

| Phase | Implementation and acceptance record |
| --- | --- |
| 0 | Repository, layout, contracts, build, CI and benchmark scaffold. `165c503` through `bd949b7`; [Phase 0B](../../PHASE_0B_REPORT.md). |
| 1 | Numeric types and event validation. [Phase 1](../../PHASE_1_REPORT.md). |
| 2 | Book, invariants, journal and deterministic replay. [Phase 2](../../PHASE_2_REPORT.md). |
| 3 | Book-state and microstructure analytics. [Phase 3](../../PHASE_3_REPORT.md). |
| 4 | Trade/quote classification and order flow. [Phase 4](../../PHASE_4_REPORT.md). |
| 5 | Queue, latency and execution simulation. [Phase 5](../../PHASE_5_REPORT.md). |
| 6 | Scheduling, transaction costs and impact. [Phase 6](../../PHASE_6_REPORT.md). |
| 7 | Profiling and measured optimization. [Phase 7](../../PHASE_7_REPORT.md). |
| 8 | Python bindings and versioned standalone consumer boundary. [Phase 8](../../PHASE_8_REPORT.md). |
| 9 | Portability, reproducibility, documentation and release evidence. [Phase 9](../../PHASE_9_REPORT.md). Current-head external evidence remains pending. |

The fourteen initial deliverables map in order to (1) project objective in `README.md`; (2) architecture and (3) repository layout in [Architecture](../../ARCHITECTURE.md); (4) core contracts in [Phase 1](../../PHASE_1_CONTRACTS.md); (5) LOB and (6) invariants in [Phase 2 book design](../../PHASE_2_BOOK.md); (7) [validation strategy](../../VALIDATION.md); (8) [benchmark methodology](../../BENCHMARK_METHODOLOGY.md); (9) dependencies and rationale in `THIRD_PARTY_NOTICES.md` and [security and dependencies](../../SECURITY_AND_DEPENDENCIES.md); (10) [standalone GIG interface](../../GIG_INTEGRATION.md); (11) checkpoint practice in [Phase 0B](../../PHASE_0B_REPORT.md) and section 16 above; (12) [technical limits](../../LIMITATIONS.md); (13) phase plan in the original and records above; (14) acceptance in the phase reports and [completion traceability](../../completion/DEVELOPMENT_SCOPE_TRACEABILITY.json). The evidence here maps the deliverables to existing artifacts. It does not assert recovery of the exact original Phase 0 response.

## A18 and A19 disposition

A18's missing H08 scope is now traceable to the supplied original authority. This resolves that provenance gap. A18's wider historical coverage claim still depends on the original directives and acceptance evidence for any remaining unknowns.

H02 is catalogued as the 46,796-byte Unified Original Terminal Directive, SHA-256 `f49e62241e0c24c3ed3067dff6d274a4ba940307f15394b7b134e6dcf57f6bd4`. The [Sprint 1 contract](../../remediation/sprint-1/CONCENTRATION_RESEARCH_CONTRACT.md) retains the A19/QUANT-13 wording “Liquidity concentration” at H02 §16 lines 542–553 and §26C. H08 lists liquidity measures generally and gives no concentration estimator. The original H02 bytes were absent from the catalogued path and no available attachment matched its digest. A19 retains the documented supplied-depth HHI as a research proposal. Historical approval still requires the formula, population, depth, side aggregation, normalization, units and independent oracle.

### Remaining A18 evidence and decisions

Record each outstanding obligation as an explicit gap, with its original
authority and the smallest receipt that can close it. H08 section numbers and
phase names above remain the principal source for the recovered scope.

| Scope | Next A18 acceptance evidence |
| --- | --- |
| §§1–3, 7, 9 and phases 1–2 | Current source SHA, supported host/configuration, compiler, run results and frozen fixture identities linked to the native replay, invariants, numeric bounds and recovery rows. Retain unsupported native formats and real-data reconstruction as separate scope. |
| §§4–6 and phases 3–6 | Bind each metric/model to its applicable definition and test vectors. Record exact math and authored behavior separately from observed calibration, model fitness and trading results. A19 has a separate prospective decision. |
| §8 and phase 7 | For each performance claim retain exact workload, units, sample size, host, compiler, flags, build, warmup, repetition, threads and SHA. Attach current benchmark/correctness results only to the workloads actually measured. |
| §§10–11 and phases 8–9 | Verify standalone versioned integration and built artifacts on supported hosts. Retain genuine current-candidate ARM64 receipts before marking native ARM64 accepted. No sibling repository changes are required. |
| §§12, 14–16 | Record source ownership, approval scope, identities and verified limits for observed files, feeds and any deployment. Include the actual source/build verification and push receipt. Separate configuration-gate tests from authorized provider or deployment evidence. |
| §§13, 17 and Phase 0 | The initial design artifacts are mapped above. Any assertion about the exact original Phase 0 response still needs that response or a contemporaneous acceptance record. |

The retained original acceptance language requires source, code, tests and
acceptance mapping per mandatory requirement, with unknowns explicitly
resolved. For requirements whose authority predates or extends beyond H08,
retain the archived audit rows and distinguish the missing original directive
or decision from gaps in current code. Link a recovered source, or record
specific prospective owner-approved coverage while keeping the historical
unknown visible. [Original acceptance language](ORIGINAL_ACCEPTANCE_AUTHORITY.md)
· [December execution path](DEC14_CRITICAL_PATH.md)
