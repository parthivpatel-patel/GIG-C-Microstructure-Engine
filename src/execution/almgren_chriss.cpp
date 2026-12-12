#include "gig/execution/almgren_chriss.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>

namespace gig::execution {
namespace {

// Overflow-safe computation of sinh(k * (N - j)) / sinh(k * N) for k > 0, 0 <= j <= N.
double stable_sinh_ratio(double k, std::size_t n, std::size_t j) noexcept {
    if (j == 0) return 1.0;
    if (j >= n) return 0.0;
    const double kn = k * static_cast<double>(n);
    const double kj = k * static_cast<double>(j);
    const double k_rem = k * static_cast<double>(n - j);
    if (kn < 20.0) {
        return std::sinh(k_rem) / std::sinh(kn);
    }
    // sinh(k*(N-j)) / sinh(k*N) = exp(-k*j) * (1 - exp(-2*k*(N-j))) / (1 - exp(-2*k*N))
    const double num = std::exp(-kj) * (1.0 - std::exp(-2.0 * k_rem));
    const double den = 1.0 - std::exp(-2.0 * kn);
    return den > 0.0 ? num / den : 0.0;
}

double fraction_to_double(const exact::Fraction& f) noexcept {
    return static_cast<double>(f.numerator()) / static_cast<double>(f.denominator());
}

} // namespace

Result<AlmgrenChrissPlan> almgren_chriss(
    const PlanConfig& config,
    const AlmgrenChrissParams& params) noexcept {
    try {
        if (config.bins == 0) {
            return Result<AlmgrenChrissPlan>::failure(ErrorCode::invalid_range, "almgren_chriss.bins");
        }
        if (config.target.value() == 0) {
            return Result<AlmgrenChrissPlan>::failure(ErrorCode::invalid_range, "almgren_chriss.target");
        }
        if (config.max_child.value() == 0) {
            return Result<AlmgrenChrissPlan>::failure(ErrorCode::invalid_range, "almgren_chriss.max_child");
        }
        if (config.end.value() < config.start.value()) {
            return Result<AlmgrenChrissPlan>::failure(ErrorCode::invalid_range, "almgren_chriss.window");
        }
        if (!std::isfinite(params.volatility) || params.volatility <= 0.0) {
            return Result<AlmgrenChrissPlan>::failure(ErrorCode::invalid_range, "almgren_chriss.volatility");
        }
        if (!std::isfinite(params.temporary_impact) || params.temporary_impact <= 0.0) {
            return Result<AlmgrenChrissPlan>::failure(ErrorCode::invalid_range, "almgren_chriss.temporary_impact");
        }
        if (!std::isfinite(params.permanent_impact) || params.permanent_impact < 0.0) {
            return Result<AlmgrenChrissPlan>::failure(ErrorCode::invalid_range, "almgren_chriss.permanent_impact");
        }
        if (!std::isfinite(params.risk_aversion) || params.risk_aversion < 0.0) {
            return Result<AlmgrenChrissPlan>::failure(ErrorCode::invalid_range, "almgren_chriss.risk_aversion");
        }
        if (!std::isfinite(params.half_spread) || params.half_spread < 0.0) {
            return Result<AlmgrenChrissPlan>::failure(ErrorCode::invalid_range, "almgren_chriss.half_spread");
        }
        const double eta_tilde = params.temporary_impact - 0.5 * params.permanent_impact;
        if (eta_tilde <= 0.0) {
            return Result<AlmgrenChrissPlan>::failure(ErrorCode::invalid_range, "almgren_chriss.eta_tilde");
        }

        const std::size_t n = static_cast<std::size_t>(config.bins);
        const std::uint64_t total_lots = config.target.value();

        AlmgrenChrissPlan plan{config, params, 0.0, 0.0, 0.0, 0.0, {}, {}, {}};
        plan.remaining_profile.resize(n + 1, 0);
        plan.bin_lots.resize(n, 0);

        if (params.risk_aversion > 0.0) {
            const double kappa_tilde_sq = (params.risk_aversion * params.volatility * params.volatility) / eta_tilde;
            plan.kappa = std::acosh(1.0 + 0.5 * kappa_tilde_sq);
        }

        // Compute exact cumulative inventory trajectory x_j and integer lots per bin so sum == target_lots.
        plan.remaining_profile[0] = total_lots;
        for (std::size_t j = 1; j < n; ++j) {
            const double frac = plan.kappa == 0.0
                ? static_cast<double>(n - j) / static_cast<double>(n)
                : stable_sinh_ratio(plan.kappa, n, j);
            const auto rounded = static_cast<std::uint64_t>(std::llround(frac * static_cast<double>(total_lots)));
            // Enforce monotonic non-increasing inventory profile.
            plan.remaining_profile[j] = std::min(plan.remaining_profile[j - 1], rounded);
        }
        plan.remaining_profile[n] = 0;

        for (std::size_t k = 0; k < n; ++k) {
            plan.bin_lots[k] = plan.remaining_profile[k] - plan.remaining_profile[k + 1];
        }

        // Expected implementation shortfall E(x) and variance V(x) for the exact discretized schedule.
        const double X = static_cast<double>(total_lots);
        double temp_sum = 0.0;
        for (std::size_t k = 0; k < n; ++k) {
            const double nk = static_cast<double>(plan.bin_lots[k]);
            temp_sum += nk * nk;
        }
        double var_sum = 0.0;
        for (std::size_t k = 1; k < n; ++k) {
            const double xk = static_cast<double>(plan.remaining_profile[k]);
            var_sum += xk * xk;
        }
        plan.expected_cost_ticks =
            0.5 * params.permanent_impact * X * X
            + params.half_spread * X
            + eta_tilde * temp_sum;
        plan.cost_variance_ticks2 = params.volatility * params.volatility * var_sum;
        plan.cost_std_ticks = std::sqrt(plan.cost_variance_ticks2);

        // Emit ChildSlices respecting max_child and [start, end] bin spacing.
        const std::int64_t span = config.end.value() - config.start.value();
        std::uint64_t next_oid = config.first_child_id.value();
        const std::uint64_t max_c = config.max_child.value();
        for (std::size_t k = 0; k < n; ++k) {
            std::uint64_t rem = plan.bin_lots[k];
            if (rem == 0) continue;
            const std::int64_t dt = config.start.value() + (span * static_cast<std::int64_t>(k)) / static_cast<std::int64_t>(n);
            const auto sim_t = SimulationTime::make(dt);
            if (!sim_t) return Result<AlmgrenChrissPlan>::failure(sim_t.error.code, "almgren_chriss.decision_time");
            while (rem > 0) {
                const std::uint64_t slice_qty = std::min(rem, max_c);
                const auto oid = OrderId::make(next_oid++);
                const auto q = QuantityLots::make(slice_qty);
                if (!oid || !q) return Result<AlmgrenChrissPlan>::failure(ErrorCode::overflow, "almgren_chriss.order_id");
                plan.children.push_back(ChildSlice{
                    *sim_t.data,
                    simulation::SimOrder{*oid.data, config.side, config.limit, *q.data, config.tif, config.post_only}
                });
                rem -= slice_qty;
            }
        }

        return Result<AlmgrenChrissPlan>::success(std::move(plan));
    } catch (...) {
        return Result<AlmgrenChrissPlan>::failure(ErrorCode::resource_exhausted, "almgren_chriss.allocation");
    }
}

Result<std::vector<FrontierPoint>> almgren_chriss_frontier(
    const PlanConfig& config,
    const AlmgrenChrissParams& base_params,
    std::span<const double> risk_aversions) noexcept {
    try {
        if (risk_aversions.empty()) {
            return Result<std::vector<FrontierPoint>>::failure(ErrorCode::invalid_range, "almgren_chriss.frontier");
        }
        std::vector<FrontierPoint> out;
        out.reserve(risk_aversions.size());
        for (const double lam : risk_aversions) {
            auto p = base_params;
            p.risk_aversion = lam;
            auto res = almgren_chriss(config, p);
            if (!res) return Result<std::vector<FrontierPoint>>::failure(res.error.code, res.error.field, res.error.index);
            const double first_frac = res.data->bin_lots.empty()
                ? 0.0
                : static_cast<double>(res.data->bin_lots.front()) / static_cast<double>(config.target.value());
            out.push_back(FrontierPoint{
                lam,
                res.data->expected_cost_ticks,
                res.data->cost_std_ticks,
                first_frac
            });
        }
        return Result<std::vector<FrontierPoint>>::success(std::move(out));
    } catch (...) {
        return Result<std::vector<FrontierPoint>>::failure(ErrorCode::resource_exhausted, "almgren_chriss.frontier.allocation");
    }
}

Result<StrategyTcaRow> evaluate_paper_schedule(
    std::string_view strategy_name,
    Side side,
    std::uint64_t target_lots,
    std::span<const ChildSlice> slices,
    std::span<const lowlatency::TickRecord> historical_ticks,
    const simulation::L3ReplayConfig& replay_config) noexcept {
    try {
        if (target_lots == 0) {
            return Result<StrategyTcaRow>::failure(ErrorCode::invalid_range, "paper_tca.target_lots");
        }
        std::vector<simulation::StrategyCommand> cmds;
        cmds.reserve(slices.size());
        for (const auto& s : slices) {
            cmds.push_back(simulation::StrategyCommand{
                simulation::StrategyCommand::Kind::submit,
                s.decision_time.value(),
                s.order
            });
        }

        auto replay = simulation::run_l3_replay(historical_ticks, cmds, replay_config);
        if (!replay) {
            return Result<StrategyTcaRow>::failure(replay.error.code, replay.error.field, replay.error.index);
        }
        const auto& sum = *replay.data;

        StrategyTcaRow row;
        row.strategy_name = std::string(strategy_name);
        row.paper_simulated = true;
        row.conserved = sum.conserved();
        row.target_lots = target_lots;
        row.filled_lots = sum.filled_lots;
        row.unfilled_lots = target_lots > sum.filled_lots ? (target_lots - sum.filled_lots) : 0;
        row.aggressive_lots = sum.aggressive_filled_lots;
        row.passive_lots = sum.passive_filled_lots;

        if (!sum.fills.empty()) {
            // Arrival midpoint from the earliest fill with an available two-sided midpoint.
            for (const auto& f : sum.fills) {
                if (f.mid_at_fill.value) {
                    row.arrival_mid = fraction_to_double(*f.mid_at_fill.value);
                    break;
                }
            }
            double notional = 0.0;
            std::uint64_t vol = 0;
            double mk_sum = 0.0;
            std::size_t mk_n = 0;
            for (const auto& f : sum.fills) {
                notional += static_cast<double>(f.price_ticks.value()) * static_cast<double>(f.quantity.value());
                vol += f.quantity.value();
                if (!f.markouts.empty() && f.markouts[0].markout_ticks.value) {
                    mk_sum += fraction_to_double(*f.markouts[0].markout_ticks.value);
                    ++mk_n;
                }
            }
            if (vol > 0) {
                row.execution_vwap = notional / static_cast<double>(vol);
                if (row.arrival_mid && *row.arrival_mid > 0.0) {
                    const double sign = side == Side::buy ? 1.0 : -1.0;
                    const double is_ticks = sign * (*row.execution_vwap - *row.arrival_mid);
                    row.implementation_shortfall_ticks = is_ticks;
                    row.implementation_shortfall_bps = (is_ticks / *row.arrival_mid) * 10000.0;
                }
            }
            if (mk_n > 0) {
                row.mean_first_horizon_markout = mk_sum / static_cast<double>(mk_n);
            }
        }

        return Result<StrategyTcaRow>::success(std::move(row));
    } catch (...) {
        return Result<StrategyTcaRow>::failure(ErrorCode::resource_exhausted, "paper_tca.allocation");
    }
}

} // namespace gig::execution
