#pragma once
// Compact, versioned, zero-copy L3 tick storage.
//
// File layout (little-endian, fixed width, no padding ambiguity):
//   [0, 64)            TickFileHeader
//   [64, 64 + 48*n)    n packed TickRecord entries
//
// The writer validates every record before it is appended (strictly increasing
// sequence, non-decreasing event time, valid kind/side, positive quantity where
// required) and seals the file with a record count and a 64-bit FNV-1a digest of
// the record bytes. The reader memory-maps the file read-only (POSIX) and exposes
// the records as a std::span over the mapping: decoding is a pointer cast, not a
// copy. Every structural property is re-validated on open, so a truncated,
// corrupted, foreign-endian or unsealed file is rejected instead of replayed.
//
// Records describe market-by-order events (add / cancel / execute) plus anonymous
// trade prints. They contain no provenance; the caller is responsible for keeping
// the dataset identity next to the file.
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <span>
#include <string_view>
#include <type_traits>
#include "gig/core/result.hpp"

namespace gig::lowlatency {

enum class TickKind : std::uint8_t { add = 1, cancel = 2, execute = 3, trade = 4 };
enum class TickSide : std::uint8_t { buy = 1, sell = 2 };

struct TickRecord {
    std::int64_t event_ns;      // venue/event clock, nanoseconds
    std::uint64_t sequence;     // strictly increasing within a file
    std::uint64_t order_id;     // 0 only for anonymous trade prints
    std::int64_t price_ticks;   // integer ticks, never floating point
    std::uint64_t quantity;     // lots; for cancel/execute the amount removed
    TickKind kind;
    TickSide side;
    std::uint8_t reserved[6];   // must be zero; reserved for flags
};
static_assert(std::is_trivially_copyable_v<TickRecord> && std::is_standard_layout_v<TickRecord>);
static_assert(sizeof(TickRecord) == 48 && alignof(TickRecord) == 8, "TickRecord wire layout changed");

inline constexpr char tick_file_magic[8] = {'G', 'I', 'G', 'T', 'I', 'C', 'K', '1'};
inline constexpr std::uint32_t tick_file_version = 1;

struct TickFileHeader {
    char magic[8];
    std::uint32_t version;
    std::uint32_t record_size;
    std::uint64_t record_count;
    std::uint64_t instrument_id;
    std::uint64_t first_sequence;
    std::uint64_t last_sequence;
    std::uint64_t digest;        // FNV-1a 64 over all record bytes
    std::uint32_t sealed;        // 1 once finish() succeeded
    std::uint32_t reserved;
};
static_assert(std::is_trivially_copyable_v<TickFileHeader> && sizeof(TickFileHeader) == 64);

[[nodiscard]] std::uint64_t fnv1a64(std::span<const std::byte>, std::uint64_t seed = 0xcbf29ce484222325ULL) noexcept;
// Structural validation of a single record in isolation.
[[nodiscard]] Error validate_record(const TickRecord&) noexcept;

class TickStoreWriter {
    struct State;
    std::unique_ptr<State> state_;
    explicit TickStoreWriter(std::unique_ptr<State>) noexcept;
public:
    // Creates (truncates) the file and writes an unsealed header.
    static Result<TickStoreWriter> create(const std::filesystem::path&, std::uint64_t instrument_id) noexcept;
    ~TickStoreWriter();
    TickStoreWriter(TickStoreWriter&&) noexcept;
    TickStoreWriter& operator=(TickStoreWriter&&) noexcept;
    TickStoreWriter(const TickStoreWriter&) = delete;
    TickStoreWriter& operator=(const TickStoreWriter&) = delete;
    // A rejected record is not written and leaves the writer usable.
    Error append(const TickRecord&) noexcept;
    // Flushes, rewrites the header with count/digest and seals. Idempotent failure:
    // after any I/O error the writer refuses further appends.
    Error finish() noexcept;
    [[nodiscard]] std::uint64_t count() const noexcept;
};

struct TickStoreOpenOptions { bool verify_digest{true}; bool verify_records{true}; };

class TickStore {
    struct Mapping;
    std::unique_ptr<Mapping> mapping_;
    TickFileHeader header_{};
    std::span<const TickRecord> records_{};
    TickStore(std::unique_ptr<Mapping>, TickFileHeader, std::span<const TickRecord>) noexcept;
public:
    using OpenOptions = TickStoreOpenOptions;
    static Result<TickStore> open(const std::filesystem::path&, OpenOptions = {}) noexcept;
    ~TickStore();
    TickStore(TickStore&&) noexcept;
    TickStore& operator=(TickStore&&) noexcept;
    TickStore(const TickStore&) = delete;
    TickStore& operator=(const TickStore&) = delete;
    [[nodiscard]] const TickFileHeader& header() const noexcept { return header_; }
    // Zero-copy view valid for the lifetime of this TickStore.
    [[nodiscard]] std::span<const TickRecord> records() const noexcept { return records_; }
    // True when the records are served directly from a read-only memory mapping.
    [[nodiscard]] bool memory_mapped() const noexcept;
};

} // namespace gig::lowlatency
