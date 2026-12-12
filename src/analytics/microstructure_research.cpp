#include "gig/analytics/microstructure_research.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>

namespace gig::analytics {
namespace {

double two_sided_normal_p(double t) noexcept {
    if (!std::isfinite(t)) return 0.0;
    const double z = std::fabs(t);
    return std::erfc(z / std::sqrt(2.0));
}

// Binary search for latest midpoint with timestamp_ns <= target_ns.
std::optional<double> latest_midpoint_at_or_before(
    std::span<const MidpointSample> mids,
    std::int64_t target_ns) noexcept {
    if (mids.empty() || mids.front().timestamp_ns > target_ns) return std::nullopt;
    auto it = std::upper_bound(mids.begin(), mids.end(), target_ns,
        [](std::int64_t t, const MidpointSample& s) { return t < s.timestamp_ns; });
    if (it == mids.begin()) return std::nullopt;
    --it;
    return it->midpoint;
}

} // namespace

Result<MultiLevelOfiResult> multi_level_ofi(
    std::span<const MultiLevelSnapshot> snapshots,
    std::size_t depth) noexcept {
    try {
        if (depth == 0) {
            return Result<MultiLevelOfiResult>::failure(ErrorCode::invalid_range, "microstructure.ofi.depth");
        }
        if (snapshots.size() < 2) {
            return Result<MultiLevelOfiResult>::failure(ErrorCode::invalid_range, "microstructure.ofi.snapshots");
        }
        for (std::size_t i = 0; i < snapshots.size(); ++i) {
            if (snapshots[i].levels.size() < depth) {
                return Result<MultiLevelOfiResult>::failure(ErrorCode::invalid_range, "microstructure.ofi.levels", i);
            }
            if (i > 0 && snapshots[i].timestamp_ns < snapshots[i - 1].timestamp_ns) {
                return Result<MultiLevelOfiResult>::failure(ErrorCode::ordering_error, "microstructure.ofi.timestamp", i);
            }
        }

        MultiLevelOfiResult out;
        out.depth = depth;
        out.cumulative_level_ofi.assign(depth, 0);
        out.points.reserve(snapshots.size() - 1);

        for (std::size_t i = 1; i < snapshots.size(); ++i) {
            const auto& prev = snapshots[i - 1];
            const auto& curr = snapshots[i];
            MultiLevelOfiPoint pt;
            pt.timestamp_ns = curr.timestamp_ns;
            pt.level_ofi.resize(depth, 0);
            double wsum = 0.0;
            for (std::size_t l = 0; l < depth; ++l) {
                const auto& p = prev.levels[l];
                const auto& c = curr.levels[l];
                std::int64_t bid_flow = 0;
                if (c.bid_price > p.bid_price) bid_flow = static_cast<std::int64_t>(c.bid_qty);
                else if (c.bid_price == p.bid_price) bid_flow = static_cast<std::int64_t>(c.bid_qty) - static_cast<std::int64_t>(p.bid_qty);
                else bid_flow = -static_cast<std::int64_t>(p.bid_qty);

                std::int64_t ask_flow = 0;
                if (c.ask_price < p.ask_price) ask_flow = static_cast<std::int64_t>(c.ask_qty);
                else if (c.ask_price == p.ask_price) ask_flow = static_cast<std::int64_t>(c.ask_qty) - static_cast<std::int64_t>(p.ask_qty);
                else ask_flow = -static_cast<std::int64_t>(p.ask_qty);

                const std::int64_t ofi = bid_flow - ask_flow;
                pt.level_ofi[l] = ofi;
                out.cumulative_level_ofi[l] += ofi;
                wsum += static_cast<double>(ofi) / static_cast<double>(l + 1);
            }
            pt.weighted_ofi = wsum;
            out.total_weighted_ofi += wsum;
            out.points.push_back(std::move(pt));
        }

        return Result<MultiLevelOfiResult>::success(std::move(out));
    } catch (...) {
        return Result<MultiLevelOfiResult>::failure(ErrorCode::resource_exhausted, "microstructure.ofi.allocation");
    }
}

Result<std::vector<HorizonSummary>> markout_grid(
    std::span<const SignedTradeSample> trades,
    std::span<const MidpointSample> midpoints,
    std::span<const std::int64_t> horizons_ns) noexcept {
    try {
        if (horizons_ns.empty()) {
            return Result<std::vector<HorizonSummary>>::failure(ErrorCode::invalid_range, "microstructure.markout.horizons");
        }
        std::int64_t prev_h = 0;
        for (std::size_t i = 0; i < horizons_ns.size(); ++i) {
            if (horizons_ns[i] <= prev_h) {
                return Result<std::vector<HorizonSummary>>::failure(ErrorCode::invalid_range, "microstructure.markout.horizons", i);
            }
            prev_h = horizons_ns[i];
        }
        for (std::size_t i = 1; i < midpoints.size(); ++i) {
            if (midpoints[i].timestamp_ns < midpoints[i - 1].timestamp_ns) {
                return Result<std::vector<HorizonSummary>>::failure(ErrorCode::ordering_error, "microstructure.markout.midpoints", i);
            }
        }
        for (std::size_t i = 0; i < trades.size(); ++i) {
            if (trades[i].sign != 1 && trades[i].sign != -1) {
                return Result<std::vector<HorizonSummary>>::failure(ErrorCode::invalid_range, "microstructure.markout.sign", i);
            }
            if (trades[i].quantity == 0) {
                return Result<std::vector<HorizonSummary>>::failure(ErrorCode::invalid_range, "microstructure.markout.quantity", i);
            }
        }

        const std::int64_t last_mid_ns = midpoints.empty() ? std::numeric_limits<std::int64_t>::min() : midpoints.back().timestamp_ns;
        std::vector<HorizonSummary> out;
        out.reserve(horizons_ns.size());

        for (const auto h : horizons_ns) {
            HorizonSummary hs;
            hs.horizon_ns = h;
            double sum_eff = 0.0, sum_real = 0.0, sum_imp = 0.0, sum_mk = 0.0, sum_mk_vol = 0.0;
            std::uint64_t total_vol = 0;
            std::vector<double> markouts;
            markouts.reserve(trades.size());

            for (const auto& tr : trades) {
                const auto m0 = latest_midpoint_at_or_before(midpoints, tr.timestamp_ns);
                if (!m0 || tr.timestamp_ns > std::numeric_limits<std::int64_t>::max() - h) {
                    ++hs.pending_trades;
                    continue;
                }
                const auto target_ns = tr.timestamp_ns + h;
                if (target_ns > last_mid_ns) {
                    ++hs.pending_trades;
                    continue;
                }
                const auto mh = latest_midpoint_at_or_before(midpoints, target_ns);
                if (!mh) {
                    ++hs.pending_trades;
                    continue;
                }
                const double s = static_cast<double>(tr.sign);
                const double eff = 2.0 * s * (tr.price - *m0);
                const double real = 2.0 * s * (tr.price - *mh);
                const double imp = 2.0 * s * (*mh - *m0);
                const double mk = s * (*mh - tr.price);

                sum_eff += eff;
                sum_real += real;
                sum_imp += imp;
                sum_mk += mk;
                sum_mk_vol += mk * static_cast<double>(tr.quantity);
                total_vol += tr.quantity;
                markouts.push_back(mk);
                ++hs.evaluated_trades;
            }

            if (hs.evaluated_trades > 0) {
                const double n = static_cast<double>(hs.evaluated_trades);
                hs.mean_effective_spread = sum_eff / n;
                hs.mean_realized_spread = sum_real / n;
                hs.mean_price_impact = sum_imp / n;
                hs.mean_markout = sum_mk / n;
                hs.vwap_markout = total_vol > 0 ? (sum_mk_vol / static_cast<double>(total_vol)) : 0.0;
                if (hs.evaluated_trades >= 2) {
                    double ss = 0.0;
                    for (double v : markouts) {
                        const double d = v - hs.mean_markout;
                        ss += d * d;
                    }
                    const double var = ss / static_cast<double>(hs.evaluated_trades - 1);
                    hs.markout_std_error = std::sqrt(var / n);
                    if (hs.markout_std_error > 0.0) {
                        hs.markout_t_stat = hs.mean_markout / hs.markout_std_error;
                        hs.markout_p_value = two_sided_normal_p(hs.markout_t_stat);
                    }
                }
            }
            out.push_back(hs);
        }

        return Result<std::vector<HorizonSummary>>::success(std::move(out));
    } catch (...) {
        return Result<std::vector<HorizonSummary>>::failure(ErrorCode::resource_exhausted, "microstructure.markout.allocation");
    }
}

Result<VpinResult> calculate_vpin(
    std::span<const SignedTradeSample> trades,
    std::uint64_t bucket_volume,
    std::size_t window_buckets) noexcept {
    try {
        if (bucket_volume == 0) {
            return Result<VpinResult>::failure(ErrorCode::invalid_range, "microstructure.vpin.bucket_volume");
        }
        if (window_buckets == 0) {
            return Result<VpinResult>::failure(ErrorCode::invalid_range, "microstructure.vpin.window_buckets");
        }
        for (std::size_t i = 0; i < trades.size(); ++i) {
            if (trades[i].sign != 1 && trades[i].sign != -1) {
                return Result<VpinResult>::failure(ErrorCode::invalid_range, "microstructure.vpin.sign", i);
            }
            if (trades[i].quantity == 0) {
                return Result<VpinResult>::failure(ErrorCode::invalid_range, "microstructure.vpin.quantity", i);
            }
            if (i > 0 && trades[i].timestamp_ns < trades[i - 1].timestamp_ns) {
                return Result<VpinResult>::failure(ErrorCode::ordering_error, "microstructure.vpin.timestamp", i);
            }
        }

        VpinResult out;
        out.bucket_volume = bucket_volume;
        out.window_buckets = window_buckets;

        std::uint64_t cur_buy = 0, cur_sell = 0, cur_fill = 0;
        for (const auto& tr : trades) {
            std::uint64_t rem = tr.quantity;
            while (rem > 0) {
                const std::uint64_t space = bucket_volume - cur_fill;
                const std::uint64_t take = std::min(rem, space);
                if (tr.sign > 0) cur_buy += take;
                else cur_sell += take;
                cur_fill += take;
                rem -= take;
                if (cur_fill == bucket_volume) {
                    const std::uint64_t imb = cur_buy >= cur_sell ? (cur_buy - cur_sell) : (cur_sell - cur_buy);
                    out.buckets.push_back(VpinBucket{tr.timestamp_ns, cur_buy, cur_sell, imb});
                    cur_buy = 0;
                    cur_sell = 0;
                    cur_fill = 0;
                }
            }
        }

        if (out.buckets.size() >= window_buckets) {
            const double denom = static_cast<double>(window_buckets) * static_cast<double>(bucket_volume);
            std::uint64_t rolling_imb = 0;
            out.series.reserve(out.buckets.size() - window_buckets + 1);
            double sum_vpin = 0.0;
            double max_vpin = 0.0;
            for (std::size_t i = 0; i < out.buckets.size(); ++i) {
                rolling_imb += out.buckets[i].abs_imbalance;
                if (i >= window_buckets) {
                    rolling_imb -= out.buckets[i - window_buckets].abs_imbalance;
                }
                if (i + 1 >= window_buckets) {
                    const double v = static_cast<double>(rolling_imb) / denom;
                    out.series.push_back(v);
                    sum_vpin += v;
                    if (v > max_vpin) max_vpin = v;
                }
            }
            out.latest_vpin = out.series.back();
            out.mean_vpin = sum_vpin / static_cast<double>(out.series.size());
            out.max_vpin = max_vpin;
        }

        return Result<VpinResult>::success(std::move(out));
    } catch (...) {
        return Result<VpinResult>::failure(ErrorCode::resource_exhausted, "microstructure.vpin.allocation");
    }
}

Result<KyleLambdaResult> kyle_lambda(std::span<const RegressionObservation> observations) noexcept {
    if (observations.size() < 3) {
        return Result<KyleLambdaResult>::failure(ErrorCode::invalid_range, "microstructure.kyle_lambda.observations");
    }
    const double n = static_cast<double>(observations.size());
    double sum_x = 0.0, sum_y = 0.0;
    for (const auto& o : observations) {
        if (!std::isfinite(o.signed_flow) || !std::isfinite(o.price_change)) {
            return Result<KyleLambdaResult>::failure(ErrorCode::invalid_range, "microstructure.kyle_lambda.nonfinite");
        }
        sum_x += o.signed_flow;
        sum_y += o.price_change;
    }
    const double mean_x = sum_x / n;
    const double mean_y = sum_y / n;

    double sxx = 0.0, sxy = 0.0, syy = 0.0;
    for (const auto& o : observations) {
        const double dx = o.signed_flow - mean_x;
        const double dy = o.price_change - mean_y;
        sxx += dx * dx;
        sxy += dx * dy;
        syy += dy * dy;
    }
    if (sxx <= 0.0) {
        return Result<KyleLambdaResult>::failure(ErrorCode::invalid_range, "microstructure.kyle_lambda.zero_variance");
    }

    KyleLambdaResult out;
    out.observations = observations.size();
    out.lambda = sxy / sxx;
    out.alpha = mean_y - out.lambda * mean_x;

    double sse = 0.0;
    for (const auto& o : observations) {
        const double resid = o.price_change - (out.alpha + out.lambda * o.signed_flow);
        sse += resid * resid;
    }
    out.r_squared = syy > 0.0 ? std::clamp(1.0 - sse / syy, 0.0, 1.0) : 0.0;
    const double s2 = sse / static_cast<double>(observations.size() - 2);
    out.std_error = std::sqrt(s2 / sxx);
    if (out.std_error > 0.0) {
        out.t_stat = out.lambda / out.std_error;
        out.p_value = two_sided_normal_p(out.t_stat);
    } else if (out.lambda != 0.0) {
        out.t_stat = std::numeric_limits<double>::infinity() * (out.lambda > 0.0 ? 1.0 : -1.0);
        out.p_value = 0.0;
    }
    return Result<KyleLambdaResult>::success(out);
}

Result<AmihudResult> amihud_illiquidity(std::span<const AmihudObservation> observations) noexcept {
    if (observations.empty()) {
        return Result<AmihudResult>::failure(ErrorCode::invalid_range, "microstructure.amihud.observations");
    }
    double sum = 0.0;
    std::vector<double> ratios;
    try {
        ratios.reserve(observations.size());
        for (std::size_t i = 0; i < observations.size(); ++i) {
            const auto& o = observations[i];
            if (!std::isfinite(o.abs_return) || o.abs_return < 0.0 || !std::isfinite(o.dollar_volume) || o.dollar_volume <= 0.0) {
                return Result<AmihudResult>::failure(ErrorCode::invalid_range, "microstructure.amihud.values", i);
            }
            const double r = o.abs_return / o.dollar_volume;
            ratios.push_back(r);
            sum += r;
        }
    } catch (...) {
        return Result<AmihudResult>::failure(ErrorCode::resource_exhausted, "microstructure.amihud.allocation");
    }

    AmihudResult out;
    out.observations = observations.size();
    const double n = static_cast<double>(observations.size());
    out.illiquidity = sum / n;
    if (observations.size() >= 2) {
        double ss = 0.0;
        for (double r : ratios) {
            const double d = r - out.illiquidity;
            ss += d * d;
        }
        out.std_error = std::sqrt((ss / static_cast<double>(observations.size() - 1)) / n);
        if (out.std_error > 0.0) out.t_stat = out.illiquidity / out.std_error;
    }
    return Result<AmihudResult>::success(out);
}

} // namespace gig::analytics
