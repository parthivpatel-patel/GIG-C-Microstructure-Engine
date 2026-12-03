/**
 * Evidence-backed market-data state classification and automatic shared-stream handover policy.
 * Never claims Live without verified fresh observations from the backend.
 */
import type {Feed} from './LiveMarket';

export type MarketDisplayState = 'Live' | 'Connecting' | 'Waiting' | 'Market Closed' | 'Stale' | 'Unavailable';
export type StateTone = 'healthy' | 'warn' | 'neutral';

export type ClassifiedMarketState = {
  state: MarketDisplayState;
  tone: StateTone;
  detail: string;
};

const CONNECTING_PHASES = new Set([
  'CONNECTED_PENDING',
  'AUTH_PENDING',
  'AUTH_SENT',
  'SUBSCRIBE_PENDING',
  'SUBSCRIBE_SENT',
]);

const CLOSED_SESSION_TOKENS = ['CLOSED', 'AFTER_HOURS', 'PRE_MARKET', 'OUTSIDE_REGULAR', 'WEEKEND', 'HOLIDAY'];

export function classifyLiveMarketState(
  feed: Feed | null,
  displayPaused: boolean,
  transportError: string,
  activeSymbol?: string,
): ClassifiedMarketState {
  if (transportError) {
    return {state: 'Unavailable', tone: 'warn', detail: transportError};
  }
  if (!feed) {
    return {state: 'Connecting', tone: 'neutral', detail: 'Connecting to local market stream.'};
  }
  if (displayPaused) {
    return {state: 'Stale', tone: 'warn', detail: 'Display paused; live ingestion continues in background.'};
  }
  if (feed.state === 'CONNECTING' || feed.state === 'UPDATING' || CONNECTING_PHASES.has(feed.phase)) {
    return {state: 'Connecting', tone: 'neutral', detail: 'Establishing authorized IEX stream.'};
  }
  if (!feed.readiness.ready) {
    return {state: 'Unavailable', tone: 'warn', detail: humanReadinessReason(feed.readiness.reason)};
  }
  if (feed.phase !== 'SUBSCRIBED') {
    return {state: 'Unavailable', tone: 'neutral', detail: 'Authorized IEX feed ready on demand.'};
  }

  // Subscribed: inspect verified symbol-level evidence
  const sym = activeSymbol && feed.symbols.includes(activeSymbol) ? activeSymbol : feed.symbols[0];
  const symHealth = sym ? feed.symbol_health?.[sym]?.state : undefined;
  const sessionState = sym ? (feed.session_evidence?.[sym]?.state || '').toUpperCase() : '';
  const hasFreshTick = sym
    ? feed.observations.some(o => o.symbol === sym && (o.state === 'LIVE' || o.state === 'SIMULATED'))
    : feed.observations.some(o => o.state === 'LIVE' || o.state === 'SIMULATED');

  if (hasFreshTick && symHealth !== 'STALE') {
    return {state: 'Live', tone: 'healthy', detail: 'Receiving authorized IEX Level 1 observations.'};
  }
  if (symHealth === 'STALE' || (sym && feed.observations.some(o => o.symbol === sym && o.state === 'STALE'))) {
    return {state: 'Stale', tone: 'warn', detail: 'Latest retained observation is stale.'};
  }
  if (CLOSED_SESSION_TOKENS.some(tok => sessionState.includes(tok))) {
    return {state: 'Market Closed', tone: 'neutral', detail: 'Equity session closed; historical playback available.'};
  }
  return {state: 'Waiting', tone: 'neutral', detail: 'Subscribed; awaiting next eligible IEX observation.'};
}

export function humanReadinessReason(reason: string | null | undefined): string {
  if (!reason) return 'Ready to connect on demand.';
  if (reason.includes('live_explicit_enable_required')) return 'Set GIG_ALPACA_IEX_STREAM_ENABLED=1 to enable live streaming.';
  if (reason.includes('alpaca_disabled_pending')) return 'Enable Alpaca IEX permissions (GIG_ALPACA_ENABLED=1 & GIG_ALPACA_LOCAL_PROCESSING_APPROVED=1).';
  if (reason.includes('alpaca_permission_reference')) return 'Set GIG_ALPACA_PERMISSION_REFERENCE in local environment.';
  if (reason.includes('credential') || reason.includes('key')) return 'Configure ALPACA_API_KEY_ID and ALPACA_API_SECRET_KEY.';
  return reason.replaceAll('_', ' ');
}

/**
 * Determine whether an already-subscribed authorized live stream should automatically
 * perform an in-place shared-socket subscription handover for the updated symbol set.
 */
export function shouldAutoHandover(feed: Feed | null, desiredSymbols: string[], busy: boolean): boolean {
  if (busy || !feed || !feed.readiness.ready || feed.phase !== 'SUBSCRIBED') return false;
  const limit = feed.readiness.symbol_limit || 4;
  if (!desiredSymbols.length || desiredSymbols.length > limit) return false;
  const currentSorted = [...feed.symbols].sort().join(',');
  const desiredSorted = [...new Set(desiredSymbols)].sort().join(',');
  return currentSorted !== desiredSorted;
}
