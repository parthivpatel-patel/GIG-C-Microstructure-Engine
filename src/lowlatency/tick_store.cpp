#include "gig/lowlatency/tick_store.hpp"

#include <algorithm>
#include <bit>
#include <cstdio>
#include <cstring>
#include <vector>

#if defined(__unix__) || defined(__APPLE__)
#define GIG_TICK_STORE_POSIX 1
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace gig::lowlatency {
namespace {
constexpr std::size_t write_buffer_records = 1365; // ~64 KiB of records per flush

Error fail(ErrorCode code, std::string_view field, std::optional<std::size_t> index = std::nullopt) noexcept {
    return Error{code, field, index};
}
template<class T> Result<T> failure(ErrorCode code, std::string_view field) noexcept { return Result<T>::failure(code, field); }

Error validate_order(const TickRecord& r, std::optional<std::uint64_t> previous_sequence,
                     std::optional<std::int64_t> previous_time, std::optional<std::size_t> index) noexcept {
    if (auto e = validate_record(r)) { e.index = index; return e; }
    if (previous_sequence && r.sequence <= *previous_sequence)
        return fail(r.sequence == *previous_sequence ? ErrorCode::sequence_duplicate : ErrorCode::sequence_regression, "tick_store.sequence", index);
    if (previous_time && r.event_ns < *previous_time) return fail(ErrorCode::ordering_error, "tick_store.event_ns", index);
    return {};
}
} // namespace

std::uint64_t fnv1a64(std::span<const std::byte> bytes, std::uint64_t seed) noexcept {
    auto h = seed;
    for (const auto b : bytes) { h ^= static_cast<std::uint64_t>(b); h *= 0x100000001b3ULL; }
    return h;
}

Error validate_record(const TickRecord& r) noexcept {
    const auto kind = static_cast<std::uint8_t>(r.kind), side = static_cast<std::uint8_t>(r.side);
    if (kind < 1 || kind > 4) return fail(ErrorCode::invalid_enum, "tick_store.kind");
    if (side < 1 || side > 2) return fail(ErrorCode::invalid_enum, "tick_store.side");
    for (const auto b : r.reserved) if (b != 0) return fail(ErrorCode::malformed, "tick_store.reserved");
    if (r.quantity == 0) return fail(ErrorCode::invalid_range, "tick_store.quantity");
    if (r.kind == TickKind::trade) {
        if (r.order_id != 0) return fail(ErrorCode::inconsistent_metadata, "tick_store.order_id");
    } else if (r.order_id == 0) {
        return fail(ErrorCode::invalid_range, "tick_store.order_id");
    }
    if (r.kind != TickKind::cancel && r.price_ticks <= 0) return fail(ErrorCode::invalid_range, "tick_store.price_ticks");
    return {};
}

// ---------------------------------------------------------------- writer
struct TickStoreWriter::State {
    std::FILE* file{nullptr};
    TickFileHeader header{};
    std::vector<TickRecord> buffer;
    std::uint64_t digest{0xcbf29ce484222325ULL};
    std::optional<std::uint64_t> last_sequence;
    std::optional<std::int64_t> last_time;
    bool broken{false}, sealed{false};
    ~State() { if (file) std::fclose(file); }
    Error flush() noexcept {
        if (buffer.empty()) return {};
        const auto n = std::fwrite(buffer.data(), sizeof(TickRecord), buffer.size(), file);
        if (n != buffer.size()) { broken = true; return fail(ErrorCode::resource_exhausted, "tick_store.write"); }
        buffer.clear();
        return {};
    }
};

TickStoreWriter::TickStoreWriter(std::unique_ptr<State> s) noexcept : state_(std::move(s)) {}
TickStoreWriter::~TickStoreWriter() = default;
TickStoreWriter::TickStoreWriter(TickStoreWriter&&) noexcept = default;
TickStoreWriter& TickStoreWriter::operator=(TickStoreWriter&&) noexcept = default;

Result<TickStoreWriter> TickStoreWriter::create(const std::filesystem::path& path, std::uint64_t instrument_id) noexcept {
    if constexpr (std::endian::native != std::endian::little) return failure<TickStoreWriter>(ErrorCode::unsupported, "tick_store.endianness");
    if (instrument_id == 0) return failure<TickStoreWriter>(ErrorCode::invalid_range, "tick_store.instrument_id");
    try {
        auto state = std::make_unique<State>();
        state->buffer.reserve(write_buffer_records);
#if defined(_WIN32)
        state->file = _wfopen(path.c_str(), L"wb");
#else
        state->file = std::fopen(path.c_str(), "wb");
#endif
        if (!state->file) return failure<TickStoreWriter>(ErrorCode::not_found, "tick_store.create");
        std::memcpy(state->header.magic, tick_file_magic, sizeof tick_file_magic);
        state->header.version = tick_file_version;
        state->header.record_size = sizeof(TickRecord);
        state->header.instrument_id = instrument_id;
        if (std::fwrite(&state->header, sizeof state->header, 1, state->file) != 1)
            return failure<TickStoreWriter>(ErrorCode::resource_exhausted, "tick_store.header");
        return Result<TickStoreWriter>::success(TickStoreWriter(std::move(state)));
    } catch (...) {
        return failure<TickStoreWriter>(ErrorCode::resource_exhausted, "tick_store.allocation");
    }
}

Error TickStoreWriter::append(const TickRecord& r) noexcept {
    if (!state_ || state_->broken) return fail(ErrorCode::inconsistent_state, "tick_store.writer_broken");
    if (state_->sealed) return fail(ErrorCode::inconsistent_state, "tick_store.sealed");
    if (auto e = validate_order(r, state_->last_sequence, state_->last_time, static_cast<std::size_t>(state_->header.record_count))) return e;
    if (state_->buffer.size() == write_buffer_records) if (auto e = state_->flush()) return e;
    state_->buffer.push_back(r); // capacity reserved at creation; never reallocates
    state_->digest = fnv1a64(std::as_bytes(std::span{&r, 1}), state_->digest);
    if (state_->header.record_count == 0) state_->header.first_sequence = r.sequence;
    state_->header.last_sequence = r.sequence;
    ++state_->header.record_count;
    state_->last_sequence = r.sequence;
    state_->last_time = r.event_ns;
    return {};
}

Error TickStoreWriter::finish() noexcept {
    if (!state_ || state_->broken) return fail(ErrorCode::inconsistent_state, "tick_store.writer_broken");
    if (state_->sealed) return {};
    if (auto e = state_->flush()) return e;
    state_->header.digest = state_->digest;
    state_->header.sealed = 1;
    if (std::fseek(state_->file, 0, SEEK_SET) != 0 || std::fwrite(&state_->header, sizeof state_->header, 1, state_->file) != 1 || std::fflush(state_->file) != 0) {
        state_->broken = true;
        return fail(ErrorCode::resource_exhausted, "tick_store.seal");
    }
    const auto closed = std::fclose(state_->file);
    state_->file = nullptr;
    if (closed != 0) { state_->broken = true; return fail(ErrorCode::resource_exhausted, "tick_store.close"); }
    state_->sealed = true;
    return {};
}

std::uint64_t TickStoreWriter::count() const noexcept { return state_ ? state_->header.record_count : 0; }

// ---------------------------------------------------------------- reader
struct TickStore::Mapping {
    const std::byte* data{nullptr};
    std::size_t size{0};
    bool mapped{false};
    std::unique_ptr<std::uint64_t[]> owned; // 8-byte aligned fallback storage
    ~Mapping() {
#if defined(GIG_TICK_STORE_POSIX)
        if (mapped && data) ::munmap(const_cast<std::byte*>(data), size);
#endif
    }
};

TickStore::TickStore(std::unique_ptr<Mapping> m, TickFileHeader h, std::span<const TickRecord> r) noexcept
    : mapping_(std::move(m)), header_(h), records_(r) {}
TickStore::~TickStore() = default;
TickStore::TickStore(TickStore&&) noexcept = default;
TickStore& TickStore::operator=(TickStore&&) noexcept = default;
bool TickStore::memory_mapped() const noexcept { return mapping_ && mapping_->mapped; }

Result<TickStore> TickStore::open(const std::filesystem::path& path, OpenOptions options) noexcept {
    if constexpr (std::endian::native != std::endian::little) return failure<TickStore>(ErrorCode::unsupported, "tick_store.endianness");
    std::unique_ptr<Mapping> mapping;
    try { mapping = std::make_unique<Mapping>(); } catch (...) { return failure<TickStore>(ErrorCode::resource_exhausted, "tick_store.allocation"); }
#if defined(GIG_TICK_STORE_POSIX)
    const int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC);
    if (fd < 0) return failure<TickStore>(ErrorCode::not_found, "tick_store.open");
    struct stat st{};
    if (::fstat(fd, &st) != 0 || st.st_size < 0) { ::close(fd); return failure<TickStore>(ErrorCode::malformed, "tick_store.stat"); }
    const auto size = static_cast<std::size_t>(st.st_size);
    if (size < sizeof(TickFileHeader)) { ::close(fd); return failure<TickStore>(ErrorCode::malformed, "tick_store.truncated_header"); }
    void* addr = ::mmap(nullptr, size, PROT_READ, MAP_PRIVATE, fd, 0);
    ::close(fd); // the mapping keeps the file referenced
    if (addr == MAP_FAILED) return failure<TickStore>(ErrorCode::resource_exhausted, "tick_store.mmap");
#if defined(POSIX_MADV_SEQUENTIAL)
    (void)::posix_madvise(addr, size, POSIX_MADV_SEQUENTIAL);
#endif
    mapping->data = static_cast<const std::byte*>(addr);
    mapping->size = size;
    mapping->mapped = true;
#else
    std::FILE* file = _wfopen(path.c_str(), L"rb");
    if (!file) return failure<TickStore>(ErrorCode::not_found, "tick_store.open");
    std::fseek(file, 0, SEEK_END);
    const auto end = std::ftell(file);
    std::fseek(file, 0, SEEK_SET);
    if (end < static_cast<long>(sizeof(TickFileHeader))) { std::fclose(file); return failure<TickStore>(ErrorCode::malformed, "tick_store.truncated_header"); }
    const auto size = static_cast<std::size_t>(end);
    try { mapping->owned = std::make_unique<std::uint64_t[]>((size + 7) / 8); } catch (...) { std::fclose(file); return failure<TickStore>(ErrorCode::resource_exhausted, "tick_store.allocation"); }
    const auto got = std::fread(mapping->owned.get(), 1, size, file);
    std::fclose(file);
    if (got != size) return failure<TickStore>(ErrorCode::malformed, "tick_store.read");
    mapping->data = reinterpret_cast<const std::byte*>(mapping->owned.get());
    mapping->size = size;
#endif
    TickFileHeader header{};
    std::memcpy(&header, mapping->data, sizeof header);
    if (std::memcmp(header.magic, tick_file_magic, sizeof tick_file_magic) != 0) return failure<TickStore>(ErrorCode::malformed, "tick_store.magic");
    if (header.version != tick_file_version) return failure<TickStore>(ErrorCode::unsupported, "tick_store.version");
    if (header.record_size != sizeof(TickRecord)) return failure<TickStore>(ErrorCode::malformed, "tick_store.record_size");
    if (header.sealed != 1) return failure<TickStore>(ErrorCode::inconsistent_state, "tick_store.unsealed");
    if (header.instrument_id == 0 || header.reserved != 0) return failure<TickStore>(ErrorCode::malformed, "tick_store.header_fields");
    const auto payload = mapping->size - sizeof(TickFileHeader);
    if (payload % sizeof(TickRecord) != 0 || payload / sizeof(TickRecord) != header.record_count)
        return failure<TickStore>(ErrorCode::malformed, "tick_store.record_count");
    const auto* first = reinterpret_cast<const TickRecord*>(mapping->data + sizeof(TickFileHeader));
    std::span<const TickRecord> records(first, static_cast<std::size_t>(header.record_count));
    if (options.verify_digest && fnv1a64(std::as_bytes(records)) != header.digest)
        return failure<TickStore>(ErrorCode::identity_mismatch, "tick_store.digest");
    if (!records.empty() && (records.front().sequence != header.first_sequence || records.back().sequence != header.last_sequence))
        return failure<TickStore>(ErrorCode::inconsistent_metadata, "tick_store.sequence_bounds");
    if (records.empty() && (header.first_sequence != 0 || header.last_sequence != 0))
        return failure<TickStore>(ErrorCode::inconsistent_metadata, "tick_store.sequence_bounds");
    if (options.verify_records) {
        std::optional<std::uint64_t> seq; std::optional<std::int64_t> time;
        for (std::size_t i = 0; i < records.size(); ++i) {
            if (auto e = validate_order(records[i], seq, time, i)) return Result<TickStore>{std::nullopt, e};
            seq = records[i].sequence; time = records[i].event_ns;
        }
    }
    return Result<TickStore>::success(TickStore(std::move(mapping), header, records));
}

} // namespace gig::lowlatency
