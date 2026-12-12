#include "gig/simulation/l3_replay_simulator.hpp"

#include <algorithm>
#include <limits>
#include <map>
#include <queue>
#include <unordered_map>

namespace gig::simulation {
namespace {

using exact::Fraction;
using lowlatency::TickKind;
using lowlatency::TickRecord;
using lowlatency::TickSide;

std::uint64_t splitmix64(std::uint64_t x) noexcept {
    x += 0x9e3779b97f4a7c15ULL;
    x = (x ^ (x >> 30U)) * 0xbf58476d1ce4e5b9ULL;
    x = (x ^ (x >> 27U)) * 0x94d049bb133111ebULL;
    return x ^ (x >> 31U);
}

std::int64_t sample_latency(const Latency& lat, std::uint64_t seed, std::uint64_t ordinal) noexcept {
    const auto base = lat.base.value();
    const auto jitter = lat.jitter.value();
    if (jitter == 0) return base;
    const auto span = static_cast<std::uint64_t>(jitter) + 1ULL;
    const auto offset = static_cast<std::int64_t>(splitmix64(seed ^ (ordinal * 0x9e3779b97f4a7c15ULL)) % span);
    return base + offset;
}

struct HistOrder {
    TickSide side;
    std::int64_t price;
    std::uint64_t remaining;
    std::uint64_t priority;
};

struct HistBook {
    std::unordered_map<std::uint64_t, HistOrder> orders;
    std::map<std::int64_t, std::uint64_t, std::greater<std::int64_t>> bids; // price -> qty
    std::map<std::int64_t, std::uint64_t, std::less<std::int64_t>> asks;    // price -> qty
    std::uint64_t next_priority{1};

    void add_qty(TickSide side, std::int64_t price, std::uint64_t qty) {
        if (side == TickSide::buy) bids[price] += qty;
        else asks[price] += qty;
    }
    void sub_qty(TickSide side, std::int64_t price, std::uint64_t qty) {
        if (side == TickSide::buy) {
            auto it = bids.find(price);
            if (it == bids.end()) return;
            if (it->second <= qty) bids.erase(it);
            else it->second -= qty;
        } else {
            auto it = asks.find(price);
            if (it == asks.end()) return;
            if (it->second <= qty) asks.erase(it);
            else it->second -= qty;
        }
    }
    std::uint64_t level_qty(TickSide side, std::int64_t price) const noexcept {
        if (side == TickSide::buy) {
            auto it = bids.find(price);
            return it == bids.end() ? 0 : it->second;
        }
        auto it = asks.find(price);
        return it == asks.end() ? 0 : it->second;
    }
    analytics::Metric midpoint() const noexcept {
        if (bids.empty() && asks.empty()) return analytics::Metric::missing(analytics::Unavailable::empty_book);
        if (bids.empty() || asks.empty()) return analytics::Metric::missing(analytics::Unavailable::one_sided);
        const auto bb = bids.begin()->first;
        const auto ba = asks.begin()->first;
        try {
            const auto sum = exact::checked_add(static_cast<exact::Wide>(bb), static_cast<exact::Wide>(ba));
            return analytics::Metric::known(Fraction::ratio(sum, 2));
        } catch (...) {
            return analytics::Metric::missing(analytics::Unavailable::arithmetic_capacity);
        }
    }
};

struct ScheduledCommand {
    std::int64_t arrive_ns;
    std::size_t ordinal;
    StrategyCommand cmd;
    bool operator>(const ScheduledCommand& o) const noexcept {
        return arrive_ns != o.arrive_ns ? arrive_ns > o.arrive_ns : ordinal > o.ordinal;
    }
};

struct PendingMarkout {
    std::int64_t target_ns;
    std::size_t fill_index;
    std::size_t horizon_index;
    bool operator>(const PendingMarkout& o) const noexcept {
        if (target_ns != o.target_ns) return target_ns > o.target_ns;
        if (fill_index != o.fill_index) return fill_index > o.fill_index;
        return horizon_index > o.horizon_index;
    }
};

struct MidPointRecord {
    std::int64_t ns;
    analytics::Metric mid;
};

TickSide to_tick_side(Side s) noexcept { return s == Side::buy ? TickSide::buy : TickSide::sell; }

} // namespace

Result<std::vector<TickRecord>> tick_records_from_events(std::span<const MarketEvent> events) noexcept {
    try {
        std::vector<TickRecord> out;
        out.reserve(events.size());
        std::uint64_t seq = 0;
        std::int64_t last_ns = std::numeric_limits<std::int64_t>::min();
        for (std::size_t i = 0; i < events.size(); ++i) {
            const auto& ev = events[i];
            if (!ev.metadata.event_time.data.has_value()) {
                return Result<std::vector<TickRecord>>::failure(ErrorCode::missing_metadata, "l3_replay.event_time", i);
            }
            const auto ns = ev.metadata.event_time.data->nanoseconds.value();
            if (ns < last_ns) {
                return Result<std::vector<TickRecord>>::failure(ErrorCode::ordering_error, "l3_replay.event_time", i);
            }
            last_ns = ns;
            TickRecord r{};
            r.event_ns = ns;
            r.sequence = ++seq;
            if (const auto* add = std::get_if<AddOrder>(&ev.payload)) {
                r.kind = TickKind::add;
                r.side = to_tick_side(add->side);
                r.order_id = add->order_id.value();
                r.price_ticks = add->price_ticks.value();
                r.quantity = add->quantity.value();
            } else if (const auto* cxl = std::get_if<CancelOrder>(&ev.payload)) {
                r.kind = TickKind::cancel;
                r.side = TickSide::buy; // resolved by order_id in historical book
                r.order_id = cxl->order_id.value();
                r.price_ticks = 0;
                if (const auto* qty = std::get_if<QuantityLots>(&cxl->amount)) {
                    r.quantity = qty->value();
                } else {
                    r.quantity = std::numeric_limits<std::uint64_t>::max(); // cancel-all sentinel
                }
            } else if (const auto* tr = std::get_if<Trade>(&ev.payload)) {
                if (const auto* exec = std::get_if<BookExecution>(&tr->details)) {
                    r.kind = TickKind::execute;
                    r.side = to_tick_side(exec->resting_side);
                    r.order_id = exec->resting_order_id.value();
                    r.price_ticks = exec->price_ticks.value();
                    r.quantity = exec->quantity.value();
                } else if (const auto* print = std::get_if<TradePrint>(&tr->details)) {
                    r.kind = TickKind::trade;
                    r.side = print->aggressor.data.has_value() ? to_tick_side(*print->aggressor.data) : TickSide::buy;
                    r.order_id = 0;
                    r.price_ticks = print->price_ticks.value();
                    r.quantity = print->quantity.value();
                } else {
                    continue;
                }
            } else {
                continue;
            }
            out.push_back(r);
        }
        return Result<std::vector<TickRecord>>::success(std::move(out));
    } catch (...) {
        return Result<std::vector<TickRecord>>::failure(ErrorCode::resource_exhausted, "l3_replay.allocation");
    }
}

Result<L3ReplaySummary> run_l3_replay(
    std::span<const TickRecord> historical_ticks,
    std::span<const StrategyCommand> strategy_commands,
    const L3ReplayConfig& config) noexcept {
    try {
        // Validate horizons: strictly positive and strictly increasing.
        std::int64_t prev_h = 0;
        for (std::size_t i = 0; i < config.markout_horizons_ns.size(); ++i) {
            const auto h = config.markout_horizons_ns[i];
            if (h <= prev_h) {
                return Result<L3ReplaySummary>::failure(ErrorCode::invalid_range, "l3_replay.markout_horizons_ns", i);
            }
            prev_h = h;
        }
        // Validate historical tick monotonicity.
        for (std::size_t i = 1; i < historical_ticks.size(); ++i) {
            if (historical_ticks[i].event_ns < historical_ticks[i - 1].event_ns) {
                return Result<L3ReplaySummary>::failure(ErrorCode::ordering_error, "l3_replay.historical_ticks", i);
            }
        }

        // Schedule strategy commands with deterministic arrival latency.
        std::priority_queue<ScheduledCommand, std::vector<ScheduledCommand>, std::greater<ScheduledCommand>> cmd_q;
        for (std::size_t i = 0; i < strategy_commands.size(); ++i) {
            const auto& c = strategy_commands[i];
            if (c.kind == StrategyCommand::Kind::submit && c.order.quantity.value() == 0) {
                return Result<L3ReplaySummary>::failure(ErrorCode::invalid_range, "l3_replay.order.quantity", i);
            }
            const auto& lat = c.kind == StrategyCommand::Kind::submit ? config.entry_latency : config.cancel_latency;
            const auto delay = sample_latency(lat, config.seed, static_cast<std::uint64_t>(i + 1));
            if (delay > 0 && c.decision_ns > std::numeric_limits<std::int64_t>::max() - delay) {
                return Result<L3ReplaySummary>::failure(ErrorCode::overflow, "l3_replay.arrive_ns", i);
            }
            cmd_q.push(ScheduledCommand{c.decision_ns + delay, i, c});
        }

        HistBook book;
        L3ReplaySummary summary;
        std::vector<ReplayOrderState> active_strategy;
        std::unordered_map<std::uint64_t, std::size_t> seen_order_ids;
        std::priority_queue<PendingMarkout, std::vector<PendingMarkout>, std::greater<PendingMarkout>> markout_q;

        const auto record_fill = [&](OrderId oid, Side side, std::int64_t price_ticks, std::uint64_t qty,
                                     std::int64_t filled_ns, bool aggressive) {
            ReplayFill fill{
                oid, side, PriceTicks::make(price_ticks).data.value(), QuantityLots::make(qty).data.value(),
                filled_ns, aggressive, true, book.midpoint(), {}
            };
            fill.markouts.reserve(config.markout_horizons_ns.size());
            const auto fill_idx = summary.fills.size();
            for (std::size_t hi = 0; hi < config.markout_horizons_ns.size(); ++hi) {
                const auto h = config.markout_horizons_ns[hi];
                fill.markouts.push_back(MarkoutSample{
                    h,
                    analytics::Metric::missing(analytics::Unavailable::horizon_pending),
                    analytics::Metric::missing(analytics::Unavailable::horizon_pending),
                    analytics::Metric::missing(analytics::Unavailable::horizon_pending)
                });
                if (filled_ns <= std::numeric_limits<std::int64_t>::max() - h) {
                    markout_q.push(PendingMarkout{filled_ns + h, fill_idx, hi});
                }
            }
            summary.fills.push_back(std::move(fill));
            summary.filled_lots += qty;
            if (aggressive) summary.aggressive_filled_lots += qty;
            else summary.passive_filled_lots += qty;
        };

        const auto flush_markouts_up_to = [&](std::int64_t up_to_ns) {
            while (!markout_q.empty() && markout_q.top().target_ns <= up_to_ns) {
                const auto pm = markout_q.top();
                markout_q.pop();
                auto& fill = summary.fills[pm.fill_index];
                auto& sample = fill.markouts[pm.horizon_index];
                const auto mid = book.midpoint();
                sample.mid_at_horizon = mid;
                if (mid.value) {
                    const auto sign = Fraction::ratio(fill.side == Side::buy ? 1 : -1, 1);
                    const auto px = Fraction::ratio(fill.price_ticks.value(), 1);
                    try {
                        sample.markout_ticks = analytics::Metric::known(sign * (*mid.value - px));
                        if (fill.mid_at_fill.value) {
                            sample.adverse_selection = analytics::Metric::known(sign * (*fill.mid_at_fill.value - *mid.value));
                        } else {
                            sample.adverse_selection = analytics::Metric::missing(fill.mid_at_fill.unavailable);
                        }
                    } catch (...) {
                        sample.markout_ticks = analytics::Metric::missing(analytics::Unavailable::arithmetic_capacity);
                        sample.adverse_selection = analytics::Metric::missing(analytics::Unavailable::arithmetic_capacity);
                    }
                } else {
                    sample.markout_ticks = analytics::Metric::missing(mid.unavailable);
                    sample.adverse_selection = analytics::Metric::missing(mid.unavailable);
                }
            }
        };

        const auto process_strategy_command = [&](const ScheduledCommand& sc) {
            const auto& cmd = sc.cmd;
            if (cmd.kind == StrategyCommand::Kind::cancel) {
                auto it = std::find_if(active_strategy.begin(), active_strategy.end(),
                    [&](const ReplayOrderState& s) { return s.order_id == cmd.order.id; });
                if (it == active_strategy.end()) {
                    summary.rejects.push_back(ReplayReject{cmd.order.id, RejectReason::not_active, sc.arrive_ns});
                    return;
                }
                summary.cancelled_lots += it->remaining_qty.value();
                active_strategy.erase(it);
                return;
            }

            // Submit order
            const auto& ord = cmd.order;
            const auto qty = ord.quantity.value();
            summary.submitted_lots += qty;
            if (seen_order_ids.contains(ord.id.value())) {
                summary.rejected_lots += qty;
                summary.rejects.push_back(ReplayReject{ord.id, RejectReason::not_active, sc.arrive_ns});
                return;
            }
            seen_order_ids.emplace(ord.id.value(), sc.ordinal);

            const auto limit = ord.limit.value();
            const bool is_buy = ord.side == Side::buy;

            // Check contra historical liquidity at or better than limit.
            const auto contra_available = [&]() -> std::uint64_t {
                std::uint64_t avail = 0;
                if (is_buy) {
                    for (const auto& [p, q] : book.asks) {
                        if (p > limit) break;
                        avail += q;
                    }
                } else {
                    for (const auto& [p, q] : book.bids) {
                        if (p < limit) break;
                        avail += q;
                    }
                }
                return avail;
            }();

            if (ord.post_only && contra_available > 0) {
                summary.rejected_lots += qty;
                summary.rejects.push_back(ReplayReject{ord.id, RejectReason::post_only_would_take, sc.arrive_ns});
                return;
            }
            if (ord.tif == TimeInForce::fok && contra_available < qty) {
                summary.rejected_lots += qty;
                summary.rejects.push_back(ReplayReject{ord.id, RejectReason::fok_insufficient, sc.arrive_ns});
                return;
            }

            std::uint64_t rem = qty;
            if (contra_available > 0) {
                if (is_buy) {
                    for (const auto& [p, q] : book.asks) {
                        if (p > limit || rem == 0) break;
                        const auto take = std::min(rem, q);
                        record_fill(ord.id, ord.side, p, take, sc.arrive_ns, true);
                        rem -= take;
                    }
                } else {
                    for (const auto& [p, q] : book.bids) {
                        if (p < limit || rem == 0) break;
                        const auto take = std::min(rem, q);
                        record_fill(ord.id, ord.side, p, take, sc.arrive_ns, true);
                        rem -= take;
                    }
                }
            }

            if (rem == 0) return;
            if (ord.tif == TimeInForce::ioc) {
                summary.expired_lots += rem;
                return;
            }

            // Rest passively at the back of the FIFO queue at `limit`.
            const auto ahead = book.level_qty(to_tick_side(ord.side), limit);
            active_strategy.push_back(ReplayOrderState{
                ord.id, ord.side, ord.limit, ord.quantity,
                QuantityLots::make(rem).data.value(),
                ahead, 0, sc.arrive_ns, book.next_priority++
            });
        };

        const auto process_historical_tick = [&](const TickRecord& tick) {
            ++summary.historical_events_processed;
            if (tick.kind == TickKind::add) {
                const auto prio = book.next_priority++;
                book.orders[tick.order_id] = HistOrder{tick.side, tick.price_ticks, tick.quantity, prio};
                book.add_qty(tick.side, tick.price_ticks, tick.quantity);
                // Joins behind any resting strategy order at the same side & price.
                for (auto& s : active_strategy) {
                    if (to_tick_side(s.side) == tick.side && s.price_ticks.value() == tick.price_ticks) {
                        s.queue_behind_qty += tick.quantity;
                    }
                }
                return;
            }

            if (tick.kind == TickKind::cancel) {
                auto it = book.orders.find(tick.order_id);
                if (it == book.orders.end()) return;
                const auto h_side = it->second.side;
                const auto h_price = it->second.price;
                const auto h_prio = it->second.priority;
                const auto removed = std::min(it->second.remaining, tick.quantity);
                it->second.remaining -= removed;
                book.sub_qty(h_side, h_price, removed);
                if (it->second.remaining == 0) book.orders.erase(it);
                for (auto& s : active_strategy) {
                    if (to_tick_side(s.side) == h_side && s.price_ticks.value() == h_price) {
                        if (h_prio < s.priority) {
                            s.queue_ahead_qty = s.queue_ahead_qty > removed ? s.queue_ahead_qty - removed : 0;
                        } else {
                            s.queue_behind_qty = s.queue_behind_qty > removed ? s.queue_behind_qty - removed : 0;
                        }
                    }
                }
                return;
            }

            if (tick.kind == TickKind::execute || tick.kind == TickKind::trade) {
                std::uint64_t exec_qty = tick.quantity;
                std::int64_t exec_price = tick.price_ticks;
                TickSide resting_side = tick.side;
                std::optional<std::uint64_t> hist_prio;

                if (tick.kind == TickKind::execute) {
                    auto it = book.orders.find(tick.order_id);
                    if (it != book.orders.end()) {
                        resting_side = it->second.side;
                        exec_price = it->second.price;
                        hist_prio = it->second.priority;
                        const auto removed = std::min(it->second.remaining, tick.quantity);
                        it->second.remaining -= removed;
                        book.sub_qty(resting_side, exec_price, removed);
                        if (it->second.remaining == 0) book.orders.erase(it);
                        exec_qty = removed;
                    }
                }

                // Update passive strategy orders:
                // 1) Trade strictly through our limit fills our resting order immediately.
                // 2) Execution at our exact limit advances our FIFO queue; once queue_ahead == 0,
                //    remaining execution volume fills our strategy order.
                for (auto it = active_strategy.begin(); it != active_strategy.end(); ) {
                    auto& s = *it;
                    const bool is_buy = s.side == Side::buy;
                    const bool trade_through = is_buy ? (exec_price < s.price_ticks.value()) : (exec_price > s.price_ticks.value());
                    const bool same_price_same_side = (to_tick_side(s.side) == resting_side && exec_price == s.price_ticks.value());

                    std::uint64_t fill_qty = 0;
                    if (trade_through) {
                        fill_qty = std::min(s.remaining_qty.value(), exec_qty);
                    } else if (same_price_same_side) {
                        if (hist_prio && *hist_prio < s.priority) {
                            const auto consumed_ahead = std::min(s.queue_ahead_qty, exec_qty);
                            s.queue_ahead_qty -= consumed_ahead;
                            const auto overflow = exec_qty - consumed_ahead;
                            if (s.queue_ahead_qty == 0 && overflow > 0) {
                                fill_qty = std::min(s.remaining_qty.value(), overflow);
                            }
                        } else if (s.queue_ahead_qty == 0) {
                            // Execution reached or passed our priority in the queue.
                            fill_qty = std::min(s.remaining_qty.value(), exec_qty);
                        } else {
                            // Anonymous trade print at our price drains queue_ahead then fills us.
                            const auto consumed_ahead = std::min(s.queue_ahead_qty, exec_qty);
                            s.queue_ahead_qty -= consumed_ahead;
                            const auto overflow = exec_qty - consumed_ahead;
                            if (overflow > 0) fill_qty = std::min(s.remaining_qty.value(), overflow);
                        }
                    }

                    if (fill_qty > 0) {
                        record_fill(s.order_id, s.side, s.price_ticks.value(), fill_qty, tick.event_ns, false);
                        const auto next_rem = s.remaining_qty.value() - fill_qty;
                        if (next_rem == 0) {
                            it = active_strategy.erase(it);
                            continue;
                        }
                        s.remaining_qty = QuantityLots::make(next_rem).data.value();
                    }
                    ++it;
                }
            }
        };

        // Main event-driven merge loop: historical ticks + latency-delayed strategy commands + markout clocks.
        std::size_t tick_idx = 0;
        while (tick_idx < historical_ticks.size() || !cmd_q.empty()) {
            const bool has_tick = tick_idx < historical_ticks.size();
            const bool has_cmd = !cmd_q.empty();
            const auto next_ns = has_tick && has_cmd
                ? std::min(historical_ticks[tick_idx].event_ns, cmd_q.top().arrive_ns)
                : (has_tick ? historical_ticks[tick_idx].event_ns : cmd_q.top().arrive_ns);

            // Evaluate any markout horizons that matured strictly before this event mutates the book.
            if (next_ns > std::numeric_limits<std::int64_t>::min()) {
                flush_markouts_up_to(next_ns - 1);
            }

            // Historical tick at timestamp T applies before strategy command arriving at the same T
            // (conservative exchange priority).
            if (has_tick && (!has_cmd || historical_ticks[tick_idx].event_ns <= cmd_q.top().arrive_ns)) {
                const auto t_ns = historical_ticks[tick_idx].event_ns;
                process_historical_tick(historical_ticks[tick_idx++]);
                flush_markouts_up_to(t_ns);
            } else {
                const auto sc = cmd_q.top();
                cmd_q.pop();
                process_strategy_command(sc);
                flush_markouts_up_to(sc.arrive_ns);
            }
        }

        // Remaining active orders are resting at end-of-tape.
        for (const auto& s : active_strategy) {
            summary.resting_lots += s.remaining_qty.value();
        }
        summary.resting_orders = std::move(active_strategy);

        return Result<L3ReplaySummary>::success(std::move(summary));
    } catch (...) {
        return Result<L3ReplaySummary>::failure(ErrorCode::resource_exhausted, "l3_replay.allocation");
    }
}

} // namespace gig::simulation
