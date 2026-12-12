#include <array>
#include <cmath>
#include <iostream>
#include <numeric>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>
#include "fixtures/synthetic/execution.hpp"
#include "gig/execution/almgren_chriss.hpp"

using namespace gig;
using namespace gig::execution;
using namespace gig::lowlatency;
using namespace gig::fixtures;

namespace {
std::size_t checks = 0;
void check(bool ok, const char* what) {
    ++checks;
    if (!ok) throw std::runtime_error(std::string("almgren_chriss assertion #") + std::to_string(checks) + ": " + what);
}

TickRecord make_tick(std::int64_t ns, std::uint64_t seq, TickKind kind, TickSide side,
                     std::uint64_t oid, std::int64_t price, std::uint64_t qty) {
    TickRecord r{};
    r.event_ns = ns; r.sequence = seq; r.order_id = oid; r.price_ticks = price; r.quantity = qty;
    r.kind = kind; r.side = side;
    return r;
}

void trajectory_and_twap_limit() {
    auto cfg = plan_config(1000, 10);
    cfg.max_child = number<QuantityLots>(60);
    AlmgrenChrissParams p{};
    p.volatility = 2.0;
    p.temporary_impact = 0.05;
    p.permanent_impact = 0.01;
    p.risk_aversion = 0.0; // risk-neutral TWAP limit

    const auto plan = take(almgren_chriss(cfg, p));
    check(plan.kappa == 0.0, "lambda=0 gives kappa=0");
    check(plan.bin_lots.size() == 10, "10 bins");
    for (auto q : plan.bin_lots) check(q == 100, "exact uniform 100 lots per bin");
    check(plan.remaining_profile.front() == 1000 && plan.remaining_profile.back() == 0, "profile endpoints");
    std::uint64_t child_sum = 0;
    for (const auto& c : plan.children) {
        check(c.order.quantity.value() <= 60, "respects max_child");
        child_sum += c.order.quantity.value();
    }
    check(child_sum == 1000, "child slices sum exactly to target");
}

void front_loading_and_frontier() {
    auto cfg = plan_config(1000, 10);
    cfg.max_child = number<QuantityLots>(1000);
    AlmgrenChrissParams base{};
    base.volatility = 2.0;
    base.temporary_impact = 0.05;
    base.permanent_impact = 0.01;

    // Moderate risk aversion: strictly front-loaded.
    auto mod = base;
    mod.risk_aversion = 0.02;
    const auto plan = take(almgren_chriss(cfg, mod));
    check(plan.kappa > 0.0, "positive kappa");
    std::uint64_t total = 0;
    for (std::size_t i = 0; i < plan.bin_lots.size(); ++i) {
        total += plan.bin_lots[i];
        if (i > 0) check(plan.bin_lots[i] <= plan.bin_lots[i - 1], "monotonically non-increasing slices");
    }
    check(total == 1000, "exact lot conservation");
    check(plan.bin_lots.front() > 100 && plan.bin_lots.back() < 100, "front-loaded vs TWAP");

    // Extreme risk aversion (large kappa * N) must stay finite without sinh overflow.
    auto extreme = base;
    extreme.risk_aversion = 1e6;
    const auto ext_plan = take(almgren_chriss(cfg, extreme));
    check(std::isfinite(ext_plan.expected_cost_ticks) && std::isfinite(ext_plan.cost_std_ticks), "overflow-safe extreme lambda");
    check(ext_plan.bin_lots.front() == 1000, "extreme lambda executes immediately in first bin");

    // Efficient frontier: increasing lambda reduces variance while increasing expected cost.
    const std::array<double, 4> lambdas{0.0, 0.005, 0.05, 0.5};
    const auto frontier = take(almgren_chriss_frontier(cfg, base, lambdas));
    check(frontier.size() == 4, "4 frontier points");
    for (std::size_t i = 1; i < frontier.size(); ++i) {
        check(frontier[i].cost_std_ticks <= frontier[i - 1].cost_std_ticks, "higher lambda lowers cost std dev");
        check(frontier[i].expected_cost_ticks >= frontier[i - 1].expected_cost_ticks, "higher lambda raises expected impact cost");
        check(frontier[i].first_bin_fraction >= frontier[i - 1].first_bin_fraction, "higher lambda increases front-loading");
    }
}

void validation_guards() {
    auto cfg = plan_config(100, 5);
    AlmgrenChrissParams p{};
    p.volatility = 1.0;
    p.temporary_impact = 0.05;
    p.permanent_impact = 0.10; // eta_tilde = 0.05 - 0.05 = 0 -> invalid
    check(!almgren_chriss(cfg, p), "zero eta_tilde rejected");
    p.permanent_impact = 0.0;
    p.volatility = 0.0;
    check(!almgren_chriss(cfg, p), "zero volatility rejected");
    p.volatility = 1.0;
    p.risk_aversion = -0.1;
    check(!almgren_chriss(cfg, p), "negative lambda rejected");
}

void comparative_paper_tca() {
    // Upward-drifting historical L3 market from t=0 to t=1000:
    //   t=0:   bid 99,  ask 100 (200 lots)
    //   t=300: bid 101, ask 102 (200 lots)
    //   t=600: bid 104, ask 105 (200 lots)
    //   t=900: bid 107, ask 108 (200 lots)
    // A front-loaded Almgren-Chriss buy schedule should achieve a strictly lower
    // implementation shortfall than uniform TWAP during an upward price drift.
    std::vector<TickRecord> ticks{
        make_tick(0, 1, TickKind::add, TickSide::buy, 1, 99, 200),
        make_tick(0, 2, TickKind::add, TickSide::sell, 2, 100, 200),
        make_tick(300, 3, TickKind::cancel, TickSide::buy, 1, 99, 200),
        make_tick(300, 4, TickKind::cancel, TickSide::sell, 2, 100, 200),
        make_tick(300, 5, TickKind::add, TickSide::buy, 3, 101, 200),
        make_tick(300, 6, TickKind::add, TickSide::sell, 4, 102, 200),
        make_tick(600, 7, TickKind::cancel, TickSide::buy, 3, 101, 200),
        make_tick(600, 8, TickKind::cancel, TickSide::sell, 4, 102, 200),
        make_tick(600, 9, TickKind::add, TickSide::buy, 5, 104, 200),
        make_tick(600, 10, TickKind::add, TickSide::sell, 6, 105, 200),
        make_tick(900, 11, TickKind::cancel, TickSide::buy, 5, 104, 200),
        make_tick(900, 12, TickKind::cancel, TickSide::sell, 6, 105, 200),
        make_tick(900, 13, TickKind::add, TickSide::buy, 7, 107, 200),
        make_tick(900, 14, TickKind::add, TickSide::sell, 8, 108, 200),
    };

    auto cfg = plan_config(100, 4);
    cfg.start = sim_time(10);
    cfg.end = sim_time(950);
    cfg.limit = number<PriceTicks>(120);
    cfg.max_child = number<QuantityLots>(100);
    cfg.tif = simulation::TimeInForce::ioc;

    const auto twap_sched = take(twap(cfg));
    AlmgrenChrissParams ac_p{};
    ac_p.volatility = 2.0;
    ac_p.temporary_impact = 0.05;
    ac_p.permanent_impact = 0.0;
    ac_p.risk_aversion = 0.05;
    const auto ac_plan = take(almgren_chriss(cfg, ac_p));

    simulation::L3ReplayConfig rcfg;
    rcfg.markout_horizons_ns = {100};

    const auto twap_tca = take(evaluate_paper_schedule("TWAP", Side::buy, 100, twap_sched.children(), ticks, rcfg));
    const auto ac_tca = take(evaluate_paper_schedule("Almgren-Chriss", Side::buy, 100, ac_plan.children, ticks, rcfg));

    check(twap_tca.paper_simulated && ac_tca.paper_simulated, "explicitly paper simulated");
    check(twap_tca.conserved && ac_tca.conserved, "both strategies conserve lots");
    check(twap_tca.filled_lots == 100 && ac_tca.filled_lots == 100, "both filled 100 lots");
    check(twap_tca.implementation_shortfall_bps && ac_tca.implementation_shortfall_bps, "IS bps computed");
    check(*ac_tca.implementation_shortfall_bps < *twap_tca.implementation_shortfall_bps, "front-loaded AC beats TWAP in upward drift");
}
} // namespace

int main(int argc, char** argv) {
    try {
        const std::string_view group = argc == 2 ? argv[1] : "";
        if (group == "trajectory_and_twap_limit") trajectory_and_twap_limit();
        else if (group == "front_loading_and_frontier") front_loading_and_frontier();
        else if (group == "validation_guards") validation_guards();
        else if (group == "comparative_paper_tca") comparative_paper_tca();
        else { std::cerr << "unknown group\n"; return 1; }
        std::cout << "PASS: " << group << ", " << checks << " checks\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
