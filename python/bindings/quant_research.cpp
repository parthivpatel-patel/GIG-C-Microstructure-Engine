#include "wire.hpp"
#include <pybind11/stl.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <vector>
#include "gig/analytics/microstructure_research.hpp"
#include "gig/execution/almgren_chriss.hpp"
#include "gig/simulation/l3_replay_simulator.hpp"

namespace gig::python {
namespace {

using gig::lowlatency::TickKind;
using gig::lowlatency::TickRecord;
using gig::lowlatency::TickSide;

template<class T, std::integral I>
T make_scalar(I value, const char* field) {
    auto r = T::make(value);
    if (!r) bad(r.error.code, field);
    return *r.data;
}

Identity make_id(std::string_view text) {
    auto r = Identity::make(text);
    if (!r) bad(r.error.code, "quant.identity");
    return *r.data;
}

InstrumentRules default_quant_rules() {
    return {
        make_scalar<InstrumentId>(1, "rules.instrument"),
        make_scalar<VenueId>(1, "rules.venue"),
        make_scalar<PriceTicks>(1, "rules.min_price"),
        make_scalar<PriceTicks>(1'000'000'000, "rules.max_price"),
        make_scalar<QuantityLots>(1'000'000'000, "rules.max_qty"),
        {1, 100},
        {1, 1}
    };
}

py::dict tca_row_to_dict(const execution::StrategyTcaRow& r) {
    py::dict d;
    d["strategy_name"] = r.strategy_name;
    d["paper_simulated"] = r.paper_simulated;
    d["conserved"] = r.conserved;
    d["target_lots"] = r.target_lots;
    d["filled_lots"] = r.filled_lots;
    d["unfilled_lots"] = r.unfilled_lots;
    d["aggressive_lots"] = r.aggressive_lots;
    d["passive_lots"] = r.passive_lots;
    d["arrival_mid"] = r.arrival_mid ? py::cast(*r.arrival_mid) : py::none();
    d["execution_vwap"] = r.execution_vwap ? py::cast(*r.execution_vwap) : py::none();
    d["implementation_shortfall_ticks"] = r.implementation_shortfall_ticks ? py::cast(*r.implementation_shortfall_ticks) : py::none();
    d["implementation_shortfall_bps"] = r.implementation_shortfall_bps ? py::cast(*r.implementation_shortfall_bps) : py::none();
    d["mean_first_horizon_markout"] = r.mean_first_horizon_markout ? py::cast(*r.mean_first_horizon_markout) : py::none();
    return d;
}

std::vector<TickRecord> build_drifting_l3_tape(std::uint32_t bins, std::int64_t drift_ticks, std::uint64_t depth_per_step) {
    std::vector<TickRecord> ticks;
    const std::size_t steps = static_cast<std::size_t>(bins) + 2;
    ticks.reserve(steps * 4);
    std::uint64_t seq = 0;
    std::uint64_t oid = 1;
    std::uint64_t prev_bid_oid = 0, prev_ask_oid = 0;
    std::int64_t prev_bid_px = 0, prev_ask_px = 0;

    for (std::size_t s = 0; s < steps; ++s) {
        const std::int64_t t_ns = static_cast<std::int64_t>(s) * 1'000'000; // 1 ms per step
        const std::int64_t shift = (drift_ticks * static_cast<std::int64_t>(s)) / static_cast<std::int64_t>(std::max<std::size_t>(1, bins));
        const std::int64_t bid_px = 10'000 + shift;
        const std::int64_t ask_px = 10'002 + shift;

        if (prev_bid_oid != 0) {
            ticks.push_back(TickRecord{t_ns, ++seq, prev_bid_oid, prev_bid_px, depth_per_step, TickKind::cancel, TickSide::buy, {}});
            ticks.push_back(TickRecord{t_ns, ++seq, prev_ask_oid, prev_ask_px, depth_per_step, TickKind::cancel, TickSide::sell, {}});
        }
        prev_bid_oid = oid++;
        prev_ask_oid = oid++;
        prev_bid_px = bid_px;
        prev_ask_px = ask_px;
        ticks.push_back(TickRecord{t_ns, ++seq, prev_bid_oid, bid_px, depth_per_step, TickKind::add, TickSide::buy, {}});
        ticks.push_back(TickRecord{t_ns, ++seq, prev_ask_oid, ask_px, depth_per_step, TickKind::add, TickSide::sell, {}});
    }
    return ticks;
}

} // namespace

void bind_quant_research(py::module_& m) {
    m.def("quant_almgren_chriss", [](std::uint64_t target_lots, std::uint32_t bins,
                                     double volatility, double temporary_impact, double permanent_impact,
                                     double risk_aversion, double half_spread,
                                     std::int64_t entry_latency_ns, std::int64_t drift_ticks) {
        return api([&]() -> py::object {
            if (target_lots == 0 || target_lots > 10'000'000) bad(ErrorCode::invalid_range, "quant.target_lots");
            if (bins == 0 || bins > 64) bad(ErrorCode::invalid_range, "quant.bins");
            if (entry_latency_ns < 0 || entry_latency_ns > 10'000'000) bad(ErrorCode::invalid_range, "quant.entry_latency_ns");
            if (drift_ticks < -500 || drift_ticks > 500) bad(ErrorCode::invalid_range, "quant.drift_ticks");

            execution::PlanConfig cfg{
                make_id("quant-ac-run"),
                make_id("quant-ac-assumptions"),
                default_quant_rules(),
                Side::buy,
                make_scalar<PriceTicks>(20'000, "quant.limit"),
                make_scalar<QuantityLots>(target_lots, "quant.target"),
                make_scalar<QuantityLots>(target_lots, "quant.inventory_limit"),
                make_scalar<QuantityLots>(target_lots, "quant.max_child"),
                make_scalar<SimulationTime>(10'000, "quant.start"),
                make_scalar<SimulationTime>(static_cast<std::int64_t>(bins) * 1'000'000, "quant.end"),
                bins,
                make_scalar<OrderId>(100'000, "quant.first_child_id"),
                simulation::TimeInForce::ioc,
                false
            };

            execution::AlmgrenChrissParams params{volatility, temporary_impact, permanent_impact, risk_aversion, half_spread};
            const auto plan = take(execution::almgren_chriss(cfg, params));

            const std::array<double, 9> lambda_grid{0.0, 0.0005, 0.002, 0.005, 0.01, 0.025, 0.05, 0.15, 0.5};
            const auto frontier = take(execution::almgren_chriss_frontier(cfg, params, lambda_grid));

            // Run comparative paper-trading L3 replay (TWAP vs Almgren-Chriss) on identical tape.
            const auto ticks = build_drifting_l3_tape(bins, drift_ticks, target_lots * 2);
            const auto twap_sched = take(execution::twap(cfg));
            simulation::L3ReplayConfig rcfg;
            rcfg.seed = 42;
            rcfg.entry_latency = {make_scalar<Duration>(entry_latency_ns, "quant.latency"), make_scalar<Duration>(0, "quant.jitter")};
            rcfg.markout_horizons_ns = {500'000};

            const auto twap_tca = take(execution::evaluate_paper_schedule("TWAP", Side::buy, target_lots, twap_sched.children(), ticks, rcfg));
            const auto ac_tca = take(execution::evaluate_paper_schedule("Almgren-Chriss", Side::buy, target_lots, plan.children, ticks, rcfg));

            py::dict out;
            out["schema"] = "gig.quant.almgren_chriss.v1";
            out["origin"] = "HISTORICAL_SYNTHETIC";
            out["paper_simulated"] = true;

            py::dict pdict;
            pdict["kappa"] = plan.kappa;
            pdict["expected_cost_ticks"] = plan.expected_cost_ticks;
            pdict["cost_variance_ticks2"] = plan.cost_variance_ticks2;
            pdict["cost_std_ticks"] = plan.cost_std_ticks;
            pdict["bin_lots"] = plan.bin_lots;
            pdict["remaining_profile"] = plan.remaining_profile;
            out["plan"] = std::move(pdict);

            py::list flist;
            for (const auto& pt : frontier) {
                py::dict fd;
                fd["risk_aversion"] = pt.risk_aversion;
                fd["expected_cost_ticks"] = pt.expected_cost_ticks;
                fd["cost_std_ticks"] = pt.cost_std_ticks;
                fd["first_bin_fraction"] = pt.first_bin_fraction;
                flist.append(std::move(fd));
            }
            out["frontier"] = std::move(flist);

            py::list tca_list;
            tca_list.append(tca_row_to_dict(twap_tca));
            tca_list.append(tca_row_to_dict(ac_tca));
            out["tca_comparison"] = std::move(tca_list);
            return out;
        });
    });

    m.def("quant_microstructure_lab", [](std::uint32_t steps, std::uint64_t seed,
                                         std::uint64_t bucket_volume, std::size_t vpin_window, std::size_t ofi_depth) {
        return api([&]() -> py::object {
            if (steps < 20 || steps > 2000) bad(ErrorCode::invalid_range, "quant.steps");
            if (seed == 0) bad(ErrorCode::invalid_range, "quant.seed");
            if (bucket_volume == 0 || bucket_volume > 1'000'000) bad(ErrorCode::invalid_range, "quant.bucket_volume");
            if (vpin_window == 0 || vpin_window > 100) bad(ErrorCode::invalid_range, "quant.vpin_window");
            if (ofi_depth == 0 || ofi_depth > 10) bad(ErrorCode::invalid_range, "quant.ofi_depth");

            std::uint64_t rng = seed;
            const auto next_u64 = [&]() { rng ^= rng << 13U; rng ^= rng >> 7U; rng ^= rng << 17U; return rng; };

            std::vector<analytics::MultiLevelSnapshot> snaps;
            std::vector<analytics::MidpointSample> mids;
            std::vector<analytics::SignedTradeSample> trades;
            std::vector<analytics::RegressionObservation> reg_obs;
            std::vector<analytics::AmihudObservation> amihud_obs;
            snaps.reserve(steps);
            mids.reserve(steps);
            trades.reserve(steps);

            std::int64_t mid_ticks = 100'000;
            std::int64_t bar_flow = 0;
            std::uint64_t bar_vol = 0;
            std::int64_t bar_start_mid = mid_ticks;

            for (std::uint32_t i = 0; i < steps; ++i) {
                const std::int64_t t_ns = static_cast<std::int64_t>(i) * 20'000'000; // 20 ms spacing
                const auto r1 = next_u64();
                const std::int8_t sign = (r1 % 100) < (i > steps / 2 ? 62U : 48U) ? 1 : -1;
                const std::uint64_t qty = 10 + (next_u64() % 90);

                // Signed flow slightly moves midpoint (informed impact + noise).
                const std::int64_t noise = static_cast<std::int64_t>(next_u64() % 3) - 1;
                const std::int64_t impact = sign * (qty > 55 ? 2 : 1);
                mid_ticks += impact + noise;

                analytics::MultiLevelSnapshot snap;
                snap.timestamp_ns = t_ns;
                snap.levels.reserve(ofi_depth);
                for (std::size_t l = 0; l < ofi_depth; ++l) {
                    const std::int64_t off = static_cast<std::int64_t>(l) + 1;
                    const std::uint64_t bq = 40 + (next_u64() % 120) + (sign > 0 ? 20 : 0);
                    const std::uint64_t aq = 40 + (next_u64() % 120) + (sign < 0 ? 20 : 0);
                    snap.levels.push_back(analytics::LevelQuote{mid_ticks - off, bq, mid_ticks + off, aq});
                }
                snaps.push_back(std::move(snap));
                mids.push_back(analytics::MidpointSample{t_ns, static_cast<double>(mid_ticks)});

                const double trade_px = static_cast<double>(mid_ticks + (sign > 0 ? 1 : -1));
                trades.push_back(analytics::SignedTradeSample{t_ns, trade_px, qty, sign});

                bar_flow += static_cast<std::int64_t>(sign) * static_cast<std::int64_t>(qty);
                bar_vol += qty;
                if ((i + 1) % 10 == 0) {
                    const double dp = static_cast<double>(mid_ticks - bar_start_mid);
                    reg_obs.push_back(analytics::RegressionObservation{static_cast<double>(bar_flow), dp});
                    const double ret = std::fabs(dp) / std::max(1.0, static_cast<double>(bar_start_mid));
                    const double dvol = static_cast<double>(bar_vol) * static_cast<double>(mid_ticks) / 100.0;
                    amihud_obs.push_back(analytics::AmihudObservation{ret, std::max(1.0, dvol)});
                    bar_flow = 0;
                    bar_vol = 0;
                    bar_start_mid = mid_ticks;
                }
            }

            const auto ofi = take(analytics::multi_level_ofi(snaps, ofi_depth));
            const std::array<std::int64_t, 4> horizons{20'000'000, 100'000'000, 500'000'000, 1'000'000'000};
            const auto mk = take(analytics::markout_grid(trades, mids, horizons));
            const auto vpin = take(analytics::calculate_vpin(trades, bucket_volume, vpin_window));
            const auto kyle = take(analytics::kyle_lambda(reg_obs));
            const auto amihud = take(analytics::amihud_illiquidity(amihud_obs));

            py::dict out;
            out["schema"] = "gig.quant.microstructure_lab.v1";
            out["origin"] = "HISTORICAL_SYNTHETIC";
            out["steps"] = steps;

            py::dict ofi_d;
            ofi_d["depth"] = ofi.depth;
            ofi_d["cumulative_level_ofi"] = ofi.cumulative_level_ofi;
            ofi_d["total_weighted_ofi"] = ofi.total_weighted_ofi;
            out["multi_level_ofi"] = std::move(ofi_d);

            py::list mk_list;
            for (const auto& h : mk) {
                py::dict hd;
                hd["horizon_ms"] = static_cast<double>(h.horizon_ns) / 1e6;
                hd["evaluated_trades"] = h.evaluated_trades;
                hd["pending_trades"] = h.pending_trades;
                hd["mean_effective_spread"] = h.mean_effective_spread;
                hd["mean_realized_spread"] = h.mean_realized_spread;
                hd["mean_price_impact"] = h.mean_price_impact;
                hd["mean_markout"] = h.mean_markout;
                hd["vwap_markout"] = h.vwap_markout;
                hd["std_error"] = h.markout_std_error;
                hd["t_stat"] = h.markout_t_stat;
                hd["p_value"] = h.markout_p_value;
                mk_list.append(std::move(hd));
            }
            out["markout_grid"] = std::move(mk_list);

            py::dict vpin_d;
            vpin_d["bucket_volume"] = vpin.bucket_volume;
            vpin_d["window_buckets"] = vpin.window_buckets;
            vpin_d["bucket_count"] = vpin.buckets.size();
            vpin_d["series"] = vpin.series;
            vpin_d["latest_vpin"] = vpin.latest_vpin ? py::cast(*vpin.latest_vpin) : py::none();
            vpin_d["mean_vpin"] = vpin.mean_vpin ? py::cast(*vpin.mean_vpin) : py::none();
            vpin_d["max_vpin"] = vpin.max_vpin ? py::cast(*vpin.max_vpin) : py::none();
            out["vpin"] = std::move(vpin_d);

            py::dict kyle_d;
            kyle_d["observations"] = kyle.observations;
            kyle_d["alpha"] = kyle.alpha;
            kyle_d["lambda"] = kyle.lambda;
            kyle_d["r_squared"] = kyle.r_squared;
            kyle_d["std_error"] = kyle.std_error;
            kyle_d["t_stat"] = kyle.t_stat;
            kyle_d["p_value"] = kyle.p_value;
            out["kyle_lambda"] = std::move(kyle_d);

            py::dict ami_d;
            ami_d["observations"] = amihud.observations;
            ami_d["illiquidity"] = amihud.illiquidity;
            ami_d["std_error"] = amihud.std_error;
            ami_d["t_stat"] = amihud.t_stat;
            out["amihud"] = std::move(ami_d);

            return out;
        });
    });
}

} // namespace gig::python
