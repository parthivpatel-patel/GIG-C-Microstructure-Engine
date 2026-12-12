#pragma once
// Bounded wait-free single-producer / single-consumer ring buffer.
//
// Design (publicly documented technique, e.g. Lamport 1983; Rigtorp SPSCQueue):
//  * Power-of-two capacity, monotonically increasing 64-bit cursors masked into
//    the slot array, so "full" is write - read == capacity and no slot is wasted.
//  * Producer and consumer cursors live on separate cache lines to avoid false
//    sharing. Each side keeps a private cached copy of the opposite cursor and
//    only performs an acquire load of the shared cursor when the cache says the
//    ring looks full (producer) or empty (consumer).
//  * Release store publishes the slot payload; acquire load observes it. No locks,
//    no CAS loops, no allocation after construction. Every operation is O(1) and
//    wait-free for its single owning thread.
//
// Contract: exactly one thread may call the producer API (try_push) and exactly
// one thread may call the consumer API (try_pop / pop_bulk). Violating this is a
// data race. T must be trivially copyable so slots can be overwritten without
// running destructors.
#include <atomic>
#include <bit>
#include <concepts>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <new>
#include <span>
#include <type_traits>

namespace gig::lowlatency {

// Apple M-series and several Neoverse parts prefetch adjacent line pairs; 128 bytes
// avoids destructive interference there. x86-64 uses 64-byte lines.
#if defined(__aarch64__) || defined(_M_ARM64)
inline constexpr std::size_t cache_line_bytes = 128;
#else
inline constexpr std::size_t cache_line_bytes = 64;
#endif

inline constexpr std::size_t spsc_max_capacity = std::size_t{1} << 30;

template<class T>
concept SpscElement = std::is_trivially_copyable_v<T> && std::default_initializable<T>;

template<SpscElement T>
class SpscRing {
    struct alignas(cache_line_bytes) ProducerSide {
        std::atomic<std::uint64_t> write{0};
        std::uint64_t cached_read{0};
    };
    struct alignas(cache_line_bytes) ConsumerSide {
        std::atomic<std::uint64_t> read{0};
        std::uint64_t cached_write{0};
    };
    ProducerSide producer_;
    ConsumerSide consumer_;
    std::uint64_t capacity_;
    std::uint64_t mask_;
    std::unique_ptr<T[]> slots_;

    explicit SpscRing(std::size_t capacity)
        : capacity_(capacity), mask_(capacity - 1), slots_(std::make_unique<T[]>(capacity)) {}

public:
    static_assert(std::atomic<std::uint64_t>::is_always_lock_free, "SPSC ring requires lock-free 64-bit atomics");

    // Returns nullptr for a zero, non-power-of-two or oversized capacity, or when
    // the slot array cannot be allocated. All allocation happens here, once.
    [[nodiscard]] static std::unique_ptr<SpscRing> create(std::size_t capacity) noexcept {
        if (capacity < 2 || capacity > spsc_max_capacity || !std::has_single_bit(capacity)) return nullptr;
        try {
            return std::unique_ptr<SpscRing>(new SpscRing(capacity));
        } catch (...) {
            return nullptr;
        }
    }

    SpscRing(const SpscRing&) = delete;
    SpscRing& operator=(const SpscRing&) = delete;
    SpscRing(SpscRing&&) = delete;
    SpscRing& operator=(SpscRing&&) = delete;

    [[nodiscard]] std::size_t capacity() const noexcept { return static_cast<std::size_t>(capacity_); }

    // Producer thread only. Returns false when the ring is full (no element is lost).
    [[nodiscard]] bool try_push(const T& value) noexcept {
        const auto write = producer_.write.load(std::memory_order_relaxed);
        if (write - producer_.cached_read == capacity_) {
            producer_.cached_read = consumer_.read.load(std::memory_order_acquire);
            if (write - producer_.cached_read == capacity_) return false;
        }
        slots_[static_cast<std::size_t>(write & mask_)] = value;
        producer_.write.store(write + 1, std::memory_order_release);
        return true;
    }

    // Consumer thread only. Returns false when the ring is empty.
    [[nodiscard]] bool try_pop(T& out) noexcept {
        const auto read = consumer_.read.load(std::memory_order_relaxed);
        if (read == consumer_.cached_write) {
            consumer_.cached_write = producer_.write.load(std::memory_order_acquire);
            if (read == consumer_.cached_write) return false;
        }
        out = slots_[static_cast<std::size_t>(read & mask_)];
        consumer_.read.store(read + 1, std::memory_order_release);
        return true;
    }

    // Consumer thread only. Drains up to out.size() elements with a single release
    // store, amortising cursor traffic during bursts. Returns the number copied.
    [[nodiscard]] std::size_t pop_bulk(std::span<T> out) noexcept {
        const auto read = consumer_.read.load(std::memory_order_relaxed);
        if (read == consumer_.cached_write) consumer_.cached_write = producer_.write.load(std::memory_order_acquire);
        const auto available = consumer_.cached_write - read;
        const auto count = available < out.size() ? available : static_cast<std::uint64_t>(out.size());
        for (std::uint64_t i = 0; i < count; ++i) out[static_cast<std::size_t>(i)] = slots_[static_cast<std::size_t>((read + i) & mask_)];
        if (count != 0) consumer_.read.store(read + count, std::memory_order_release);
        return static_cast<std::size_t>(count);
    }

    // Approximate occupancy; exact only when both threads are quiescent.
    [[nodiscard]] std::size_t size_approx() const noexcept {
        const auto read = consumer_.read.load(std::memory_order_acquire);
        const auto write = producer_.write.load(std::memory_order_acquire);
        return static_cast<std::size_t>(write >= read ? write - read : 0);
    }
};

// Polite busy-wait hint for spin loops; never sleeps or yields to the scheduler.
inline void cpu_relax() noexcept {
#if (defined(__GNUC__) || defined(__clang__)) && (defined(__x86_64__) || defined(__i386__))
    __builtin_ia32_pause();
#elif (defined(__GNUC__) || defined(__clang__)) && defined(__aarch64__)
    asm volatile("yield" ::: "memory");
#endif
}

} // namespace gig::lowlatency
