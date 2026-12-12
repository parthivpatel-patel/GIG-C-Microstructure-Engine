#pragma once
// Fixed-memory log-linear latency histogram (HdrHistogram-style bucketing).
//
// Values below 2^sub_bucket_bits are recorded exactly. Larger values are grouped
// into buckets whose width doubles every power of two, with 2^(sub_bucket_bits-1)
// linear sub-buckets per power. The worst-case relative quantisation error of a
// reported percentile is therefore bounded by 1 / 2^(sub_bucket_bits-1)
// (0.78% for the default of 8 bits), independent of magnitude.
//
// Recording is O(1), branch-light, allocation-free and never fails: the whole
// 64-bit range is representable. Percentiles use the nearest-rank definition
// (rank = ceil(q * count)) and report the highest value equivalent to the
// selected bucket, clamped to the exact observed maximum, so a reported
// percentile is never below the true sample percentile.
#include <array>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>

namespace gig::lowlatency {

class LatencyHistogram {
public:
    static constexpr unsigned sub_bucket_bits = 8;
    static constexpr std::uint64_t exact_limit = std::uint64_t{1} << sub_bucket_bits;      // 256
    static constexpr std::uint64_t half = exact_limit >> 1;                                  // 128
    static constexpr unsigned max_shift = 64 - sub_bucket_bits;                              // e in [1, 56]
    static constexpr std::size_t bucket_count = static_cast<std::size_t>(exact_limit + max_shift * half);

    // Relative error bound as an exact fraction: 1 / half.
    static constexpr std::uint64_t relative_error_denominator = half;

    static constexpr std::size_t index_of(std::uint64_t v) noexcept {
        if (v < exact_limit) return static_cast<std::size_t>(v);
        const auto msb = static_cast<unsigned>(std::bit_width(v)) - 1U;          // >= sub_bucket_bits
        const auto shift = msb - sub_bucket_bits + 1U;                            // >= 1
        const auto mantissa = v >> shift;                                         // [half, exact_limit)
        return static_cast<std::size_t>(exact_limit + (shift - 1U) * half + (mantissa - half));
    }
    static constexpr std::uint64_t lowest_equivalent(std::size_t index) noexcept {
        if (index < exact_limit) return index;
        const auto offset = index - exact_limit;
        const auto shift = static_cast<unsigned>(offset / half) + 1U;
        const auto mantissa = half + offset % half;
        return static_cast<std::uint64_t>(mantissa) << shift;
    }
    static constexpr std::uint64_t highest_equivalent(std::size_t index) noexcept {
        if (index < exact_limit) return index;
        const auto offset = index - exact_limit;
        const auto shift = static_cast<unsigned>(offset / half) + 1U;
        const auto low = lowest_equivalent(index);
        const auto width = std::uint64_t{1} << shift;
        return low > std::numeric_limits<std::uint64_t>::max() - (width - 1) ? std::numeric_limits<std::uint64_t>::max() : low + (width - 1);
    }

    void record(std::uint64_t value) noexcept {
        ++counts_[index_of(value)];
        ++count_;
        if (value < min_) min_ = value;
        if (value > max_) max_ = value;
        sum_ += static_cast<long double>(value);
    }
    void reset() noexcept { *this = LatencyHistogram{}; }
    void merge(const LatencyHistogram& other) noexcept {
        for (std::size_t i = 0; i < bucket_count; ++i) counts_[i] += other.counts_[i];
        count_ += other.count_;
        if (other.count_ != 0) {
            if (other.min_ < min_) min_ = other.min_;
            if (other.max_ > max_) max_ = other.max_;
        }
        sum_ += other.sum_;
    }

    [[nodiscard]] std::uint64_t count() const noexcept { return count_; }
    [[nodiscard]] std::optional<std::uint64_t> min() const noexcept { return count_ ? std::optional{min_} : std::nullopt; }
    [[nodiscard]] std::optional<std::uint64_t> max() const noexcept { return count_ ? std::optional{max_} : std::nullopt; }
    [[nodiscard]] std::optional<double> mean() const noexcept {
        return count_ ? std::optional{static_cast<double>(sum_ / static_cast<long double>(count_))} : std::nullopt;
    }

    // Quantile q = numerator / denominator in (0, 1]. Returns nullopt when empty or
    // when the quantile is outside (0, 1].
    [[nodiscard]] std::optional<std::uint64_t> percentile(std::uint64_t numerator, std::uint64_t denominator) const noexcept {
        if (count_ == 0 || denominator == 0 || numerator == 0 || numerator > denominator) return std::nullopt;
        // rank = ceil(count * numerator / denominator) using 128-bit-safe arithmetic.
        const auto rank = ceil_mul_div(count_, numerator, denominator);
        std::uint64_t cumulative = 0;
        for (std::size_t i = 0; i < bucket_count; ++i) {
            cumulative += counts_[i];
            if (cumulative >= rank) {
                const auto high = highest_equivalent(i);
                return high < max_ ? high : max_;
            }
        }
        return max_;
    }

private:
    static constexpr std::uint64_t ceil_mul_div(std::uint64_t a, std::uint64_t b, std::uint64_t d) noexcept {
        // a*b may overflow 64 bits: split a = q*d + r so a*b/d = q*b + r*b/d.
        const auto q = a / d, r = a % d;
        const auto whole = q * b;
        // r < d and b <= d, so r*b < d*d; use long double only when d exceeds 2^32.
        if (d <= (std::uint64_t{1} << 32)) {
            const auto part = r * b;
            return whole + part / d + (part % d != 0 ? std::uint64_t{1} : std::uint64_t{0});
        }
        const auto exact = static_cast<long double>(r) * static_cast<long double>(b) / static_cast<long double>(d);
        auto part = static_cast<std::uint64_t>(exact);
        if (static_cast<long double>(part) < exact) ++part;
        return whole + part;
    }

    std::array<std::uint64_t, bucket_count> counts_{};
    std::uint64_t count_{0};
    std::uint64_t min_{std::numeric_limits<std::uint64_t>::max()};
    std::uint64_t max_{0};
    long double sum_{0};
};

static_assert(LatencyHistogram::index_of(LatencyHistogram::exact_limit - 1) == LatencyHistogram::exact_limit - 1);
static_assert(LatencyHistogram::index_of(std::numeric_limits<std::uint64_t>::max()) == LatencyHistogram::bucket_count - 1);
static_assert(LatencyHistogram::lowest_equivalent(LatencyHistogram::index_of(1000)) <= 1000);
static_assert(LatencyHistogram::highest_equivalent(LatencyHistogram::index_of(1000)) >= 1000);

} // namespace gig::lowlatency
