#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>
#include "fixtures/synthetic/book_events.hpp"
#include "gig/simulation/l3_replay_simulator.hpp"

using namespace gig;
using namespace gig::lowlatency;
using namespace gig::simulation;
using gig::fixtures::number;
using gig::fixtures::take;

namespace {
std::size_t checks = 0;
void check(bool ok, const char* what) {
    ++checks;
    if (!ok) throw std::runtime_error(std::string("l3_replay assertion #") + std::to_string(checks) + ": " + what);
}

TickRecord make_tick(std::int64_t ns, std::uint64_t seq, TickKind kind, TickSide side,
                     std::uint64_t oid, std::int64_t price, std::uint64_t qty) {
    TickRecord r{};
    r.event_ns = ns;
    r.sequence = seq;
    r.order_id = oid;
    r.price_ticks = price;
    r.quantity = qty;
    r.kind = kind;
    r.side = side;
    return r;
}

StrategyCommand submit_cmd(std::int64_t ns, std::uint64_t id, Side side, std::int64_t limit,
                           std::uint64_t qty, TimeInForce tif = TimeInForce::gtc, bool post_only = false) {
    return StrategyCommand{
        StrategyCommand::Kind::submit,
        ns,
        SimOrder{number<OrderId>(id), side, number<PriceTicks>(limit), number<QuantityLots>(qty), tif, post_only}
    };
}

StrategyCommand cancel_cmd(std::int64_t ns, std::uint64_t id) {
    StrategyCommand c{};
    c.kind = StrategyCommand::Kind::cancel;
    c.decision_ns = ns;
    c.order.id = number<OrderId>(id);
    return c;
}

void aggressive_and_tif() {
    std::vector<TickRecord> ticks{
        make_tick(100, 1, TickKind::add, TickSide::buy, 1, 99, 50),
        make_tick(110, 2, TickKind::add, TickSide::sell, 2, 101, 20),
        make_tick(120, 3, TickKind::add, TickSide::sell, 3, 102, 30),
    };
    std::vector<StrategyCommand> cmds{
        // Post-only crossing should reject.
        submit_cmd(130, 10, Side::buy, 101, 10, TimeInForce::gtc, true),
        // FOK requesting 60 when only 50 available at <= 102 should reject.
        submit_cmd(140, 11, Side::buy, 102, 60, TimeInForce::fok, false),
        // IOC sweeping 20@101 + 30@102 and expiring 10 remaining.
        submit_cmd(150, 12, Side::buy, 102, 60, TimeInForce::ioc, false),
    };
    const auto res = take(run_l3_replay(ticks, cmds));
    check(res.conserved(), "lot conservation");
    check(res.rejected_lots == 70, "post-only (10) + FOK (60) rejected");
    check(res.rejects.size() == 2, "two rejects");
    check(res.rejects[0].reason == RejectReason::post_only_would_take, "post-only reject reason");
    check(res.rejects[1].reason == RejectReason::fok_insufficient, "fok reject reason");
    check(res.aggressive_filled_lots == 50 && res.passive_filled_lots == 0, "50 lots aggressive fill");
    check(res.expired_lots == 10, "10 lots IOC expired");
    check(res.fills.size() == 2, "two level fills");
    check(res.fills[0].price_ticks.value() == 101 && res.fills[0].quantity.value() == 20 && res.fills[0].aggressive, "first sweep level 101");
    check(res.fills[1].price_ticks.value() == 102 && res.fills[1].quantity.value() == 30 && res.fills[1].aggressive, "second sweep level 102");
    check(res.fills[0].synthetic_simulated && res.fills[1].synthetic_simulated, "fills marked synthetic_simulated");
}

void fifo_queue() {
    // Historical bid at 100 has 40 lots (oid=1) + 60 lots (oid=2) = 100 ahead.
    // Strategy places passive buy of 25 at 100 at t=200.
    // At t=300: historical add of 50 at 100 (oid=3) joins BEHIND strategy -> queue_ahead still 100.
    // At t=400: oid=1 cancels 40 -> queue_ahead drops to 60.
    // At t=500: oid=2 executes 60 -> queue_ahead drops to 0 (no fill yet for strategy).
    // At t=600: oid=3 executes 15 (behind us in FIFO!) -> fills 15 of our 25 passively!
    // End of tape: 10 lots still resting with queue_ahead=0.
    std::vector<TickRecord> ticks{
        make_tick(100, 1, TickKind::add, TickSide::buy, 1, 100, 40),
        make_tick(110, 2, TickKind::add, TickSide::buy, 2, 100, 60),
        make_tick(120, 3, TickKind::add, TickSide::sell, 9, 102, 50),
        make_tick(300, 4, TickKind::add, TickSide::buy, 3, 100, 50),
        make_tick(400, 5, TickKind::cancel, TickSide::buy, 1, 100, 40),
        make_tick(500, 6, TickKind::execute, TickSide::buy, 2, 100, 60),
        make_tick(600, 7, TickKind::execute, TickSide::buy, 3, 100, 15),
    };
    std::vector<StrategyCommand> cmds{
        submit_cmd(200, 100, Side::buy, 100, 25, TimeInForce::gtc, true),
    };
    const auto res = take(run_l3_replay(ticks, cmds));
    check(res.conserved(), "lot conservation");
    check(res.passive_filled_lots == 15 && res.aggressive_filled_lots == 0, "15 lots passive fill");
    check(res.resting_lots == 10 && res.resting_orders.size() == 1, "10 lots still resting");
    check(res.resting_orders[0].queue_ahead_qty == 0, "queue ahead drained to zero");
    check(res.fills.size() == 1 && res.fills[0].filled_ns == 600 && !res.fills[0].aggressive, "passive fill at t=600");
}

void trade_through() {
    // Resting buy at 100 with 100 lots ahead; an anonymous trade print at 99 (strictly through 100)
    // fills our resting buy immediately.
    std::vector<TickRecord> ticks{
        make_tick(100, 1, TickKind::add, TickSide::buy, 1, 100, 100),
        make_tick(110, 2, TickKind::add, TickSide::sell, 2, 102, 100),
        make_tick(300, 3, TickKind::trade, TickSide::sell, 0, 99, 20),
    };
    std::vector<StrategyCommand> cmds{
        submit_cmd(200, 50, Side::buy, 100, 15, TimeInForce::gtc, false),
    };
    const auto res = take(run_l3_replay(ticks, cmds));
    check(res.conserved(), "lot conservation");
    check(res.passive_filled_lots == 15 && res.resting_lots == 0, "trade-through filled entire 15 lots");
    check(res.fills.size() == 1 && res.fills[0].price_ticks.value() == 100, "filled at limit price 100");
}

void latency_and_cancel() {
    // Fleeting ask at 101 exists from t=100 until cancelled at t=250.
    // Strategy decides to buy IOC at t=200 with 100ns latency -> arrives at t=300, misses ask, expires!
    // Strategy also submits resting buy at t=150 (arrives t=250) and cancels at t=260 (arrives t=310).
    std::vector<TickRecord> ticks{
        make_tick(100, 1, TickKind::add, TickSide::buy, 1, 99, 50),
        make_tick(100, 2, TickKind::add, TickSide::sell, 2, 101, 20),
        make_tick(250, 3, TickKind::cancel, TickSide::sell, 2, 101, 20),
        make_tick(400, 4, TickKind::add, TickSide::sell, 3, 102, 50),
    };
    std::vector<StrategyCommand> cmds{
        submit_cmd(200, 10, Side::buy, 101, 20, TimeInForce::ioc, false),
        submit_cmd(150, 11, Side::buy, 99, 30, TimeInForce::gtc, false),
        cancel_cmd(260, 11),
    };
    L3ReplayConfig cfg;
    cfg.entry_latency = {number<Duration>(100), number<Duration>(0)};
    cfg.cancel_latency = {number<Duration>(50), number<Duration>(0)};
    const auto res = take(run_l3_replay(ticks, cmds, cfg));
    check(res.conserved(), "lot conservation");
    check(res.filled_lots == 0, "latency caused IOC to miss cancelled ask");
    check(res.expired_lots == 20, "IOC expired");
    check(res.cancelled_lots == 30, "GTC cancelled at t=310");
    check(res.resting_lots == 0, "no resting orders");
}

void adverse_selection() {
    // Book at t=100: bid 100, ask 102 -> mid = 101.
    // Strategy buys aggressively 10@102 at t=150 (mid_at_fill = 101).
    // At t=250 (fill + 100ns): bid drops to 96, ask drops to 98 -> mid = 97 (adverse move of 4 ticks!).
    //   markout(100ns) = +1 * (97 - 102) = -5 ticks
    //   adverse_selection(100ns) = +1 * (101 - 97) = +4 ticks
    // Horizon 1000ns is past end-of-tape (t=300) -> horizon_pending.
    std::vector<TickRecord> ticks{
        make_tick(100, 1, TickKind::add, TickSide::buy, 1, 100, 50),
        make_tick(100, 2, TickKind::add, TickSide::sell, 2, 102, 50),
        make_tick(220, 3, TickKind::cancel, TickSide::buy, 1, 100, 50),
        make_tick(220, 4, TickKind::cancel, TickSide::sell, 2, 102, 50),
        make_tick(220, 5, TickKind::add, TickSide::buy, 3, 96, 50),
        make_tick(220, 6, TickKind::add, TickSide::sell, 4, 98, 50),
        make_tick(300, 7, TickKind::add, TickSide::buy, 5, 95, 10),
    };
    std::vector<StrategyCommand> cmds{
        submit_cmd(150, 77, Side::buy, 102, 10, TimeInForce::ioc, false),
    };
    L3ReplayConfig cfg;
    cfg.markout_horizons_ns = {100, 1000};
    const auto res = take(run_l3_replay(ticks, cmds, cfg));
    check(res.conserved() && res.fills.size() == 1, "one fill");
    const auto& f = res.fills[0];
    check(f.mid_at_fill.value && *f.mid_at_fill.value == exact::Fraction::ratio(101, 1), "mid_at_fill == 101");
    check(f.markouts.size() == 2, "two horizons");
    check(f.markouts[0].mid_at_horizon.value && *f.markouts[0].mid_at_horizon.value == exact::Fraction::ratio(97, 1), "mid(t+100) == 97");
    check(f.markouts[0].markout_ticks.value && *f.markouts[0].markout_ticks.value == exact::Fraction::ratio(-5, 1), "markout == -5 ticks");
    check(f.markouts[0].adverse_selection.value && *f.markouts[0].adverse_selection.value == exact::Fraction::ratio(4, 1), "adverse selection == +4 ticks");
    check(!f.markouts[1].markout_ticks.value && f.markouts[1].markout_ticks.unavailable == analytics::Unavailable::horizon_pending, "1000ns horizon pending");
}

void event_bridge() {
    auto e1 = fixtures::book_event(fixtures::add(1, Side::buy, 100, 50), 1);
    e1.metadata.event_time.data->nanoseconds = number<EventTimestamp>(100);
    auto e2 = fixtures::book_event(fixtures::add(2, Side::sell, 102, 40), 2);
    e2.metadata.event_time.data->nanoseconds = number<EventTimestamp>(110);
    auto e3 = fixtures::book_event(Trade{BookExecution{number<OrderId>(1), Side::buy, number<PriceTicks>(100), number<QuantityLots>(20)}}, 3);
    e3.metadata.event_time.data->nanoseconds = number<EventTimestamp>(250);
    std::vector<MarketEvent> events{e1, e2, e3};
    const auto ticks = take(tick_records_from_events(events));
    check(ticks.size() == 3, "converted 3 events");
    check(ticks[0].kind == TickKind::add && ticks[2].kind == TickKind::execute, "kinds preserved");
    std::vector<StrategyCommand> cmds{submit_cmd(150, 99, Side::buy, 102, 10, TimeInForce::ioc, false)};
    const auto res = take(run_l3_replay(ticks, cmds));
    check(res.conserved() && res.filled_lots == 10, "replayed converted events cleanly");
}
} // namespace

int main(int argc, char** argv) {
    try {
        const std::string_view group = argc == 2 ? argv[1] : "";
        if (group == "aggressive_and_tif") aggressive_and_tif();
        else if (group == "fifo_queue") fifo_queue();
        else if (group == "trade_through") trade_through();
        else if (group == "latency_and_cancel") latency_and_cancel();
        else if (group == "adverse_selection") adverse_selection();
        else if (group == "event_bridge") event_bridge();
        else { std::cerr << "unknown group\n"; return 1; }
        std::cout << "PASS: " << group << ", " << checks << " checks\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
