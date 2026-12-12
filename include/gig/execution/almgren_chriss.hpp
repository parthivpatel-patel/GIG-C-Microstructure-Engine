#pragma once
// Paper-trading execution research harness:
//   * Discrete Almgren-Chriss (2000) optimal execution trajectory & efficient frontier
//   * Side-by-side comparative paper-trading TCA across TWAP, VWAP, POV, and
//     Almgren-Chriss replayed against identical historical L3 tick streams
//
// All executions are strictly PAPER / SIMULATED — no live orders are ever created.
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <vector>
#include "gig/execution/execution.hpp"
#include "gig/simulation/l3_replay_simulator.hpp"

namespace gig::execution {

struct AlmgrenChrissParams {
    double volatility{1.0};        // sigma: price ticks per sqrt(bin), > 0
    double temporary_impact{0.01}; // eta: temporary impact ticks per lot, > 0
    double permanent_impact{0.0};  // gamma: permanent impact ticks per lot, >= 0
    double risk_aversion{0.0};     // lambda >= 0 (0 == risk-neutral TWAP limit)
    double half_spread{0.0};       // optional fixed half-spread cost per lot >= 0
};

struct AlmgrenChrissPlan {
    PlanConfig config;
    AlmgrenChrissParams params;
    double kappa{0.0};
    double expected_cost_ticks{0.0};
    double cost_variance_ticks2{0.0};
    double cost_std_ticks{0.0};
    std::vector<std::uint64_t> bin_lots;          // exact integer lots per bin, sum == target
    std::vector<std::uint64_t> remaining_profile; // length bins + 1: x_0 = target .. x_N = 0
    std::vector<ChildSlice> children;
};

struct FrontierPoint {
    double risk_aversion{0.0};
    double expected_cost_ticks{0.0};
    double cost_std_ticks{0.0};
    double first_bin_fraction{0.0};
};

// Computes the exact discrete Almgren-Chriss (2000) optimal execution schedule.
Result<AlmgrenChrissPlan> almgren_chriss(const PlanConfig&, const AlmgrenChrissParams&) noexcept;

// Generates the Almgren-Chriss mean-variance efficient frontier over a grid of lambdas.
Result<std::vector<FrontierPoint>> almgren_chriss_frontier(
    const PlanConfig&,
    const AlmgrenChrissParams& base_params,
    std::span<const double> risk_aversions) noexcept;

// ------------------------------------------------------------ Comparative Paper-Trading TCA
struct StrategyTcaRow {
    std::string strategy_name;
    bool paper_simulated{true};
    bool conserved{false};
    std::uint64_t target_lots{0};
    std::uint64_t filled_lots{0};
    std::uint64_t unfilled_lots{0};
    std::uint64_t aggressive_lots{0};
    std::uint64_t passive_lots{0};
    std::optional<double> arrival_mid;
    std::optional<double> execution_vwap;
    std::optional<double> implementation_shortfall_ticks; // signed: positive = cost vs arrival
    std::optional<double> implementation_shortfall_bps;
    std::optional<double> mean_first_horizon_markout;
};

// Replays a named child-slice schedule against historical L3 ticks and computes
// comparative paper-trading TCA metrics.
Result<StrategyTcaRow> evaluate_paper_schedule(
    std::string_view strategy_name,
    Side side,
    std::uint64_t target_lots,
    std::span<const ChildSlice> slices,
    std::span<const lowlatency::TickRecord> historical_ticks,
    const simulation::L3ReplayConfig& replay_config = {}) noexcept;

} // namespace gig::execution
