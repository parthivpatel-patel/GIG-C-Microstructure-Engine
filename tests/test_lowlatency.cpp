#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <random>
#include <thread>
#include <vector>
#include "fixtures/synthetic/tick_stream.hpp"
#include "gig/lowlatency/latency_histogram.hpp"
#include "gig/lowlatency/spsc_ring.hpp"
#include "gig/lowlatency/tick_store.hpp"

using namespace gig;
using namespace gig::lowlatency;
using gig::fixtures::take;
namespace fs = std::filesystem;

namespace {
std::size_t checks = 0;
void check(bool ok, const char* what) {
    ++checks;
    if (!ok) throw std::runtime_error(std::string("lowlatency assertion #") + std::to_string(checks) + ": " + what);
}

#if defined(__has_feature)
#if __has_feature(thread_sanitizer) || __has_feature(address_sanitizer)
constexpr bool instrumented = true;
#else
constexpr bool instrumented = false;
#endif
#elif defined(__SANITIZE_THREAD__) || defined(__SANITIZE_ADDRESS__)
constexpr bool instrumented = true;
#else
constexpr bool instrumented = false;
#endif

struct TempDir {
    fs::path path;
    explicit TempDir(std::string_view tag) {
        const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
        path = fs::temp_directory_path() / ("gig_lowlatency_" + std::string(tag) + "_" + std::to_string(stamp));
        fs::create_directories(path);
    }
    ~TempDir() { std::error_code ec; fs::remove_all(path, ec); }
};

// ------------------------------------------------------------------ SPSC
void spsc_contract() {
    check(SpscRing<int>::create(0) == nullptr, "zero capacity rejected");
    check(SpscRing<int>::create(1) == nullptr, "capacity one rejected");
    check(SpscRing<int>::create(3) == nullptr, "non power of two rejected");
    check(SpscRing<int>::create(spsc_max_capacity * 2) == nullptr, "oversized rejected");
    auto ring = SpscRing<int>::create(4);
    check(ring && ring->capacity() == 4, "capacity four");
    int out = -1;
    check(!ring->try_pop(out) && out == -1, "empty pop fails without writing");
    for (int i = 0; i < 4; ++i) check(ring->try_push(i), "push within capacity");
    check(!ring->try_push(99), "full push fails");
    check(ring->size_approx() == 4, "full occupancy");
    for (int i = 0; i < 4; ++i) check(ring->try_pop(out) && out == i, "FIFO order");
    check(!ring->try_pop(out), "drained");
    // Many wrap-arounds keep FIFO order and never lose or duplicate elements.
    int produced = 0, consumed = 0;
    for (int round = 0; round < 1000; ++round) {
        const int burst = 1 + round % 4;
        for (int k = 0; k < burst; ++k) check(ring->try_push(produced++), "wrap push");
        for (int k = 0; k < burst; ++k) check(ring->try_pop(out) && out == consumed++, "wrap pop");
    }
    std::array<int, 3> bulk{};
    for (int i = 0; i < 4; ++i) check(ring->try_push(100 + i), "bulk seed");
    check(ring->pop_bulk(bulk) == 3 && bulk[0] == 100 && bulk[2] == 102, "bulk drains up to span size");
    check(ring->pop_bulk(bulk) == 1 && bulk[0] == 103, "bulk drains remainder");
    check(ring->pop_bulk(bulk) == 0, "bulk empty");
}

struct Message { std::uint64_t sequence; std::uint64_t payload; };

void spsc_concurrent() {
    const std::uint64_t total = instrumented ? 200'000 : 2'000'000;
    for (const bool bulk : {false, true}) {
        auto ring = SpscRing<Message>::create(1024);
        check(ring != nullptr, "ring");
        std::atomic<bool> ok{true};
        std::uint64_t received = 0, digest = 0;
        std::thread consumer([&] {
            std::uint64_t expected = 0;
            std::array<Message, 64> batch{};
            while (expected < total) {
                std::size_t n = 0;
                if (bulk) n = ring->pop_bulk(batch);
                else if (ring->try_pop(batch[0])) n = 1;
                if (n == 0) { cpu_relax(); continue; }
                for (std::size_t i = 0; i < n; ++i) {
                    if (batch[i].sequence != expected || batch[i].payload != expected * 0x9e3779b97f4a7c15ULL) ok = false;
                    digest ^= batch[i].payload;
                    ++expected;
                }
            }
            received = expected;
        });
        std::uint64_t sent_digest = 0;
        for (std::uint64_t i = 0; i < total; ++i) {
            const Message m{i, i * 0x9e3779b97f4a7c15ULL};
            while (!ring->try_push(m)) cpu_relax();
            sent_digest ^= m.payload;
        }
        consumer.join();
        check(ok.load(), "concurrent strict FIFO with no loss or duplication");
        check(received == total && digest == sent_digest, "concurrent totals and digest");
        check(ring->size_approx() == 0, "concurrent drained");
    }
}

// ------------------------------------------------------------- histogram
std::uint64_t nearest_rank(std::vector<std::uint64_t> sorted, std::uint64_t num, std::uint64_t den) {
    const auto n = sorted.size();
    const auto rank = (n * num + den - 1) / den;
    return sorted[static_cast<std::size_t>(rank - 1)];
}

void histogram() {
    LatencyHistogram empty;
    check(!empty.percentile(1, 2) && !empty.min() && !empty.max() && !empty.mean(), "empty histogram reports nothing");
    LatencyHistogram h;
    for (std::uint64_t v = 0; v < LatencyHistogram::exact_limit; ++v) h.record(v);
    check(h.percentile(1, 2) == 127 && h.percentile(1, 1) == 255 && h.min() == 0u, "exact region is exact");
    check(!h.percentile(0, 1) && !h.percentile(2, 1) && !h.percentile(1, 0), "invalid quantiles rejected");
    // Bucket geometry: every value lies inside its bucket and buckets tile the range.
    std::mt19937_64 rng(42);
    for (int i = 0; i < 200000; ++i) {
        const auto v = rng() >> (rng() % 64);
        const auto idx = LatencyHistogram::index_of(v);
        check(idx < LatencyHistogram::bucket_count, "index in range");
        check(LatencyHistogram::lowest_equivalent(idx) <= v && v <= LatencyHistogram::highest_equivalent(idx), "value inside bucket");
    }
    for (std::size_t i = 1; i < LatencyHistogram::bucket_count; ++i)
        check(LatencyHistogram::lowest_equivalent(i) == LatencyHistogram::highest_equivalent(i - 1) + 1, "buckets are contiguous");
    // Percentiles versus an exact nearest-rank oracle on heavy-tailed data.
    LatencyHistogram a, b;
    std::vector<std::uint64_t> values;
    std::lognormal_distribution<double> latency(6.0, 1.2);
    for (int i = 0; i < 100000; ++i) {
        const auto v = static_cast<std::uint64_t>(latency(rng)) + 1;
        values.push_back(v);
        (i % 2 == 0 ? a : b).record(v);
    }
    a.merge(b);
    std::sort(values.begin(), values.end());
    check(a.count() == values.size() && a.min() == values.front() && a.max() == values.back(), "merged exact extrema");
    const std::array<std::pair<std::uint64_t, std::uint64_t>, 6> quantiles{{{1, 2}, {9, 10}, {99, 100}, {999, 1000}, {9999, 10000}, {1, 1}}};
    for (const auto& [num, den] : quantiles) {
        const auto truth = nearest_rank(values, num, den);
        const auto reported = *a.percentile(num, den);
        check(reported >= truth, "percentile never understates");
        check((reported - truth) * LatencyHistogram::relative_error_denominator <= truth, "percentile within relative error bound");
    }
    a.reset();
    check(a.count() == 0 && !a.percentile(1, 2), "reset clears");
}

// ------------------------------------------------------------- tick store
TickRecord add_record(std::uint64_t seq, std::int64_t t) {
    TickRecord r{};
    r.event_ns = t; r.sequence = seq; r.order_id = seq; r.price_ticks = 100; r.quantity = 5;
    r.kind = TickKind::add; r.side = TickSide::buy;
    return r;
}

std::vector<char> slurp(const fs::path& p) {
    std::ifstream in(p, std::ios::binary);
    return {std::istreambuf_iterator<char>(in), {}};
}
void spit(const fs::path& p, const std::vector<char>& bytes) {
    std::ofstream out(p, std::ios::binary | std::ios::trunc);
    out.write(bytes.data(), static_cast<std::streamsize>(bytes.size()));
}

void tick_store_roundtrip() {
    TempDir dir("roundtrip");
    const auto ticks = fixtures::synthetic_l3_ticks(5000, 7);
    const auto path = dir.path / "ticks.gig";
    {
        auto writer = take(TickStoreWriter::create(path, 42));
        for (const auto& r : ticks) check(!writer.append(r), "append valid tick");
        check(writer.count() == ticks.size(), "writer count");
        check(!writer.finish() && !writer.finish(), "finish is idempotent");
        check(bool(writer.append(add_record(999999, ticks.back().event_ns + 1))), "sealed writer refuses appends");
    }
    check(fs::file_size(path) == sizeof(TickFileHeader) + ticks.size() * sizeof(TickRecord), "compact on-disk size");
    auto store = take(TickStore::open(path));
    check(store.records().size() == ticks.size(), "record count");
    check(std::memcmp(store.records().data(), ticks.data(), ticks.size() * sizeof(TickRecord)) == 0, "byte-identical records");
    check(store.header().instrument_id == 42 && store.header().first_sequence == 1 && store.header().last_sequence == ticks.size(), "header fields");
#if defined(__unix__) || defined(__APPLE__)
    check(store.memory_mapped(), "POSIX reader is zero-copy mmap");
#endif
    // Empty sealed file is valid.
    const auto empty = dir.path / "empty.gig";
    { auto w = take(TickStoreWriter::create(empty, 1)); check(!w.finish(), "seal empty"); }
    check(take(TickStore::open(empty)).records().empty(), "empty store");
    // Moving a store keeps the zero-copy view valid.
    auto moved = std::move(store);
    check(moved.records().size() == ticks.size() && moved.records().back().sequence == ticks.back().sequence, "moved view valid");
}

void tick_store_rejects() {
    TempDir dir("rejects");
    check(!TickStoreWriter::create(dir.path / "x.gig", 0), "zero instrument rejected");
    const auto path = dir.path / "w.gig";
    auto writer = take(TickStoreWriter::create(path, 9));
    check(!writer.append(add_record(10, 100)), "first record");
    check(writer.append(add_record(10, 100)).code == ErrorCode::sequence_duplicate, "duplicate sequence");
    check(writer.append(add_record(9, 100)).code == ErrorCode::sequence_regression, "sequence regression");
    check(writer.append(add_record(11, 99)).code == ErrorCode::ordering_error, "time regression");
    auto bad = add_record(11, 100); bad.kind = static_cast<TickKind>(9);
    check(writer.append(bad).code == ErrorCode::invalid_enum, "bad kind");
    bad = add_record(11, 100); bad.side = static_cast<TickSide>(0);
    check(writer.append(bad).code == ErrorCode::invalid_enum, "bad side");
    bad = add_record(11, 100); bad.reserved[3] = 1;
    check(writer.append(bad).code == ErrorCode::malformed, "reserved bytes");
    bad = add_record(11, 100); bad.quantity = 0;
    check(writer.append(bad).code == ErrorCode::invalid_range, "zero quantity");
    bad = add_record(11, 100); bad.kind = TickKind::trade;
    check(writer.append(bad).code == ErrorCode::inconsistent_metadata, "trade print with order id");
    bad = add_record(11, 100); bad.price_ticks = 0;
    check(writer.append(bad).code == ErrorCode::invalid_range, "nonpositive add price");
    check(!writer.append(add_record(11, 100)), "writer remains usable after rejections");
    check(!writer.finish(), "seal");
    const auto good = slurp(path);

    const auto expect_reject = [&](std::vector<char> bytes, ErrorCode code, const char* what, TickStore::OpenOptions opts = {}) {
        const auto p = dir.path / "mutated.gig";
        spit(p, bytes);
        const auto r = TickStore::open(p, opts);
        check(!r && r.error.code == code, what);
    };
    auto mutated = good; mutated[0] = 'X';
    expect_reject(mutated, ErrorCode::malformed, "bad magic");
    mutated = good; mutated[8] = 2;
    expect_reject(mutated, ErrorCode::unsupported, "unknown version");
    mutated = good; mutated.resize(mutated.size() - 1);
    expect_reject(mutated, ErrorCode::malformed, "truncated record");
    mutated = good; mutated.resize(10);
    expect_reject(mutated, ErrorCode::malformed, "truncated header");
    mutated = good; mutated[sizeof(TickFileHeader) + 32] ^= 0x01; // flip a quantity bit
    expect_reject(mutated, ErrorCode::identity_mismatch, "digest detects corruption");
    mutated = good; mutated[sizeof(TickFileHeader) + 40] = 7; // invalid kind, digest skipped
    expect_reject(mutated, ErrorCode::invalid_enum, "record validation without digest", {false, true});
    mutated = good; mutated[56] = 0; // clear sealed flag
    expect_reject(mutated, ErrorCode::inconsistent_state, "unsealed file rejected");
    check(!TickStore::open(dir.path / "missing.gig"), "missing file rejected");
    // A writer destroyed without finish leaves an unsealed, rejected file.
    const auto abandoned = dir.path / "abandoned.gig";
    { auto w = take(TickStoreWriter::create(abandoned, 3)); check(!w.append(add_record(1, 1)), "abandoned append"); }
    check(TickStore::open(abandoned).error.code == ErrorCode::inconsistent_state, "abandoned writer never yields a valid store");
}

// ------------------------------------------------------- pipeline integrity
void pipeline() {
    TempDir dir("pipeline");
    const std::size_t count = instrumented ? 20'000 : 100'000;
    const auto ticks = fixtures::synthetic_l3_ticks(count, 11);
    const auto path = dir.path / "pipeline.gig";
    {
        auto writer = take(TickStoreWriter::create(path, 1));
        for (const auto& r : ticks) check(!writer.append(r), "append");
        check(!writer.finish(), "seal");
    }
    auto store = take(TickStore::open(path));
    // Sequential oracle.
    auto oracle = take(OrderBook::create(fixtures::rules(), fixtures::book_session()));
    fixtures::TickEventShell shell;
    for (const auto& r : store.records()) fixtures::must(oracle.apply(shell.load(r)));
    // Two-thread pipeline: mmap reader -> SPSC -> book thread.
    auto ring = SpscRing<const TickRecord*>::create(4096);
    auto book = take(OrderBook::create(fixtures::rules(), fixtures::book_session()));
    std::atomic<bool> failed{false};
    std::thread consumer([&] {
        fixtures::TickEventShell local;
        std::size_t applied = 0;
        const TickRecord* record = nullptr;
        while (applied < count) {
            if (!ring->try_pop(record)) { cpu_relax(); continue; }
            if (book.apply(local.load(*record))) failed = true;
            ++applied;
        }
    });
    for (const auto& r : store.records()) while (!ring->try_push(&r)) cpu_relax();
    consumer.join();
    check(!failed.load(), "every tick applied through the pipeline");
    check(!book.check_invariants() && !oracle.check_invariants(), "book invariants");
    check(take(book.canonical()) == take(oracle.canonical()), "pipeline book identical to sequential oracle");
    check(book.ledger() == oracle.ledger() && book.order_count() == oracle.order_count(), "ledger identical");
}
} // namespace

int main(int argc, char** argv) {
    try {
        const std::string_view group = argc == 2 ? argv[1] : "";
        if (group == "spsc_contract") spsc_contract();
        else if (group == "spsc_concurrent") spsc_concurrent();
        else if (group == "histogram") histogram();
        else if (group == "tick_store_roundtrip") tick_store_roundtrip();
        else if (group == "tick_store_rejects") tick_store_rejects();
        else if (group == "pipeline") pipeline();
        else { std::cerr << "unknown group\n"; return 1; }
        std::cout << "PASS: " << group << ", " << checks << " checks\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
