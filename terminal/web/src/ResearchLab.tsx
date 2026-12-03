import {lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import type {TerminalState} from './contracts';
import type {Observation} from './LiveMarket';
import {MODELS, buildResearchPlot, compatibleModels, equityBarResearch, nativeResearch, syntheticResearch, levelOneResearch} from './research3d';
import type {ResearchModel, ResearchSource} from './research3d';
import {PLAYBACK_SPEEDS, chronologicalOrdinals, nextPlaybackStep, playbackIntervalMs, startOrdinal, type PlaybackSpeed} from './playback';
import {request} from './api';
import {validateHistory} from './historicalMarket';
import {historicalRequestError} from './barChart';
import {OptionalBoundary} from './OptionalBoundary';
import './research3d.css';
import {authoredResearchBundle} from './researchExport';

const Scene = lazy(() => import('./ResearchScene'));
const authored = syntheticResearch();
const empty: ResearchSource = {id: 'none', origin: 'UNAVAILABLE', provider: 'unavailable', coverage: 'No input', symbols: [], books: [], events: [], quotes: [], notes: []};
const emptyPlot = buildResearchPlot(empty, 'height', '', 0);

const modelShortNames: Record<ResearchModel, string> = {
  height: 'Liquidity Terrain',
  canyon: 'Cumulative Depth Canyon',
  events: 'Order Event Cloud',
  vwap: 'Execution VWAP Corridor',
  flow: 'Order Flow & VPIN',
  wheel: 'Depth Rank Wheel',
  dome: 'Volatility Dome',
  ribbon: 'Bid-Ask Spread Ribbon',
  quote_liquidity: 'BBO Quote Size',
  quote_imbalance: 'Quote-Size Imbalance',
  equity_trades: 'Price & Volume Bars',
  price_return: 'Price & Return',
  realized_vol: 'Realized Volatility Surface',
  multi_compare: 'Multi-Security Comparison',
};

const modelRequirement: Record<ResearchModel, string> = {
  height: 'requires L2/L3 depth',
  canyon: 'requires L2/L3 depth',
  wheel: 'requires L2/L3 depth',
  events: 'requires L3 events',
  vwap: 'requires L3 executions',
  flow: 'requires signed L3 flow',
  ribbon: 'requires quotes',
  quote_liquidity: 'requires quotes',
  quote_imbalance: 'requires quotes',
  equity_trades: 'requires trades or bars',
  price_return: 'requires bars or quotes',
  realized_vol: 'requires ≥5 bars/quotes',
  dome: 'requires ≥9 bars/quotes',
  multi_compare: 'requires ≥2 securities',
};

const modelMinSamples: Record<ResearchModel, number> = {
  height: 2,
  canyon: 2,
  events: 2,
  vwap: 2,
  flow: 2,
  wheel: 2,
  ribbon: 2,
  quote_liquidity: 2,
  quote_imbalance: 2,
  equity_trades: 2,
  price_return: 3,
  realized_vol: 6,
  dome: 10,
  multi_compare: 2,
};

const isoDay = (daysAgo: number) => new Date(Date.now() - daysAgo * 86400000).toISOString().slice(0, 10);

export default function ResearchLab({
  history = [],
  rows,
  symbols = [],
  focusSymbol,
  suppliedSource,
  sourceStatus = 'Retained',
  defaultOpen = false,
  onConnectLive,
  liveReady = false,
}: {
  history?: TerminalState[];
  rows?: Observation[];
  symbols?: string[];
  focusSymbol?: string;
  suppliedSource?: ResearchSource;
  sourceStatus?: string;
  defaultOpen?: boolean;
  onConnectLive?: () => void;
  liveReady?: boolean;
}) {
  const equityContext = Boolean(suppliedSource || rows !== undefined || symbols.length > 0);
  // 1. Camera movement (independent; automatic orbit off by default)
  const [orbitPaused, setOrbitPaused] = useState(true);
  // 2. Live ingestion freeze (independent of historical playback & camera)
  const [frozen, setFrozen] = useState<ResearchSource | null>(null);
  // 3. Chronological historical playback (independent of live updates & camera)
  const [playbackActive, setPlaybackActive] = useState(false);
  const [playbackSpeed, setPlaybackSpeed] = useState<PlaybackSpeed>(1);
  const [playbackLoop, setPlaybackLoop] = useState(false);
  const [cursor, setCursor] = useState<number | null>(null);

  const [open, setOpen] = useState(defaultOpen);
  const [sourceId, setSource] = useState<string>(suppliedSource ? 'historical-bars' : rows ? 'iex-retained' : 'native-retained');
  const [model, setModel] = useState<ResearchModel>(
    suppliedSource
      ? (suppliedSource.bars?.length ? 'price_return' : suppliedSource.barDerived ? 'dome' : 'ribbon')
      : rows ? 'ribbon' : 'height',
  );
  const [selection, setSelection] = useState(focusSymbol || '');
  const [depth, setDepth] = useState(6);
  const [side, setSide] = useState<'both' | 'bid' | 'ask'>('both');
  const [voxels, setVoxels] = useState(true);
  const [logScale, setLogScale] = useState(false);
  const [failed, setFailed] = useState(false);
  const [twoD, setTwoD] = useState(false);
  const [page, setPage] = useState(0);
  const [exportError, setExportError] = useState('');

  const [histTimeframe, setHistTimeframe] = useState<'1Day' | '1Hour' | '1Min'>('1Day');
  const [fetchedHistory, setFetchedHistory] = useState<{symbol: string; source: ResearchSource} | null>(null);
  const [histBusy, setHistBusy] = useState(false);
  const [histError, setHistError] = useState('');
  const histVersion = useRef(0);

  // Reset playback & prevent cross-symbol leakage whenever the focused symbol changes
  useEffect(() => {
    if (focusSymbol) {
      setSelection(focusSymbol);
      setFrozen(null);
      setPlaybackActive(false);
      setCursor(null);
      setPage(0);
      setHistError('');
      if (fetchedHistory && fetchedHistory.symbol !== focusSymbol) {
        setFetchedHistory(null);
        if (sourceId === 'fetched-history') {
          setSource(suppliedSource ? 'historical-bars' : rows ? 'iex-retained' : 'native-retained');
        }
      }
    }
  }, [focusSymbol]);

  const activeFetched = fetchedHistory && (!selection || fetchedHistory.symbol === selection) ? fetchedHistory.source : null;

  const source = useMemo(() => {
    if (!open) return empty;
    if (sourceId === 'authored-research-v1') return authored;
    if (sourceId === 'fetched-history' && activeFetched) return activeFetched;
    if (suppliedSource) return suppliedSource;
    if (rows) return levelOneResearch(rows, symbols);
    return nativeResearch(history);
  }, [open, sourceId, activeFetched, suppliedSource, rows, symbols, history]);

  const displayed = frozen || source;
  const availableSymbols = useMemo(() => {
    const set = new Set<string>([...displayed.symbols, ...symbols]);
    if (focusSymbol) set.add(focusSymbol);
    return [...set];
  }, [displayed.symbols, symbols, focusSymbol]);

  const symbol = selection && availableSymbols.includes(selection) ? selection : availableSymbols[0] || '';

  const sortedOrdinals = useMemo(() => {
    const raw = [
      ...displayed.books,
      ...displayed.events,
      ...displayed.quotes,
      ...(displayed.trades || []),
      ...(displayed.bars || []),
      ...(displayed.barDerived || []),
    ].filter(r => r.symbol === symbol).map(r => r.ordinal);
    return chronologicalOrdinals(raw);
  }, [displayed, symbol]);

  const first = sortedOrdinals[0] ?? 0;
  const last = sortedOrdinals.at(-1) ?? 0;
  const end = cursor === null ? last : Math.max(first, Math.min(last, cursor));
  const minVisible = modelMinSamples[model] || 2;

  // Evaluate model compatibility across the full retained dataset for this symbol
  const eligible = useMemo(() => open ? compatibleModels(displayed, symbol) : [], [open, displayed, symbol]);

  useEffect(() => {
    if (!open || !eligible.length) return;
    if (!eligible.includes(model)) {
      const preferred: ResearchModel[] = ['price_return', 'height', 'ribbon', 'equity_trades', 'realized_vol'];
      const next = preferred.find(m => eligible.includes(m)) || eligible[0];
      setModel(next);
      setPage(0);
    }
  }, [open, eligible, model]);

  // Chronological historical playback loop (advances strictly through genuine retained ordinals)
  useEffect(() => {
    if (!open || !playbackActive || sortedOrdinals.length < 2) return;
    const ms = playbackIntervalMs(playbackSpeed);
    const timer = window.setInterval(() => {
      setCursor(prev => {
        const step = nextPlaybackStep(sortedOrdinals, prev, playbackLoop, minVisible);
        if (step.done) {
          setPlaybackActive(false);
        }
        return step.ordinal;
      });
    }, ms);
    return () => window.clearInterval(timer);
  }, [open, playbackActive, playbackSpeed, playbackLoop, sortedOrdinals, minVisible]);

  const plot = useMemo(() => open ? buildResearchPlot(displayed, model, symbol, end, depth, side) : emptyPlot, [open, displayed, model, symbol, end, depth, side]);
  const onFailure = useCallback(() => setFailed(true), []);

  const togglePlay = () => {
    if (sortedOrdinals.length < 2) return;
    if (playbackActive) {
      setPlaybackActive(false);
      return;
    }
    if (cursor === null || cursor >= last) {
      setCursor(startOrdinal(sortedOrdinals, minVisible));
    }
    setPlaybackActive(true);
  };

  const restartPlayback = () => {
    if (sortedOrdinals.length < 2) return;
    setCursor(startOrdinal(sortedOrdinals, minVisible));
    setPlaybackActive(true);
    setPage(0);
  };

  const followLatest = () => {
    setPlaybackActive(false);
    setFrozen(null);
    setCursor(null);
    setPage(0);
  };

  const stepBy = (delta: -1 | 1) => {
    if (!sortedOrdinals.length) return;
    setPlaybackActive(false);
    const curIdx = sortedOrdinals.findIndex(o => o >= end);
    const baseIdx = curIdx < 0 ? sortedOrdinals.length - 1 : curIdx;
    const nextIdx = Math.max(0, Math.min(sortedOrdinals.length - 1, baseIdx + delta));
    setCursor(sortedOrdinals[nextIdx]);
    setPage(0);
  };

  const loadHistoricalBars = async (targetSymbol = symbol, tf = histTimeframe) => {
    if (!targetSymbol || histBusy) return;
    const v = ++histVersion.current;
    setHistBusy(true);
    setHistError('');
    try {
      const days = tf === '1Min' ? 5 : tf === '1Hour' ? 21 : 90;
      const raw = await request('/stocks/market-history', {
        symbol: targetSymbol,
        kind: 'bars',
        timeframe: tf,
        start: isoDay(days),
        end: isoDay(0),
        max_pages: 4,
      }, 30000);
      if (v !== histVersion.current) return;
      const validated = validateHistory(raw, targetSymbol, 'bars');
      const barSource = equityBarResearch(targetSymbol, validated.records as {timestamp?: string; open?: string; high?: string; low?: string; close?: string; volume?: string}[], validated.origin, `alpaca / ${tf} bars`);
      setFetchedHistory({symbol: targetSymbol, source: barSource});
      setSource('fetched-history');
      setFrozen(null);
      const barOrds = chronologicalOrdinals((barSource.bars || []).map(b => b.ordinal));
      // Start chronological playback automatically when historical bars arrive!
      if (barOrds.length >= 4) {
        setCursor(startOrdinal(barOrds, 3));
        setPlaybackActive(true);
      } else {
        setCursor(null);
        setPlaybackActive(false);
      }
      setPage(0);
    } catch (e) {
      if (v === histVersion.current) setHistError(historicalRequestError(e));
    } finally {
      if (v === histVersion.current) setHistBusy(false);
    }
  };

  const exportAuthored = async () => {
    try {
      const bundle = authoredResearchBundle(displayed, model, symbol, end, depth, side);
      const text = JSON.stringify(bundle);
      const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text)))).map(b => b.toString(16).padStart(2, '0')).join('');
      const url = URL.createObjectURL(new Blob([JSON.stringify({payload: bundle, payload_sha256: digest}, null, 2)], {type: 'application/json'}));
      const a = document.createElement('a');
      a.href = url;
      a.download = 'gig-authored-research.json';
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 0);
      setExportError('');
    } catch (e) {
      setExportError((e as Error).message);
    }
  };

  const hasData = plot.marks.length > 0;
  const currentStepIdx = sortedOrdinals.length ? Math.max(1, sortedOrdinals.findIndex(o => o >= end) + 1) : 0;

  return (
    <section className="panel advanced-research" aria-label="3D quantitative laboratory">
      <header className="panel-header lab-header">
        <div className="lab-title-group">
          <h2>Quantitative 3D Studio</h2>
          {open && (
            <div className="lab-badges" data-testid="advanced-provenance">
              <span className="lab-pill symbol">{symbol || 'NO SYMBOL'}</span>
              <span className="lab-pill">{displayed.origin === 'UNAVAILABLE' ? sourceStatus : displayed.origin}</span>
              {sortedOrdinals.length > 0 && (
                <span className="lab-pill muted">{currentStepIdx} / {sortedOrdinals.length}</span>
              )}
            </div>
          )}
        </div>
        <button type="button" className="lab-toggle-btn" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? 'Collapse' : 'Open 3D Studio'}
        </button>
      </header>

      {open && (
        <div className="panel-content lab-body">
          {/* Consolidated Compact Studio Toolbar */}
          <div className="lab-toolbar" role="toolbar" aria-label="Visualization controls">
            <label className="tool-select">
              <span>Model</span>
              <select aria-label="Research model" value={model} onChange={e => { setModel(e.target.value as ResearchModel); setPage(0); }}>
                {MODELS.map(([id]) => {
                  const ok = eligible.length === 0 || eligible.includes(id);
                  return (
                    <option key={id} value={id} disabled={!ok && eligible.length > 0}>
                      {modelShortNames[id]}{!ok && eligible.length > 0 ? ` (${modelRequirement[id]})` : ''}
                    </option>
                  );
                })}
              </select>
            </label>

            <label className="tool-select">
              <span>Security</span>
              <select
                aria-label="Research symbol"
                value={symbol}
                disabled={!availableSymbols.length}
                onChange={e => {
                  const next = e.target.value;
                  setSelection(next);
                  setPlaybackActive(false);
                  setCursor(null);
                  setHistError('');
                  if (fetchedHistory && fetchedHistory.symbol !== next) {
                    setFetchedHistory(null);
                    if (sourceId === 'fetched-history') setSource(suppliedSource ? 'historical-bars' : rows ? 'iex-retained' : 'native-retained');
                  }
                  setPage(0);
                }}
              >
                {availableSymbols.map(s => <option key={s} value={s}>{s}</option>)}
              </select>
            </label>

            <label className="tool-select">
              <span>Source</span>
              <select aria-label="Research source" value={sourceId} onChange={e => {
                const next = e.target.value;
                setSource(next);
                setFrozen(null);
                setPlaybackActive(false);
                setCursor(null);
                if (next === 'authored-research-v1') setSelection(authored.symbols[0] || '');
                else if (focusSymbol) setSelection(focusSymbol);
                setPage(0);
              }}>
                <option value={suppliedSource ? 'historical-bars' : rows ? 'iex-retained' : 'native-retained'}>
                  {suppliedSource ? 'Historical OHLCV' : rows ? 'Live IEX L1' : 'Native Depth'}
                </option>
                {activeFetched && <option value="fetched-history">Loaded Historical Bars</option>}
                <option value="authored-research-v1">Authored Fixture</option>
              </select>
            </label>

            {equityContext && symbol && sourceId !== 'authored-research-v1' && (
              <div className="tool-hist-group">
                <select aria-label="Historical bar interval" value={histTimeframe} onChange={e => setHistTimeframe(e.target.value as typeof histTimeframe)}>
                  <option value="1Day">1D</option>
                  <option value="1Hour">1H</option>
                  <option value="1Min">1M</option>
                </select>
                <button type="button" className="primary-button" disabled={histBusy} onClick={() => void loadHistoricalBars(symbol, histTimeframe)}>
                  {histBusy ? 'Loading…' : 'Load Historical'}
                </button>
              </div>
            )}

            {['height', 'canyon', 'wheel'].includes(model) && (
              <label className="tool-select compact">
                <span>Depth</span>
                <select aria-label="Depth levels" value={depth} onChange={e => { setDepth(Number(e.target.value)); setPage(0); }}>
                  {[3, 6, 12].map(v => <option key={v} value={v}>Top {v}</option>)}
                </select>
              </label>
            )}

            {['height', 'canyon', 'wheel', 'events'].includes(model) && (
              <label className="tool-select compact">
                <span>Side</span>
                <select aria-label="Book / event side" value={side} onChange={e => { setSide(e.target.value as typeof side); setPage(0); }}>
                  <option value="both">Both</option>
                  <option value="bid">Bids</option>
                  <option value="ask">Asks</option>
                </select>
              </label>
            )}

            {model === 'events' && (
              <label className="tool-select compact">
                <span>Glyph</span>
                <select aria-label="Event glyph" value={voxels ? 'voxel' : 'point'} onChange={e => setVoxels(e.target.value === 'voxel')}>
                  <option value="voxel">Voxels</option>
                  <option value="point">Points</option>
                </select>
              </label>
            )}

            <div className="tool-group">
              <button type="button" disabled={!hasData} aria-pressed={logScale} onClick={() => setLogScale(v => !v)} title="Toggle linear / log vertical scale">
                {logScale ? 'Log Y' : 'Lin Y'}
              </button>
              <button type="button" disabled={!hasData} aria-pressed={!!frozen} onClick={() => setFrozen(frozen ? null : source)} title="Freeze or resume live feed ingestion independently of playback">
                {frozen ? 'Unfreeze' : 'Freeze Feed'}
              </button>
              <button type="button" disabled={!hasData} aria-pressed={twoD || failed} onClick={() => { if (failed) { setFailed(false); setTwoD(false); } else setTwoD(!twoD); }}>
                {failed ? 'Retry 3D' : twoD ? '3D' : '2D'}
              </button>
              {displayed.id === 'authored-research-v1' && (
                <button type="button" onClick={() => void exportAuthored()} title="Export verified fixture JSON">Export</button>
              )}
            </div>
          </div>

          {histError && <div className="error-banner" role="alert"><span>{histError}</span><button type="button" onClick={() => setHistError('')}>×</button></div>}
          {exportError && <div className="error-banner" role="alert">{exportError}</div>}

          {/* Dedicated Chronological Historical Playback Bar */}
          {sortedOrdinals.length > 1 && (
            <div className="lab-timeline" role="toolbar" aria-label="Historical playback controls">
              <button type="button" className="step-btn" onClick={restartPlayback} aria-label="Restart historical playback" title="Restart from beginning">⏮</button>
              <button
                type="button"
                className={'play-toggle-btn' + (playbackActive ? ' is-playing' : '')}
                aria-pressed={playbackActive}
                aria-label={playbackActive ? 'Pause historical playback' : 'Play historical playback'}
                onClick={togglePlay}
              >
                {playbackActive ? '⏸ Pause' : '▶ Play'}
              </button>
              <button type="button" className="step-btn" disabled={end <= first} onClick={() => stepBy(-1)} aria-label="Previous observation">‹</button>
              <input
                aria-label="Research time navigation"
                type="range"
                min={first}
                max={Math.max(first, last)}
                value={end}
                onChange={e => { setPlaybackActive(false); setCursor(Number(e.target.value)); setPage(0); }}
              />
              <button type="button" className="step-btn" disabled={end >= last} onClick={() => stepBy(1)} aria-label="Next observation">›</button>
              <select
                aria-label="Playback speed"
                className="speed-select"
                value={playbackSpeed}
                onChange={e => setPlaybackSpeed(Number(e.target.value) as PlaybackSpeed)}
              >
                {PLAYBACK_SPEEDS.map(s => <option key={s} value={s}>{s}×</option>)}
              </select>
              <button
                type="button"
                aria-pressed={playbackLoop}
                aria-label="Toggle loop playback"
                onClick={() => setPlaybackLoop(v => !v)}
                title="Loop continuous chronological playback"
              >
                ↻ Loop
              </button>
              <button
                type="button"
                className={'follow-btn' + (cursor === null && !playbackActive && !frozen ? ' active' : '')}
                onClick={followLatest}
                title="Follow latest real-time observations"
              >
                Latest
              </button>
              <span className="timeline-readout" data-testid="playback-status">
                {playbackActive ? `Playing ${playbackSpeed}×` : frozen ? 'Frozen' : cursor === null ? 'Follow' : `Obs ${currentStepIdx}/${sortedOrdinals.length}`}
              </span>
            </div>
          )}

          {!hasData ? (
            <div className="lab-empty-card" role="status">
              <div className="lab-empty-copy">
                <strong>No {symbol || 'selected'} observations loaded</strong>
                <p>
                  {equityContext
                    ? `Load authorized historical OHLCV bars for ${symbol || 'this security'}, start the live IEX stream, or preview the authored fixture.`
                    : `Select a source with compatible observations for ${modelShortNames[model]}, or preview the authored fixture.`}
                </p>
              </div>
              <div className="lab-empty-actions">
                {equityContext && symbol && (
                  <button type="button" className="primary-button" disabled={histBusy} onClick={() => void loadHistoricalBars(symbol, histTimeframe)}>
                    {histBusy ? 'Loading bars…' : `Load ${symbol} historical data`}
                  </button>
                )}
                {onConnectLive && (
                  <button type="button" disabled={!liveReady} onClick={onConnectLive}>
                    Connect live feed
                  </button>
                )}
                <button type="button" onClick={() => { setSource('authored-research-v1'); setSelection(authored.symbols[0] || ''); setFrozen(null); setPlaybackActive(false); setCursor(null); setPage(0); }}>
                  Preview authored fixture
                </button>
              </div>
            </div>
          ) : !twoD && !failed ? (
            <OptionalBoundary fallback={<Research2D plot={plot} />}>
              <Suspense fallback={<div className="lab-loading" role="status">Initializing 3D WebGL renderer…</div>}>
                <Scene plot={plot} voxels={model === 'events' && voxels} logScale={logScale} onFailure={onFailure} orbitPaused={orbitPaused} onOrbitToggle={() => setOrbitPaused(value => !value)} />
              </Suspense>
            </OptionalBoundary>
          ) : (
            <Research2D plot={plot} note={failed ? 'WebGL unavailable — 2D projection active' : undefined} />
          )}

          {hasData && (
            <div className="lab-footer">
              <div className="lab-axis-strip" aria-label="Research axes">
                {(plot.titles || plot.axes).map((a, i) => <span key={i}><b>{['X', 'Y', 'Z'][i]}</b> {a}</span>)}
              </div>
              <div className="lab-disclosures">
                <details>
                  <summary>Info &amp; provenance</summary>
                  <div className="lab-popover">
                    {plot.notes.map((n, i) => <p key={i}>{n}</p>)}
                    <div className="research-summaries">{plot.summary.map((s, i) => <span key={i}>{s}</span>)}</div>
                  </div>
                </details>
                <details>
                  <summary>Data table ({plot.marks.length})</summary>
                  <div className="atlas-table-scroll" tabIndex={0}>
                    <table>
                      <caption>{modelShortNames[model]}</caption>
                      <thead><tr><th>Slice</th><th>Value</th><th>Inspection</th></tr></thead>
                      <tbody>
                        {plot.marks.slice(Math.min(page, Math.max(0, Math.ceil(plot.marks.length / 24) - 1)) * 24, Math.min(page, Math.max(0, Math.ceil(plot.marks.length / 24) - 1)) * 24 + 24).map((m, i) => (
                          <tr key={i}><td>{m.ordinal}</td><td>{Number.isFinite(m.value) ? m.value.toPrecision(6) : '—'}</td><td>{m.label}</td></tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {plot.marks.length > 24 && (
                    <div className="inline-controls">
                      <button type="button" disabled={page === 0} onClick={() => setPage(n => n - 1)}>Prev</button>
                      <button type="button" disabled={(page + 1) * 24 >= plot.marks.length} onClick={() => setPage(n => n + 1)}>Next</button>
                    </div>
                  )}
                </details>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

function Research2D({plot, note}: {plot: ReturnType<typeof buildResearchPlot>; note?: string}) {
  const xTicks = plot.ticks?.x || [];
  const yTicks = plot.ticks?.y || [];
  const toX = (x: number) => 56 + (x + 6.5) / 13 * 630;
  const toY = (y: number) => 242 - Math.min(5.2, Math.max(0, y)) / 5.2 * 212;
  return (
    <figure className="research-2d">
      {note && <figcaption className="lab-2d-note" role="status">{note}</figcaption>}
      <svg viewBox="0 0 720 276" role="img" aria-label="2D projection of X and Y axes">
        {[0, 1, 2, 3, 4].map(i => {
          const y = 30 + i * 53;
          return <line key={i} x1="56" y1={y} x2="686" y2={y} stroke="currentColor" strokeOpacity="0.1" />;
        })}
        <path d="M56 26V242H686" fill="none" stroke="currentColor" strokeOpacity="0.35" />
        {yTicks.map((t, i) => (
          <text key={i} x="50" y={toY(t.at) + 3} textAnchor="end" fontSize="10" fill="currentColor" fillOpacity="0.65">{t.label}</text>
        ))}
        {xTicks.map((t, i) => (
          <text key={i} x={toX(t.at)} y="260" textAnchor="middle" fontSize="10" fill="currentColor" fillOpacity="0.65">{t.label}</text>
        ))}
        {plot.lines.map((line, li) => (
          <polyline
            key={li}
            fill="none"
            stroke={line.color}
            strokeWidth="1.5"
            strokeOpacity="0.65"
            points={line.points.map(p => `${toX(p[0]).toFixed(1)},${toY(p[1]).toFixed(1)}`).join(' ')}
          />
        ))}
        {plot.marks.map((m, i) => (
          <circle key={i} cx={toX(m.x)} cy={toY(m.y)} r={3} fill={m.color} fillOpacity="0.9">
            <title>{m.label}</title>
          </circle>
        ))}
      </svg>
    </figure>
  );
}
