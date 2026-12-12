// Tick-to-book latency benchmark for the low-latency core.
//
// Pipeline under test (all SYNTHETIC data, generated deterministically):
//   mmap'd TickStore --(zero-copy span)--> producer thread
//       --(SpscRing, wait-free)--> consumer thread --> OrderBook::apply
//
// Reported distributions (nanoseconds, nearest-rank percentiles from an
// allocation-free log-linear histogram with <=0.78% quantisation error):
//   timer_overhead     back-to-back steady_clock reads (measurement floor)
//   book_apply         single-thread OrderBook::apply per event
//   spsc_hop           producer stamp -> consumer pop, paced (unloaded) mode
//   tick_to_book       producer stamp -> book mutation complete, paced mode
// plus saturated throughput and storage write/open costs.
//
// Every run is correctness-gated: the pipelined book must be byte-identical to a
// sequential oracle, otherwise the benchmark exits non-zero and reports nothing.
// These are host-local software latencies, NOT exchange tick-to-trade numbers.
#include <atomic>
#include <charconv>
#include <chrono>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <thread>
#include <vector>
#if defined(__linux__)
#include <pthread.h>
#include <sched.h>
#endif
#include "fixtures/synthetic/tick_stream.hpp"
#include "gig/lowlatency/latency_histogram.hpp"
#include "gig/lowlatency/spsc_ring.hpp"
#include "gig/lowlatency/tick_store.hpp"

using namespace gig;
using namespace gig::lowlatency;
using gig::fixtures::take;
namespace fs = std::filesystem;
using BenchClock = std::chrono::steady_clock;

namespace {
std::int64_t now_ns() noexcept {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(BenchClock::now().time_since_epoch()).count();
}
std::uint64_t parse(std::string_view text, std::uint64_t lo, std::uint64_t hi, const char* name) {
    std::uint64_t v{};
    const auto r = std::from_chars(text.data(), text.data() + text.size(), v);
    if (r.ec != std::errc{} || r.ptr != text.data() + text.size() || v < lo || v > hi)
        throw std::invalid_argument(std::string("argument out of range: ") + name);
    return v;
}
void require(bool ok, const char* what) { if (!ok) throw std::runtime_error(what); }

bool pin_current_thread(unsigned cpu) noexcept {
#if defined(__linux__)
    if (std::thread::hardware_concurrency() < 2) return false;
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(cpu, &set);
    return pthread_setaffinity_np(pthread_self(), sizeof set, &set) == 0;
#else
    (void)cpu;
    return false;
#endif
}

std::string distribution(const LatencyHistogram& h) {
    std::ostringstream o;
    const auto p = [&](std::uint64_t n, std::uint64_t d) { return *h.percentile(n, d); };
    o << "{\"count\":" << h.count() << ",\"min\":" << *h.min() << ",\"p50\":" << p(1, 2) << ",\"p90\":" << p(9, 10)
      << ",\"p99\":" << p(99, 100) << ",\"p99_9\":" << p(999, 1000) << ",\"p99_99\":" << p(9999, 10000)
      << ",\"max\":" << *h.max() << ",\"mean\":" << *h.mean() << "}";
    return o.str();
}

struct Stamped { const TickRecord* record; std::int64_t stamp; };

struct PipelineResult { LatencyHistogram hop, tick_to_book; double seconds{}; bool pinned{}; std::string canonical; };

// pace_ns == 0 runs saturated (producer never waits); otherwise the producer
// spins until pace_ns has elapsed since its previous push (unloaded latency).
PipelineResult run_pipeline(std::span<const TickRecord> records, std::size_t capacity, std::uint64_t pace_ns, bool pin) {
    auto ring = SpscRing<Stamped>::create(capacity);
    require(ring != nullptr, "ring allocation");
    auto book = take(OrderBook::create(fixtures::rules(), fixtures::book_session()));
    PipelineResult out;
    std::atomic<bool> failed{false}, consumer_pinned{false};
    std::thread consumer([&] {
        if (pin) consumer_pinned = pin_current_thread(1);
        fixtures::TickEventShell shell;
        std::size_t applied = 0;
        Stamped m{};
        while (applied < records.size()) {
            if (!ring->try_pop(m)) { cpu_relax(); continue; }
            const auto popped = now_ns();
            if (book.apply(shell.load(*m.record))) failed = true;
            const auto done = now_ns();
            out.hop.record(static_cast<std::uint64_t>(popped - m.stamp));
            out.tick_to_book.record(static_cast<std::uint64_t>(done - m.stamp));
            ++applied;
        }
    });
    const bool producer_pinned = pin && pin_current_thread(0);
    const auto start = now_ns();
    auto last = start;
    for (const auto& r : records) {
        if (pace_ns != 0) { while (now_ns() - last < static_cast<std::int64_t>(pace_ns)) cpu_relax(); }
        last = now_ns();
        const Stamped m{&r, last};
        while (!ring->try_push(m)) cpu_relax();
    }
    consumer.join();
    out.seconds = static_cast<double>(now_ns() - start) / 1e9;
    require(!failed.load(), "pipeline rejected a tick");
    require(!book.check_invariants(), "pipeline book invariants");
    const auto c = take(book.canonical());
    out.canonical.assign(c.begin(), c.end());
    out.pinned = producer_pinned && consumer_pinned.load();
    return out;
}
} // namespace

int main(int argc, char** argv) {
    try {
        std::uint64_t events = 200'000, capacity = 4096, seed = 20261212, pace = 1000;
        std::string output;
        bool pin = true;
        for (int i = 1; i < argc; ++i) {
            const std::string_view a = argv[i];
            const auto value = [&]() -> std::string_view { require(i + 1 < argc, "missing argument value"); return argv[++i]; };
            if (a == "--events") events = parse(value(), 1'000, 50'000'000, "events");
            else if (a == "--capacity") capacity = parse(value(), 2, spsc_max_capacity, "capacity");
            else if (a == "--seed") seed = parse(value(), 1, UINT64_MAX, "seed");
            else if (a == "--pace-ns") pace = parse(value(), 0, 1'000'000, "pace-ns");
            else if (a == "--output") output = std::string(value());
            else if (a == "--no-pin") pin = false;
            else throw std::invalid_argument("unknown argument");
        }
        require(std::has_single_bit(capacity), "capacity must be a power of two");

        const auto dir = fs::temp_directory_path() / ("gig_pipeline_bench_" + std::to_string(now_ns()));
        fs::create_directories(dir);
        struct Cleanup { fs::path p; ~Cleanup() { std::error_code ec; fs::remove_all(p, ec); } } cleanup{dir};
        const auto ticks = fixtures::synthetic_l3_ticks(static_cast<std::size_t>(events), seed);

        // Storage: validated buffered write, then mmap open with full digest + record verification.
        const auto path = dir / "ticks.gig";
        const auto w0 = now_ns();
        {
            auto writer = take(TickStoreWriter::create(path, 1));
            for (const auto& r : ticks) require(!writer.append(r), "store append");
            require(!writer.finish(), "store seal");
        }
        const auto w1 = now_ns();
        auto store = take(TickStore::open(path));
        const auto w2 = now_ns();
        const auto bytes = fs::file_size(path);
        require(store.records().size() == ticks.size(), "store count");

        // Measurement floor.
        LatencyHistogram timer;
        for (int i = 0; i < 100'000; ++i) { const auto a = now_ns(); const auto b = now_ns(); timer.record(static_cast<std::uint64_t>(b - a)); }

        // Sequential oracle + single-thread apply latency.
        LatencyHistogram apply;
        auto oracle = take(OrderBook::create(fixtures::rules(), fixtures::book_session()));
        {
            fixtures::TickEventShell shell;
            for (const auto& r : store.records()) {
                const auto& ev = shell.load(r);
                const auto a = now_ns();
                const auto e = oracle.apply(ev);
                const auto b = now_ns();
                require(!e, "oracle rejected tick");
                apply.record(static_cast<std::uint64_t>(b - a));
            }
        }
        require(!oracle.check_invariants(), "oracle invariants");
        const auto oc = take(oracle.canonical());
        const std::string oracle_canonical(oc.begin(), oc.end());

        const auto paced = run_pipeline(store.records(), static_cast<std::size_t>(capacity), pace, pin);
        require(paced.canonical == oracle_canonical, "paced pipeline diverged from sequential oracle");
        const auto saturated = run_pipeline(store.records(), static_cast<std::size_t>(capacity), 0, pin);
        require(saturated.canonical == oracle_canonical, "saturated pipeline diverged from sequential oracle");

        std::ostringstream json;
        json << "{\"schema\":\"gig.lowlatency.pipeline.v1\",\"data\":\"synthetic\","
             << "\"scope\":\"host-local software latency; not exchange tick-to-trade\","
             << "\"environment\":{\"compiler\":\"" <<
#if defined(__clang__)
                "clang " << __clang_major__ << '.' << __clang_minor__
#elif defined(__GNUC__)
                "gcc " << __GNUC__ << '.' << __GNUC_MINOR__
#else
                "unknown"
#endif
             << "\",\"optimized\":" <<
#if defined(NDEBUG)
                "true"
#else
                "false"
#endif
             << ",\"hardware_threads\":" << std::thread::hardware_concurrency()
             << ",\"cache_line_bytes\":" << cache_line_bytes << ",\"threads_pinned\":" << (paced.pinned ? "true" : "false") << "},"
             << "\"config\":{\"events\":" << events << ",\"ring_capacity\":" << capacity << ",\"seed\":" << seed << ",\"pace_ns\":" << pace
             << ",\"record_bytes\":" << sizeof(TickRecord) << "},"
             << "\"correctness\":{\"pipeline_matches_oracle\":true,\"orders_resting\":" << oracle.order_count() << "},"
             << "\"storage\":{\"bytes\":" << bytes << ",\"write_seconds\":" << static_cast<double>(w1 - w0) / 1e9
             << ",\"open_verify_seconds\":" << static_cast<double>(w2 - w1) / 1e9 << ",\"memory_mapped\":" << (store.memory_mapped() ? "true" : "false") << "},"
             << "\"latency_ns\":{\"timer_overhead\":" << distribution(timer) << ",\"book_apply\":" << distribution(apply)
             << ",\"spsc_hop\":" << distribution(paced.hop) << ",\"tick_to_book\":" << distribution(paced.tick_to_book) << "},"
             << "\"throughput\":{\"saturated_events_per_second\":" << static_cast<double>(events) / saturated.seconds
             << ",\"saturated_tick_to_book_p99_ns\":" << *saturated.tick_to_book.percentile(99, 100) << "}}";
        if (!output.empty()) {
            std::ofstream f(output, std::ios::trunc);
            require(bool(f << json.str() << '\n'), "write output");
        }
        std::cout << json.str() << '\n';
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
