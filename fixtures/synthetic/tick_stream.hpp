#pragma once
// Deterministic SYNTHETIC market-by-order tick stream for low-latency pipeline
// tests and benchmarks. Contains no observed market data.
#include <vector>
#include "fixtures/synthetic/book_events.hpp"
#include "gig/lowlatency/tick_store.hpp"

namespace gig::fixtures {

inline std::vector<lowlatency::TickRecord> synthetic_l3_ticks(std::size_t count, std::uint64_t seed) {
    if (count == 0 || seed == 0) throw std::invalid_argument("synthetic tick arguments");
    struct Live { std::uint64_t id; lowlatency::TickSide side; std::int64_t price; std::uint64_t remaining; };
    std::vector<Live> live;
    std::vector<lowlatency::TickRecord> out;
    out.reserve(count);
    auto state = seed;
    const auto random = [&]() { state ^= state << 13U; state ^= state >> 7U; state ^= state << 17U; return state; };
    std::uint64_t next_id = 1;
    std::int64_t clock = 34'200'000'000'000; // 09:30:00 in ns since midnight
    for (std::size_t i = 0; i < count; ++i) {
        clock += static_cast<std::int64_t>(50 + random() % 400);
        lowlatency::TickRecord r{};
        r.event_ns = clock;
        r.sequence = i + 1;
        const auto roll = random() % 100;
        if (live.empty() || roll < 50) {
            const auto side = random() % 2 == 0 ? lowlatency::TickSide::buy : lowlatency::TickSide::sell;
            const auto offset = static_cast<std::int64_t>(random() % 10);
            const auto price = side == lowlatency::TickSide::buy ? 9990 + offset : 10001 + offset;
            const auto quantity = 1 + random() % 100;
            r.kind = lowlatency::TickKind::add; r.side = side; r.order_id = next_id++; r.price_ticks = price; r.quantity = quantity;
            live.push_back({r.order_id, side, price, quantity});
        } else {
            const auto index = static_cast<std::size_t>(random() % live.size());
            auto& order = live[index];
            const bool cancel = roll < 80;
            const auto amount = cancel && random() % 2 == 0 ? order.remaining : 1 + random() % order.remaining;
            r.kind = cancel ? lowlatency::TickKind::cancel : lowlatency::TickKind::execute;
            r.side = order.side; r.order_id = order.id; r.price_ticks = order.price; r.quantity = amount;
            order.remaining -= amount;
            if (order.remaining == 0) { live[index] = live.back(); live.pop_back(); }
        }
        out.push_back(r);
    }
    return out;
}

inline EventPayload tick_payload(const lowlatency::TickRecord& r) {
    const auto side = r.side == lowlatency::TickSide::buy ? Side::buy : Side::sell;
    switch (r.kind) {
    case lowlatency::TickKind::add:
        return AddOrder{number<OrderId>(r.order_id), side, number<PriceTicks>(r.price_ticks), number<QuantityLots>(r.quantity)};
    case lowlatency::TickKind::cancel:
        return CancelOrder{number<OrderId>(r.order_id), number<QuantityLots>(r.quantity)};
    case lowlatency::TickKind::execute:
        return Trade{BookExecution{number<OrderId>(r.order_id), side, number<PriceTicks>(r.price_ticks), number<QuantityLots>(r.quantity)}};
    case lowlatency::TickKind::trade: break;
    }
    throw std::invalid_argument("anonymous trade prints do not mutate an order book");
}

// Reusable event shell: per tick only the payload and the sequence fields change,
// so converting a record never allocates provenance strings.
class TickEventShell {
    MarketEvent event_;
public:
    TickEventShell() : event_(book_event(add(1), 0)) {}
    const MarketEvent& load(const lowlatency::TickRecord& r) {
        event_.metadata.sequence = Available<SequenceNumber>::known(number<SequenceNumber>(r.sequence));
        event_.metadata.capture_ordinal = Available<std::uint64_t>::known(r.sequence);
        event_.payload = tick_payload(r);
        return event_;
    }
};

} // namespace gig::fixtures
