import test from 'node:test';
import assert from 'node:assert/strict';
import {classifyLiveMarketState, shouldAutoHandover} from './marketState.ts';
import type {Feed} from './LiveMarket.tsx';

function makeFeed(over: Partial<Feed> = {}): Feed {
  return {
    schema: 'gig.alpaca.live.v1',
    state: 'LIVE',
    phase: 'SUBSCRIBED',
    connection_count: 1,
    symbol_health: {NVDA: {state: 'LIVE', retained_current_generation: 3}},
    session_evidence: {NVDA: {state: 'REGULAR', authority: 'exchange'}},
    reason: null,
    generation: 1,
    symbols: ['NVDA'],
    history: [],
    observations: [{
      symbol: 'NVDA', kind: 'quote', timestamp: '2026-01-02T15:00:00Z', state: 'LIVE',
      receipt_index: 1, generation: 1, source_timestamp_ns: '1', receive_age_seconds: 0.2,
      out_of_order: false, data: {bid: '140.00', ask: '140.02', bid_size: '200', ask_size: '150'},
    }],
    readiness: {ready: true, reason: null, symbol_limit: 4, retained_observation_scope_current: true},
    metrics: {},
    accepted_observations: 1,
    out_of_order_observations: 0,
    retention_evictions: 0,
    consecutive_failures: 0,
    ...over,
  };
}

test('classifyLiveMarketState accurately distinguishes all six market states from backend evidence', () => {
  assert.equal(classifyLiveMarketState(makeFeed(), false, '', 'NVDA').state, 'Live');
  assert.equal(classifyLiveMarketState(makeFeed({phase: 'AUTH_SENT', state: 'CONNECTING'}), false, '', 'NVDA').state, 'Connecting');
  assert.equal(classifyLiveMarketState(makeFeed({observations: [], symbol_health: {NVDA: {state: 'WAITING', retained_current_generation: 0}}}), false, '', 'NVDA').state, 'Waiting');
  assert.equal(classifyLiveMarketState(makeFeed({observations: [], session_evidence: {NVDA: {state: 'CLOSED', authority: 'schedule'}}}), false, '', 'NVDA').state, 'Market Closed');
  assert.equal(classifyLiveMarketState(makeFeed({symbol_health: {NVDA: {state: 'STALE', retained_current_generation: 1}}}), false, '', 'NVDA').state, 'Stale');
  assert.equal(classifyLiveMarketState(makeFeed({readiness: {ready: false, reason: 'live_explicit_enable_required', symbol_limit: 4}}), false, '', 'NVDA').state, 'Unavailable');
  assert.equal(classifyLiveMarketState(makeFeed(), false, 'Transport error', 'NVDA').state, 'Unavailable');
});

test('shouldAutoHandover only triggers when subscribed, ready, within symbol limit, and symbols changed', () => {
  const f = makeFeed({symbols: ['AAPL', 'MSFT']});
  assert.equal(shouldAutoHandover(f, ['AAPL', 'MSFT'], false), false);
  assert.equal(shouldAutoHandover(f, ['AAPL', 'MSFT', 'NVDA'], false), true);
  assert.equal(shouldAutoHandover(f, ['AAPL', 'MSFT', 'NVDA'], true), false);
  assert.equal(shouldAutoHandover(f, ['A', 'B', 'C', 'D', 'E'], false), false); // exceeds limit 4
  assert.equal(shouldAutoHandover(makeFeed({phase: 'DISCONNECTED'}), ['NVDA'], false), false);
});
