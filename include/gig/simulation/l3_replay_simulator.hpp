#pragma once
// Event-driven historical Level-3 order-book replay simulator.
//
// Replays historical market-by-order (MBO) streams (TickStore / ITCH / LOBSTER)
// alongside synthetic strategy orders with:
//   * Configurable deterministic wire-to-exchange entry and cancel latencies
//   * Exact L3 order-ID FIFO queue-position tracking (distinguishing cancels and
//     executions ahead of the strategy order from adds behind it)
//   * Aggressive sweeps, partial fills, GTC / IOC / FOK / post-only semantics
//   * Multi-horizon post-fill markout and adverse-selection accounting in exact
//     rational ticks
//
// All strategy fills are explicitly SYNTHETIC / SIMULATED and never mutate or
// relabel the underlying historical observations.
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <vector>
#include "gig/analytics/book_metrics.hpp"
#include "gig/analytics/exact.hpp"
#include "gig/lowlatency/tick_store.hpp"
#include "gig/simulation/simulator.hpp"

namespace gig::simulation {

struct L3ReplayConfig {
    std::uint64_t seed{1};
    Latency entry_latency{Duration::make(0).data.value(), Duration::make(0).data.value()};
    Latency cancel_latency{Duration::make(0).data.value(), Duration::make(0).data.value()};
    // Post-fill markout horizons in nanoseconds (must be strictly positive and increasing).
    std::vector<std::int64_t> markout_horizons_ns{};
};

struct StrategyCommand {
    enum class Kind : std::uint8_t { submit, cancel };
    Kind kind{Kind::submit};
    std::int64_t decision_ns{0};
    SimOrder order{
        OrderId::make(1).data.value(),
        Side::buy,
        PriceTicks::make(1).data.value(),
        QuantityLots::make(1).data.value(),
        TimeInForce::gtc,
        false
    };
};

struct MarkoutSample {
    std::int64_t horizon_ns{0};
    analytics::Metric mid_at_horizon{};       // exact midpoint at fill_ns + horizon_ns
    analytics::Metric markout_ticks{};        // sign * (mid_at_horizon - fill_price)
    analytics::Metric adverse_selection{};    // sign * (mid_at_fill - mid_at_horizon)
};

struct ReplayFill {
    OrderId order_id;
    Side side;
    PriceTicks price_ticks;
    QuantityLots quantity;
    std::int64_t filled_ns{0};
    bool aggressive{false};                   // true = crossed book, false = passive queue fill
    bool synthetic_simulated{true};           // always true; never an observed exchange fill
    analytics::Metric mid_at_fill{};
    std::vector<MarkoutSample> markouts{};
};

struct ReplayOrderState {
    OrderId order_id;
    Side side;
    PriceTicks price_ticks;
    QuantityLots original_qty;
    QuantityLots remaining_qty;
    std::uint64_t queue_ahead_qty{0};
    std::uint64_t queue_behind_qty{0};
    std::int64_t arrived_ns{0};
    std::uint64_t priority{0};
};

struct ReplayReject {
    OrderId order_id;
    RejectReason reason;
    std::int64_t at_ns{0};
};

struct L3ReplaySummary {
    std::uint64_t historical_events_processed{0};
    std::uint64_t submitted_lots{0};
    std::uint64_t filled_lots{0};
    std::uint64_t aggressive_filled_lots{0};
    std::uint64_t passive_filled_lots{0};
    std::uint64_t cancelled_lots{0};
    std::uint64_t expired_lots{0};
    std::uint64_t rejected_lots{0};
    std::uint64_t resting_lots{0};
    std::vector<ReplayFill> fills;
    std::vector<ReplayReject> rejects;
    std::vector<ReplayOrderState> resting_orders;

    // Conservation check: submitted == filled + cancelled + expired + rejected + resting.
    [[nodiscard]] bool conserved() const noexcept {
        return submitted_lots == filled_lots + cancelled_lots + expired_lots + rejected_lots + resting_lots
            && filled_lots == aggressive_filled_lots + passive_filled_lots;
    }
};

// Converts validated L3 MarketEvents (e.g., from ITCH or LOBSTER reconstruction)
// into compact TickRecords suitable for L3ReplaySimulator.
Result<std::vector<lowlatency::TickRecord>> tick_records_from_events(std::span<const MarketEvent>) noexcept;

// Runs a deterministic event-driven replay over historical MBO ticks and strategy commands.
Result<L3ReplaySummary> run_l3_replay(
    std::span<const lowlatency::TickRecord> historical_ticks,
    std::span<const StrategyCommand> strategy_commands,
    const L3ReplayConfig& config = {}) noexcept;

} // namespace gig::simulation
