import {IexBackfill} from './IexBackfill';
import {TradeTapePanel} from './TradeTapePanel';
import type {TradeTape} from './tradeTape';
import HistoricalMarket from './HistoricalMarket';
import {lazy, Suspense, useEffect, useRef, useState} from 'react';
import {validateMarketState, validateMarketDirectory} from './marketContract';
import {consumeMarketStream} from './marketStream';
import {request} from './api';
import {currentGeneration} from './marketPlot';
import {rational} from './format';
import {formatPrice, formatTimeLabel} from './axisFormat';
import {OptionalBoundary} from './OptionalBoundary';

const ResearchLab = lazy(() => import('./ResearchLab'));
const Cloud = lazy(() => import('./QuoteCloud'));

export type Observation = {
  symbol: string;
  kind: string;
  timestamp: string;
  state: string;
  receipt_index: number;
  generation: number;
  source_timestamp_ns: string;
  source_sha256?: string;
  identity_sha256?: string;
  origin?: string;
  source_session_id?: string;
  received_at_ns?: string;
  received_at?: string;
  receive_age_seconds: number;
  out_of_order: boolean;
  data: Record<string, string>;
  instrument_metadata?: {name: string; exchange: string; identity_source: {authority: string; as_of: string | null}};
};

type Rational = {numerator: string; denominator: string};

export type NativeQuoteAnalytics = {
  source_session_id: string;
  source_sha256: string;
  source_timestamp_ns: string;
  receipt_index: number;
  generation: number;
  origin: string;
} & (
  | {status: 'AVAILABLE'; engine: 'native_C++20_AggregateDepth'; level: 'L1_SINGLE_VENUE_ONLY'; metrics: Record<'spread' | 'midpoint' | 'microprice' | 'depth_imbalance' | 'bid_depth' | 'ask_depth', Rational | null>}
  | {status: 'UNAVAILABLE'; reason: string}
);

export type TradeInputReceipt = [receipt: number, kind: 'trade' | 'correction' | 'cancel', source: string, identity: string];

export type Feed = {
  last_failure?: {category: string; phase: string; provider_code: string | null; code: string} | null;
  source_session_id?: string;
  trade_reconciliation?: Record<string, TradeTape>;
  trade_reconciliation_inputs?: Record<string, TradeInputReceipt[]>;
  native_quote_analytics?: Record<string, NativeQuoteAnalytics>;
  channels?: string[];
  schema: string;
  state: string;
  phase: string;
  connection_count: number;
  symbol_health: Record<string, {state: string; retained_current_generation: number}>;
  session_evidence: Record<string, {state: string; authority: string}>;
  reason: string | null;
  generation: number;
  symbols: string[];
  history: Observation[];
  observations: Observation[];
  readiness: {ready: boolean; reason: string | null; symbol_limit: number | null; retained_observation_scope_current?: boolean};
  metrics: Record<string, Record<string, Rational | number | string | null>>;
  accepted_observations: number;
  out_of_order_observations: number;
  retention_evictions: number;
  consecutive_failures: number;
};

type SearchMatch = {symbol: string; name?: string; exchange?: string};

function fmtMetric(v: unknown): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'object' && 'numerator' in v && 'denominator' in v) return rational(v as Rational);
  return String(v);
}

function humanReadinessReason(reason: string | null | undefined): string {
  if (!reason) return 'Ready to connect on demand.';
  if (reason.includes('live_explicit_enable_required')) return 'Set GIG_ALPACA_IEX_STREAM_ENABLED=1 in local environment to enable live streaming.';
  if (reason.includes('alpaca_disabled_pending')) return 'Alpaca IEX permissions not yet enabled (set GIG_ALPACA_ENABLED=1, GIG_ALPACA_LOCAL_PROCESSING_APPROVED=1, and review flags).';
  if (reason.includes('alpaca_permission_reference')) return 'Set GIG_ALPACA_PERMISSION_REFERENCE in local environment.';
  if (reason.includes('credential') || reason.includes('key')) return 'Configure ALPACA_API_KEY_ID and ALPACA_API_SECRET_KEY in local environment.';
  return reason.replaceAll('_', ' ');
}

function feedStatusDisplay(feed: Feed | null, displayPaused: boolean, error: string): {label: string; tone: 'healthy' | 'warn' | 'neutral'} {
  if (error) return {label: 'Transport Error', tone: 'warn'};
  if (displayPaused) return {label: 'Paused', tone: 'warn'};
  if (!feed) return {label: 'Connecting…', tone: 'neutral'};
  if (feed.phase === 'SUBSCRIBED' && feed.state !== 'DISABLED') return {label: 'Live IEX', tone: 'healthy'};
  if (feed.state === 'CONNECTING' || feed.state === 'UPDATING') return {label: 'Connecting', tone: 'neutral'};
  if (feed.readiness.ready) return {label: 'Ready (Idle)', tone: 'healthy'};
  return {label: 'Setup Required', tone: 'warn'};
}

export default function LiveMarket({comparison = false, focus}: {comparison?: boolean; focus?: {symbol: string; revision: number}} = {}) {
  const [feed, setFeed] = useState<Feed | null>(null);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<string[]>(() => {
    try {
      const x = JSON.parse(localStorage.getItem('gig.iex.pins.v1') || 'null');
      if (Array.isArray(x) && x.length && x.length <= 30 && x.every(v => typeof v === 'string' && /^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(v)) && new Set(x).size === x.length) return x;
    } catch {}
    return ['AAPL', 'MSFT'];
  });
  const [activeSymbol, setActiveSymbol] = useState<string>(() => focus?.symbol || selected[0] || 'AAPL');
  const [bars, setBars] = useState(false);
  const [busy, setBusy] = useState(false);
  const [paused, setPaused] = useState<Feed | null>(null);
  const [cloud, setCloud] = useState(false);
  const [windowSize, setWindow] = useState(256);
  const [streamAttempt, setStreamAttempt] = useState(0);
  const [query, setQuery] = useState('');
  const [searchResults, setSearchResults] = useState<SearchMatch[]>([]);
  const [searchOpen, setSearchOpen] = useState(false);
  const [directoryCount, setDirectoryCount] = useState<number | null>(null);
  const [watch, setWatch] = useState<string[]>(() => {
    try {
      const x = JSON.parse(localStorage.getItem('gig.iex.watch.v1') || '[]');
      if (Array.isArray(x) && x.length <= 30 && x.every(s => typeof s === 'string' && /^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(s))) return Array.from(new Set(x));
    } catch {}
    return [];
  });

  useEffect(() => {
    if (!focus?.revision) return;
    const sym = focus.symbol;
    if (!/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(sym)) return;
    setActiveSymbol(sym);
    setWatch(w => Array.from(new Set([sym, ...w])).slice(0, 20));
    setSelected(prev => prev.includes(sym) ? prev : [...prev.slice(0, Math.max(0, (feed?.readiness.symbol_limit || 4) - 1)), sym]);
  }, [focus?.symbol, focus?.revision]);

  const directoryRequest = useRef<AbortController | null>(null);
  async function searchDirectory(value: string, openPopup = true) {
    directoryRequest.current?.abort();
    const controller = new AbortController();
    directoryRequest.current = controller;
    try {
      const raw = await request('/stocks/market-search?q=' + encodeURIComponent(value), undefined, 10000, controller.signal);
      if (controller.signal.aborted) return;
      const result = validateMarketDirectory(raw);
      setDirectoryCount(result.catalog_count);
      setSearchResults(result.results.slice(0, 12).map(r => {
        const extra = r as {symbol: string; company_name?: string; name?: string; exchange?: string};
        return {symbol: r.symbol, name: extra.company_name || extra.name, exchange: extra.exchange};
      }));
      if (openPopup) setSearchOpen(true);
    } catch {
      if (!controller.signal.aborted) setSearchResults([]);
    } finally {
      if (directoryRequest.current === controller) directoryRequest.current = null;
    }
  }

  useEffect(() => {
    void searchDirectory('', false);
    return () => directoryRequest.current?.abort();
  }, []);

  const stream = useRef<AbortController | null>(null);
  const command = useRef<AbortController | null>(null);
  useEffect(() => () => { command.current?.abort(); command.current = null; }, []);

  useEffect(() => {
    if (busy) return;
    const controller = new AbortController();
    stream.current = controller;
    async function connect() {
      for (let attempt = 0; !controller.signal.aborted && attempt < 5; attempt++) {
        try {
          await consumeMarketStream(controller.signal, raw => {
            if (controller.signal.aborted) return;
            setFeed(validateMarketState(raw));
            setError('');
          });
        } catch (e) {
          if (!controller.signal.aborted) setError((e as Error).message);
        }
        if (controller.signal.aborted) break;
        await new Promise<void>(resolve => {
          const done = () => { clearTimeout(timer); controller.signal.removeEventListener('abort', done); resolve(); };
          const timer = setTimeout(done, Math.min(16000, 1000 * 2 ** attempt));
          controller.signal.addEventListener('abort', done, {once: true});
        });
      }
      if (!controller.signal.aborted) setError('Browser push disconnected. Click Reconnect to resume.');
    }
    void connect();
    return () => { controller.abort(); if (stream.current === controller) stream.current = null; };
  }, [streamAttempt, busy]);

  useEffect(() => { try { localStorage.setItem('gig.iex.pins.v1', JSON.stringify(selected)); } catch {} }, [selected]);
  useEffect(() => { try { localStorage.setItem('gig.iex.watch.v1', JSON.stringify(watch)); } catch {} }, [watch]);

  const act = async (stop = false) => {
    if (command.current) return;
    const controller = new AbortController();
    command.current = controller;
    stream.current?.abort();
    setPaused(null);
    setFeed(null);
    setBusy(true);
    try {
      const state = await request('/stocks/live', stop ? {action: 'stop'} : {
        action: 'start',
        symbols: selected,
        channels: bars ? ['quotes', 'trades', 'bars'] : ['quotes', 'trades'],
      }, 10000, controller.signal);
      if (controller.signal.aborted) return;
      setFeed(validateMarketState(state));
      setError('');
    } catch (e) {
      if (!controller.signal.aborted) setError((e as Error).message);
    } finally {
      if (command.current === controller) { command.current = null; setBusy(false); }
    }
  };

  const pauseEligible = !!feed && !error && feed.readiness.retained_observation_scope_current !== false;
  const displayPaused = !!paused && pauseEligible && feed?.source_session_id === paused.source_session_id && feed?.generation === paused.generation;
  useEffect(() => { if (paused && !displayPaused) setPaused(null); }, [paused, displayPaused]);

  const shown = error || !pauseEligible ? null : displayPaused ? paused : feed;
  const limit = feed?.readiness.symbol_limit || 4;
  const rows = currentGeneration(shown?.history || [], shown?.generation ?? -1).slice(-windowSize);
  const symbols = shown?.symbols.length ? shown.symbols : selected;
  const currentSymbol = symbols.includes(activeSymbol) ? activeSymbol : (symbols[0] || activeSymbol);
  const statusBadge = feedStatusDisplay(feed, displayPaused, error);

  const pinSymbol = (sym: string) => {
    setActiveSymbol(sym);
    setSelected(prev => prev.includes(sym) ? prev : prev.length < limit ? [...prev, sym] : [...prev.slice(1), sym]);
    setSearchOpen(false);
    setQuery('');
  };

  const unpinSymbol = (sym: string) => {
    setSelected(prev => {
      const next = prev.filter(x => x !== sym);
      if (activeSymbol === sym && next.length) setActiveSymbol(next[0]);
      return next;
    });
  };

  const toggleWatch = (sym: string) => {
    setWatch(w => w.includes(sym) ? w.filter(x => x !== sym) : [sym, ...w].slice(0, 20));
  };

  const focusedRows = rows.filter(r => r.symbol === currentSymbol && r.kind === 'quote' && !r.out_of_order);

  return (
    <div className="equity-workspace" aria-label="Multi-stock market workspace">
      {/* Compact Institutional Market Control Bar */}
      <section className="panel equity-control-bar">
        <div className="equity-bar-top">
          <div className="equity-bar-left">
            <span className={'status ' + (statusBadge.tone === 'healthy' ? 'healthy' : statusBadge.tone === 'warn' ? 'danger' : 'neutral')}>
              <i />{statusBadge.label}
            </span>
            <form
              className="equity-search-box"
              onSubmit={e => { e.preventDefault(); void searchDirectory(query, true); }}
              onBlur={e => { if (e.relatedTarget instanceof Node && !e.currentTarget.contains(e.relatedTarget)) setSearchOpen(false); }}
            >
              <input
                aria-label="Search authorized stock directory"
                placeholder={directoryCount ? `Add symbol (${directoryCount.toLocaleString()} securities)…` : 'Search ticker or company…'}
                value={query}
                maxLength={80}
                onFocus={() => { if (searchResults.length) setSearchOpen(true); }}
                onChange={e => {
                  const v = e.target.value;
                  setQuery(v);
                  void searchDirectory(v, true);
                }}
              />
              <button type="submit">Find</button>
              {searchOpen && searchResults.length > 0 && (
                <div className="equity-search-dropdown" role="listbox" aria-label="Matching securities">
                  {searchResults.map(r => {
                    const isPinned = selected.includes(r.symbol);
                    const isWatched = watch.includes(r.symbol);
                    return (
                      <div key={r.symbol} className="equity-search-item" role="option" aria-selected={isPinned}>
                        <button type="button" className="equity-search-pick" onMouseDown={e => e.preventDefault()} onClick={() => pinSymbol(r.symbol)}>
                          <strong>{r.symbol}</strong>
                          <span>{r.name || r.exchange || 'Equity'}</span>
                        </button>
                        <button type="button" className="star-btn" aria-label={isWatched ? `Remove ${r.symbol} from watchlist` : `Save ${r.symbol} to watchlist`} onMouseDown={e => e.preventDefault()} onClick={() => toggleWatch(r.symbol)}>
                          {isWatched ? '★' : '☆'}
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </form>
          </div>

          <div className="equity-bar-actions">
            <label className="compact-check">
              <input type="checkbox" checked={bars} onChange={e => setBars(e.target.checked)} />1m Bars
            </label>
            <button type="button" className="primary-button" disabled={busy || !selected.length || selected.length > limit || !feed?.readiness.ready} onClick={() => void act(false)}>
              {feed?.phase === 'SUBSCRIBED' ? 'Update Stream' : 'Start Live Feed'}
            </button>
            <button type="button" disabled={busy || feed?.phase !== 'SUBSCRIBED'} onClick={() => void act(true)}>Stop</button>
            <button type="button" disabled={!pauseEligible} onClick={() => setPaused(displayPaused ? null : feed)}>
              {displayPaused ? 'Resume' : 'Pause'}
            </button>
            <select aria-label="Retained observation window" value={windowSize} onChange={e => setWindow(Number(e.target.value))}>
              <option value={32}>32 obs</option>
              <option value={64}>64 obs</option>
              <option value={256}>256 obs</option>
            </select>
            {error && <button type="button" onClick={() => setStreamAttempt(n => n + 1)}>Reconnect</button>}
          </div>
        </div>

        {/* Active Security Pills + Compact Watchlist */}
        <div className="equity-strip-row">
          <div className="symbol-pill-bar" role="group" aria-label="Active securities">
            <span className="strip-label">Active ({selected.length}/{limit})</span>
            {selected.map(s => (
              <span key={s} className={'symbol-chip' + (currentSymbol === s ? ' is-active' : '')}>
                <button type="button" className="chip-select" onClick={() => setActiveSymbol(s)}>{s}</button>
                <button type="button" className="chip-star" aria-label={`Toggle ${s} watchlist`} onClick={() => toggleWatch(s)}>{watch.includes(s) ? '★' : '☆'}</button>
                {selected.length > 1 && <button type="button" className="chip-remove" aria-label={`Remove ${s}`} onClick={() => unpinSymbol(s)}>×</button>}
              </span>
            ))}
          </div>

          {watch.length > 0 && (
            <div className="watchlist-pill-bar" aria-label="Saved watchlist">
              <span className="strip-label">★ Watchlist</span>
              {watch.slice(0, 8).map(s => (
                <button key={s} type="button" className={'watch-chip' + (selected.includes(s) ? ' pinned' : '')} onClick={() => pinSymbol(s)}>
                  {s}
                </button>
              ))}
            </div>
          )}
        </div>

        {feed && !feed.readiness.ready && (
          <div className="readiness-hint" role="status">
            <span>Live IEX stream standby: {humanReadinessReason(feed.readiness.reason)}</span>
            <span className="muted">Historical OHLCV analysis remains available in the 3D Studio below.</span>
          </div>
        )}
        {error && <div className="error-banner" role="alert">{error}</div>}
      </section>

      {/* Compact Institutional Market Watch Table */}
      <section className="panel" aria-label="Equity market summary table">
        <header className="panel-header">
          <div className="book-title-cluster">
            <h2>{comparison ? 'Multi-Stock Comparison' : 'Market Watch'}</h2>
            <span className="tag">IEX Level 1</span>
            <span className="tag">{symbols.length} {symbols.length === 1 ? 'security' : 'securities'}</span>
          </div>
          {comparison && (
            <button type="button" aria-pressed={cloud} onClick={() => setCloud(!cloud)}>
              {cloud ? 'Hide 3D Comparison' : '3D Comparison Cloud'}
            </button>
          )}
        </header>
        <div className="atlas-table-scroll" tabIndex={0}>
          <table className="market-watch-table">
            <thead>
              <tr>
                <th>Symbol</th>
                <th>Status</th>
                <th>Bid × Size</th>
                <th>Ask × Size</th>
                <th>Spread</th>
                <th>Last Print</th>
                <th>Mid Return</th>
                <th>Realized Vol</th>
              </tr>
            </thead>
            <tbody>
              {symbols.map(s => {
                const q = shown?.observations.find(x => x.symbol === s && x.kind === 'quote');
                const t = shown?.observations.find(x => x.symbol === s && x.kind === 'trade');
                const m = shown?.metrics[s];
                const isSelected = currentSymbol === s;
                const rowState = displayPaused ? 'PAUSED' : q?.state || shown?.symbol_health?.[s]?.state || 'IDLE';
                return (
                  <tr key={s} className={isSelected ? 'is-active-row' : ''} onClick={() => setActiveSymbol(s)}>
                    <th scope="row">
                      <button type="button" className="table-symbol-btn" onClick={() => setActiveSymbol(s)}>
                        <strong>{s}</strong>
                        {q?.instrument_metadata?.name && <small>{q.instrument_metadata.name}</small>}
                      </button>
                    </th>
                    <td><span className={'tag ' + (rowState === 'LIVE' ? 'healthy' : '')}>{rowState}</span></td>
                    <td className="num-cell bid-text">{q ? `${q.data.bid} × ${q.data.bid_size}` : '—'}</td>
                    <td className="num-cell ask-text">{q ? `${q.data.ask} × ${q.data.ask_size}` : '—'}</td>
                    <td className="num-cell">{fmtMetric(m?.spread)}</td>
                    <td className="num-cell">{t ? `${t.data.price} (${t.data.size})` : '—'}</td>
                    <td className="num-cell">{fmtMetric(m?.retained_mid_return)}</td>
                    <td className="num-cell">{fmtMetric(m?.realized_log_mid_volatility)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* Dedicated Prominent Quantitative 3D Studio for the Active Symbol */}
      <OptionalBoundary>
        <Suspense fallback={<div className="lab-loading" role="status">Loading Quantitative 3D Studio…</div>}>
          <ResearchLab
            defaultOpen={true}
            rows={rows}
            symbols={symbols}
            focusSymbol={currentSymbol}
            sourceStatus={displayPaused ? 'Paused' : error ? 'Offline' : shown?.phase || 'Idle'}
            liveReady={!!feed?.readiness.ready && !busy}
            onConnectLive={() => void act(false)}
          />
        </Suspense>
      </OptionalBoundary>

      {/* Focused Live Quote Trace (only rendered when live quotes exist for active symbol) */}
      {focusedRows.length > 0 && (
        <section className="panel" aria-label={`${currentSymbol} live quote trace`}>
          <header className="panel-header">
            <h2>{currentSymbol} · Live BBO Trace</h2>
            <span className="tag">{focusedRows.length} quotes</span>
          </header>
          <div className="panel-content">
            <QuoteTrace rows={focusedRows} />
          </div>
        </section>
      )}

      {cloud && (
        <OptionalBoundary>
          <Suspense fallback={<p role="status">Loading 3D comparison…</p>}>
            <Cloud rows={rows} symbols={symbols} initialMode={comparison ? 'comparison' : 'quotes'} />
          </Suspense>
        </OptionalBoundary>
      )}

      {!displayPaused && pauseEligible && feed?.readiness.ready && feed.phase === 'SUBSCRIBED' && feed.source_session_id && (
        <IexBackfill key={feed.source_session_id + ':' + feed.generation} capture={feed.source_session_id} generation={feed.generation} />
      )}
      {shown?.trade_reconciliation && <TradeTapePanel tapes={shown.trade_reconciliation} />}
      {comparison && <HistoricalMarket symbols={symbols} />}

      <details className="analytical-disclosure">
        <summary>Source diagnostics &amp; boundaries</summary>
        <div className="panel-content">
          <div className="integrity-item"><span>Transport phase</span><b>{feed?.phase || 'Idle'}</b></div>
          <div className="integrity-item"><span>Accepted observations</span><b>{feed?.accepted_observations || 0}</b></div>
          <div className="integrity-item"><span>Out-of-order / Evicted</span><b>{feed?.out_of_order_observations || 0} / {feed?.retention_evictions || 0}</b></div>
          <div className="integrity-item"><span>Readiness reason</span><b>{feed?.readiness.reason || 'Ready'}</b></div>
          {feed?.last_failure && (
            <div className="integrity-item"><span>Last failure</span><b>{feed.last_failure.category} · {feed.last_failure.phase} · {feed.last_failure.provider_code ?? feed.last_failure.code}</b></div>
          )}
          <p className="muted">IEX venue-limited Level 1 quotes and prints only. No SIP/NBBO, Level 2 depth, or trading endpoints.</p>
        </div>
      </details>
    </div>
  );
}

function QuoteTrace({rows}: {rows: Observation[]}) {
  const values = rows.flatMap(r => [Number(r.data.bid), Number(r.data.ask)]).filter(Number.isFinite);
  if (!values.length) return null;
  const lo = Math.min(...values), hi = Math.max(...values), span = hi - lo || 1;
  const toX = (i: number) => 56 + (i / Math.max(1, rows.length - 1)) * 640;
  const toY = (v: number) => hi === lo ? 80 : 145 - ((v - lo) / span) * 120;
  const bidPts = rows.map((r, i) => `${toX(i).toFixed(1)},${toY(Number(r.data.bid)).toFixed(1)}`).join(' ');
  const askPts = rows.map((r, i) => `${toX(i).toFixed(1)},${toY(Number(r.data.ask)).toFixed(1)}`).join(' ');
  return (
    <figure className="quote-trace-figure">
      <svg viewBox="0 0 720 170" role="img" aria-label="Live bid and ask quote trajectory">
        <line x1="56" y1="25" x2="696" y2="25" stroke="currentColor" strokeOpacity="0.1" />
        <line x1="56" y1="85" x2="696" y2="85" stroke="currentColor" strokeOpacity="0.1" />
        <line x1="56" y1="145" x2="696" y2="145" stroke="currentColor" strokeOpacity="0.2" />
        <text x="50" y="29" textAnchor="end" className="heatmap-tick">{formatPrice(hi)}</text>
        <text x="50" y="89" textAnchor="end" className="heatmap-tick">{formatPrice((lo + hi) / 2)}</text>
        <text x="50" y="149" textAnchor="end" className="heatmap-tick">{formatPrice(lo)}</text>
        <polyline fill="none" stroke="var(--bid)" strokeWidth="1.6" points={bidPts} />
        <polyline fill="none" stroke="var(--ask)" strokeWidth="1.6" points={askPts} />
        <text x="56" y="164" className="heatmap-tick">{formatTimeLabel(rows[0].timestamp, 0)}</text>
        <text x="696" y="164" textAnchor="end" className="heatmap-tick">{formatTimeLabel(rows.at(-1)!.timestamp, 0)}</text>
      </svg>
    </figure>
  );
}
