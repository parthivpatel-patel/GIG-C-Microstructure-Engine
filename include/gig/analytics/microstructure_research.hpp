#pragma once
// Institutional microstructure research analytics in C++20:
//   * Multi-level Order Flow Imbalance (Cont-Kukanov-Stoikov / Xu-Gould-Howison)
//   * Multi-horizon markout, realized spread & price impact grid with t-stat / p-value
//   * VPIN (Volume-Synchronized Probability of Informed Trading, Easley-Lopez de Prado-O'Hara)
//   * Kyle's Lambda (OLS price impact regression with R^2, SE, t-stat, p-value)
//   * Amihud Illiquidity ratio
//
// All discrete quantities and prices remain exact integers; floating-point is
// confined to continuous statistical estimators (SE, t-stat, p-value, VPIN, OLS).
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <vector>
#include "gig/analytics/exact.hpp"
#include "gig/core/result.hpp"

namespace gig::analytics {

struct LevelQuote {
    std::int64_t bid_price{0};
    std::uint64_t bid_qty{0};
    std::int64_t ask_price{0};
    std::uint64_t ask_qty{0};
};

struct MultiLevelSnapshot {
    std::int64_t timestamp_ns{0};
    std::vector<LevelQuote> levels; // index 0 = best (L1), 1 = L2, ...
};

struct MultiLevelOfiPoint {
    std::int64_t timestamp_ns{0};
    std::vector<std::int64_t> level_ofi; // exact per-level OFI
    double weighted_ofi{0.0};            // sum_l (1 / (l + 1)) * level_ofi[l]
};

struct MultiLevelOfiResult {
    std::size_t depth{0};
    std::vector<MultiLevelOfiPoint> points;
    std::vector<std::int64_t> cumulative_level_ofi;
    double total_weighted_ofi{0.0};
};

// Computes per-level and inverse-rank-weighted OFI across consecutive L-level snapshots.
Result<MultiLevelOfiResult> multi_level_ofi(std::span<const MultiLevelSnapshot> snapshots, std::size_t depth) noexcept;

// ------------------------------------------------------------ Multi-horizon markouts
struct MidpointSample {
    std::int64_t timestamp_ns{0};
    double midpoint{0.0};
};

struct SignedTradeSample {
    std::int64_t timestamp_ns{0};
    double price{0.0};
    std::uint64_t quantity{0};
    std::int8_t sign{0}; // +1 buyer-initiated, -1 seller-initiated
};

struct HorizonSummary {
    std::int64_t horizon_ns{0};
    std::size_t evaluated_trades{0};
    std::size_t pending_trades{0};
    double mean_effective_spread{0.0}; // 2 * sign * (price - mid_0)
    double mean_realized_spread{0.0};  // 2 * sign * (price - mid_h)
    double mean_price_impact{0.0};     // 2 * sign * (mid_h - mid_0)
    double mean_markout{0.0};          // sign * (mid_h - price)
    double vwap_markout{0.0};          // volume-weighted markout
    double markout_std_error{0.0};
    double markout_t_stat{0.0};
    double markout_p_value{1.0};
};

// Evaluates exact effective = realized + price_impact decomposition and markout
// statistics across an ordered grid of positive nanosecond horizons.
Result<std::vector<HorizonSummary>> markout_grid(
    std::span<const SignedTradeSample> trades,
    std::span<const MidpointSample> midpoints,
    std::span<const std::int64_t> horizons_ns) noexcept;

// ------------------------------------------------------------ VPIN
struct VpinBucket {
    std::int64_t end_timestamp_ns{0};
    std::uint64_t buy_volume{0};
    std::uint64_t sell_volume{0};
    std::uint64_t abs_imbalance{0}; // |buy_volume - sell_volume|
};

struct VpinResult {
    std::uint64_t bucket_volume{0};
    std::size_t window_buckets{0};
    std::vector<VpinBucket> buckets;
    std::vector<double> series; // aligned to buckets[window_buckets - 1 .. end]
    std::optional<double> latest_vpin;
    std::optional<double> mean_vpin;
    std::optional<double> max_vpin;
};

// Volume-Synchronized Probability of Informed Trading (Easley-Lopez de Prado-O'Hara).
Result<VpinResult> calculate_vpin(
    std::span<const SignedTradeSample> trades,
    std::uint64_t bucket_volume,
    std::size_t window_buckets) noexcept;

// ------------------------------------------------------------ Kyle's Lambda & Amihud
struct RegressionObservation {
    double signed_flow{0.0};  // e.g. signed volume or OFI
    double price_change{0.0}; // midpoint delta over interval
};

struct KyleLambdaResult {
    std::size_t observations{0};
    double alpha{0.0};
    double lambda{0.0};       // OLS slope dP / dFlow
    double r_squared{0.0};
    double std_error{0.0};
    double t_stat{0.0};
    double p_value{1.0};      // two-sided normal-approx p-value
};

Result<KyleLambdaResult> kyle_lambda(std::span<const RegressionObservation> observations) noexcept;

struct AmihudObservation {
    double abs_return{0.0};
    double dollar_volume{0.0};
};

struct AmihudResult {
    std::size_t observations{0};
    double illiquidity{0.0};
    double std_error{0.0};
    double t_stat{0.0};
};

Result<AmihudResult> amihud_illiquidity(std::span<const AmihudObservation> observations) noexcept;

} // namespace gig::analytics
