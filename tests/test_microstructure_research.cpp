#include <cmath>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>
#include "fixtures/synthetic/book_events.hpp"
#include "gig/analytics/microstructure_research.hpp"

using namespace gig;
using namespace gig::analytics;
using gig::fixtures::take;

namespace {
std::size_t checks = 0;
void check(bool ok, const char* what) {
    ++checks;
    if (!ok) throw std::runtime_error(std::string("microstructure assertion #") + std::to_string(checks) + ": " + what);
}
bool approx(double a, double b, double eps = 1e-9) { return std::fabs(a - b) <= eps; }

void test_multi_level_ofi() {
    // 2-level snapshots:
    // t=100: L1 bid 100x10 / ask 102x10, L2 bid 99x20 / ask 103x20
    // t=200: L1 bid rises to 101x15 (+15), ask unchanged at 102x8 (-(-2) = +2) -> L1 OFI = +17
    //        L2 bid unchanged 99x25 (+5), ask rises to 104x30 (-(-20) = +20)   -> L2 OFI = +25
    // weighted = 17/1 + 25/2 = 29.5
    std::vector<MultiLevelSnapshot> snaps{
        {100, {{100, 10, 102, 10}, {99, 20, 103, 20}}},
        {200, {{101, 15, 102, 8}, {99, 25, 104, 30}}},
    };
    const auto res = take(multi_level_ofi(snaps, 2));
    check(res.depth == 2 && res.points.size() == 1, "one OFI point at depth 2");
    check(res.points[0].level_ofi[0] == 17, "L1 OFI == +17");
    check(res.points[0].level_ofi[1] == 25, "L2 OFI == +25");
    check(approx(res.points[0].weighted_ofi, 29.5), "weighted OFI == 29.5");
    check(res.cumulative_level_ofi[0] == 17 && res.cumulative_level_ofi[1] == 25, "cumulative OFI matches");
    check(!multi_level_ofi(snaps, 0), "zero depth rejected");
    check(!multi_level_ofi(snaps, 3), "depth exceeding levels rejected");
}

void test_markout_grid() {
    // Midpoint trajectory: t=0: 100.0, t=100: 100.0, t=200: 101.0, t=500: 102.0
    std::vector<MidpointSample> mids{
        {0, 100.0}, {100, 100.0}, {200, 101.0}, {500, 102.0}
    };
    // 2 buyer-initiated trades at t=100, px=100.5 (qty 10 and qty 30):
    //   eff_spread = 2 * (+1) * (100.5 - 100.0) = 1.0
    //   at h=100 (t=200, mid=101.0): realized = 2*(100.5 - 101.0) = -1.0, impact = 2*(101.0 - 100.0) = 2.0, markout = +0.5
    //   at h=400 (t=500, mid=102.0): realized = -3.0, impact = 4.0, markout = +1.5
    //   at h=1000 (t=1100 > 500): pending_trades == 2
    std::vector<SignedTradeSample> trades{
        {100, 100.5, 10, +1},
        {100, 100.5, 30, +1},
    };
    std::vector<std::int64_t> horizons{100, 400, 1000};
    const auto grid = take(markout_grid(trades, mids, horizons));
    check(grid.size() == 3, "three horizons");
    check(grid[0].evaluated_trades == 2 && grid[0].pending_trades == 0, "h=100 evaluated");
    check(approx(grid[0].mean_effective_spread, 1.0), "effective spread == 1.0");
    check(approx(grid[0].mean_realized_spread, -1.0), "realized spread(100) == -1.0");
    check(approx(grid[0].mean_price_impact, 2.0), "price impact(100) == 2.0");
    check(approx(grid[0].mean_effective_spread, grid[0].mean_realized_spread + grid[0].mean_price_impact), "eff == real + impact");
    check(approx(grid[0].mean_markout, 0.5) && approx(grid[0].vwap_markout, 0.5), "markout(100) == 0.5");
    check(approx(grid[1].mean_markout, 1.5), "markout(400) == 1.5");
    check(grid[2].evaluated_trades == 0 && grid[2].pending_trades == 2, "h=1000 pending");
}

void test_vpin() {
    // Bucket volume = 100, window = 2 buckets.
    // Trade 1: buy 150 -> Bucket 1 (100B, 0S, |imb|=100), carry 50B
    // Trade 2: sell 50 -> Bucket 2 (50B, 50S, |imb|=0)
    // Trade 3: sell 100 -> Bucket 3 (0B, 100S, |imb|=100)
    // Rolling window=2 VPIN:
    //   after B2: (100 + 0) / 200 = 0.5
    //   after B3: (0 + 100) / 200 = 0.5
    std::vector<SignedTradeSample> trades{
        {100, 100.0, 150, +1},
        {200, 100.0, 50, -1},
        {300, 99.5, 100, -1},
    };
    const auto res = take(calculate_vpin(trades, 100, 2));
    check(res.buckets.size() == 3, "three full volume buckets");
    check(res.buckets[0].abs_imbalance == 100 && res.buckets[1].abs_imbalance == 0 && res.buckets[2].abs_imbalance == 100, "exact bucket imbalances");
    check(res.series.size() == 2, "two rolling VPIN points");
    check(approx(res.series[0], 0.5) && approx(res.series[1], 0.5), "rolling VPIN == 0.5");
    check(res.latest_vpin && approx(*res.latest_vpin, 0.5), "latest VPIN == 0.5");
    check(!calculate_vpin(trades, 0, 2) && !calculate_vpin(trades, 100, 0), "invalid params rejected");
}

void test_kyle_lambda() {
    // Noisy linear relationship: dP = 0.2 + 0.05 * S + small noise
    std::vector<RegressionObservation> obs{
        {-20.0, -0.78}, {-10.0, -0.32}, {0.0, 0.21}, {10.0, 0.69}, {20.0, 1.22}, {30.0, 1.68}
    };
    const auto res = take(kyle_lambda(obs));
    check(res.observations == 6, "six observations");
    check(approx(res.lambda, 0.05, 0.002), "lambda ~ 0.05");
    check(approx(res.alpha, 0.20, 0.03), "alpha ~ 0.20");
    check(res.r_squared > 0.99, "high R^2");
    check(res.t_stat > 20.0 && res.p_value < 1e-6, "statistically significant positive lambda");
    // Degenerate zero-variance X rejected
    std::vector<RegressionObservation> flat{{1.0, 0.1}, {1.0, 0.2}, {1.0, 0.3}};
    check(!kyle_lambda(flat), "zero-variance flow rejected");
}

void test_amihud() {
    std::vector<AmihudObservation> obs{
        {0.01, 1000.0}, // 1e-5
        {0.02, 1000.0}, // 2e-5
        {0.03, 1000.0}, // 3e-5
    };
    const auto res = take(amihud_illiquidity(obs));
    check(res.observations == 3, "three observations");
    check(approx(res.illiquidity, 2e-5), "mean Amihud == 2e-5");
    check(res.std_error > 0.0 && res.t_stat > 3.0, "positive SE and t-stat");
    check(!amihud_illiquidity({}), "empty rejected");
}
} // namespace

int main(int argc, char** argv) {
    try {
        const std::string_view group = argc == 2 ? argv[1] : "";
        if (group == "multi_level_ofi") test_multi_level_ofi();
        else if (group == "markout_grid") test_markout_grid();
        else if (group == "vpin") test_vpin();
        else if (group == "kyle_lambda") test_kyle_lambda();
        else if (group == "amihud") test_amihud();
        else { std::cerr << "unknown group\n"; return 1; }
        std::cout << "PASS: " << group << ", " << checks << " checks\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
