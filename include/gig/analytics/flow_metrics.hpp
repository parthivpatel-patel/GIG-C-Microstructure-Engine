#pragma once
#include <span>
#include <vector>
#include "gig/analytics/book_metrics.hpp"
namespace gig::analytics {
struct FlowQuote {
    SnapshotReference source; EventTimestamp timestamp; Identity utc_clock;
    std::optional<DepthLevel> bid,ask;
};
struct FlowTrade {
    SnapshotReference source; EventTimestamp timestamp; Identity utc_clock;
    PriceTicks price; QuantityLots quantity;
};
struct FlowConfig {
    Identity utc_clock;
    Duration window,quote_lag,horizon,max_quote_age,sampling_interval;
    bool continuity_complete{true},complete_top_updates{true};
};
enum class TradeSign { unknown, buy, sell };
struct SignedTrade {
    SnapshotReference source; TradeSign sign; Metric effective_spread,realized_spread,price_impact;
};
struct FlowSummary {
    Metric ofi,trade_intensity,quote_intensity,window_return,realized_variance;
    std::optional<long double> realized_volatility; // explicitly approximate sqrt(variance)
};
struct QuoteCoverage {
    Metric fresh_fraction;
    Metric mean_spread,mean_bid_quantity,mean_ask_quantity;
};
struct FlowTradeSources {
    std::size_t trade_prefix{};
    std::optional<std::size_t> signing_quote_prefix,contemporaneous_quote_prefix,horizon_quote_prefix;
    std::optional<std::size_t> tick_previous_trade_prefix,tick_change_prefix;
};
struct FlowSources {
    std::optional<std::size_t> window_open_quote_prefix,window_close_quote_prefix;
    std::pmr::vector<FlowTradeSources> trades;
    explicit FlowSources(std::pmr::memory_resource* resource):trades(resource){}
};
class FlowMetrics {
    FlowConfig config_;EventTimestamp as_of_;FlowSummary summary_;
    std::pmr::vector<SignedTrade> trades_;std::pmr::vector<SnapshotReference> parents_;
    std::optional<FlowSources> sources_;
public:
    FlowMetrics(FlowConfig c,EventTimestamp t,FlowSummary s,std::pmr::vector<SignedTrade> trades,std::pmr::vector<SnapshotReference> parents)
        :FlowMetrics(c,t,s,std::move(trades),std::move(parents),std::nullopt) {}
    FlowMetrics(FlowConfig c,EventTimestamp t,FlowSummary s,std::pmr::vector<SignedTrade> trades,
                std::pmr::vector<SnapshotReference> parents,std::optional<FlowSources> sources)
        :config_(c),as_of_(t),summary_(s),trades_(std::move(trades)),parents_(std::move(parents)),sources_(std::move(sources)) {}
    const FlowConfig& config() const noexcept {return config_;}
    EventTimestamp as_of() const noexcept {return as_of_;}
    const FlowSummary& summary() const noexcept {return summary_;}
    const std::pmr::vector<SignedTrade>& trades() const noexcept {return trades_;}
    const std::pmr::vector<SnapshotReference>& parents() const noexcept {return parents_;}
    const std::optional<FlowSources>& sources() const noexcept {return sources_;}
};
Result<FlowQuote> quote_observation(const ReplaySnapshot&,EventTimestamp,Identity utc_clock) noexcept;
// Pure, bounded window calculation; full context inputs are retained by parent references.
Result<FlowMetrics> calculate_flow(std::span<const FlowQuote>,std::span<const FlowTrade>,FlowConfig,EventTimestamp as_of,std::pmr::memory_resource* resource=std::pmr::get_default_resource()) noexcept;
// Prefixes refer to the complete retained parent references; missing or unusable
// quotes are represented by an absent prefix. Tick evidence is reported only
// when the direction decision actually used the last nonzero price change.
Result<FlowMetrics> calculate_flow_with_sources(std::span<const FlowQuote>,std::span<const FlowTrade>,FlowConfig,EventTimestamp as_of,std::pmr::memory_resource* resource=std::pmr::get_default_resource()) noexcept;
// Weighted by positive elapsed time until the next update, expiration or window end.
// The means cover only fresh two-sided intervals and never fill missing time.
Result<QuoteCoverage> calculate_quote_coverage(std::span<const FlowQuote>,FlowConfig,EventTimestamp as_of) noexcept;
} // namespace gig::analytics
