import {lazy, Suspense, useCallback, useEffect, useMemo, useState} from 'react';
import type {TerminalState} from './contracts';
import type {Observation} from './LiveMarket';
import {MODELS, buildResearchPlot, compatibleModels, nativeResearch, syntheticResearch, levelOneResearch} from './research3d';
import type {ResearchModel, ResearchSource} from './research3d';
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
  equity_trades: 'Price & Volume Bars',
  price_return: 'Price & Return Curtain',
  realized_vol: 'Realized Volatility Surface',
};

export default function ResearchLab({
  history = [],
  rows,
  symbols = [],
  focusSymbol,
  suppliedSource,
  sourceStatus = 'Retained',
  defaultOpen = false,
}: {
  history?: TerminalState[];
  rows?: Observation[];
  symbols?: string[];
  focusSymbol?: string;
  suppliedSource?: ResearchSource;
  sourceStatus?: string;
  defaultOpen?: boolean;
}) {
  // Automatic camera rotation is disabled by default; camera motion never simulates market updates.
  const [orbitPaused, setOrbitPaused] = useState(true);
  const [open, setOpen] = useState(defaultOpen);
  const [sourceId, setSource] = useState(suppliedSource ? 'historical-bars' : rows ? 'iex-retained' : 'native-retained');
  const [model, setModel] = useState<ResearchModel>(
    suppliedSource
      ? (suppliedSource.bars?.length ? 'price_return' : suppliedSource.barDerived ? 'dome' : 'ribbon')
      : rows ? 'ribbon' : 'height',
  );
  const [selection, setSelection] = useState('');
  const [cursor, setCursor] = useState<number | null>(null);
  const [depth, setDepth] = useState(6);
  const [side, setSide] = useState<'both' | 'bid' | 'ask'>('both');
  const [voxels, setVoxels] = useState(true);
  const [logScale, setLogScale] = useState(false);
  const [failed, setFailed] = useState(false);
  const [twoD, setTwoD] = useState(false);
  const [page, setPage] = useState(0);
  const [frozen, setFrozen] = useState<ResearchSource | null>(null);
  const [exportError, setExportError] = useState('');

  useEffect(() => {
    if (focusSymbol) {
      setSelection(focusSymbol);
      setFrozen(null);
      setCursor(null);
      setPage(0);
    }
  }, [focusSymbol]);

  const source = useMemo(
    () => !open ? empty : sourceId === 'authored-research-v1' ? authored : suppliedSource || (rows ? levelOneResearch(rows, symbols) : nativeResearch(history)),
    [open, sourceId, rows, symbols, history, suppliedSource],
  );
  const displayed = frozen || source;
  const symbol = selection && (displayed.symbols.includes(selection) || selection === focusSymbol) ? selection : displayed.symbols[0] || '';
  const positions = useMemo(
    () => [...displayed.books, ...displayed.events, ...displayed.quotes, ...(displayed.trades || []), ...(displayed.bars || []), ...(displayed.barDerived || [])]
      .filter(r => r.symbol === symbol).map(r => r.ordinal),
    [displayed, symbol],
  );
  const last = Math.max(0, ...positions);
  const first = positions.length ? Math.min(...positions) : 0;
  const end = cursor === null ? last : Math.max(first, Math.min(last, cursor));
  const eligible = useMemo(() => open ? compatibleModels(displayed, symbol) : [], [open, displayed, symbol]);
  const plot = useMemo(() => open ? buildResearchPlot(displayed, model, symbol, end, depth, side) : emptyPlot, [open, displayed, model, symbol, end, depth, side]);
  const onFailure = useCallback(() => setFailed(true), []);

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
  const clear = () => { setCursor(null); setPage(0); };

  return (
    <section className="panel advanced-research" aria-label="3D quantitative laboratory">
      <header className="panel-header lab-header">
        <div className="lab-title-group">
          <h2>3D Quantitative Studio</h2>
          {open && (
            <div className="lab-badges" data-testid="advanced-provenance">
              <span className="lab-pill symbol">{symbol || 'NO SYMBOL'}</span>
              <span className="lab-pill">{displayed.origin}</span>
              <span className="lab-pill muted">{displayed.id === 'authored-research-v1' ? 'Authored fixture' : sourceStatus}</span>
              <span className="lab-pill muted">{positions.length} pts</span>
            </div>
          )}
        </div>
        <button type="button" className="lab-toggle-btn" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? 'Collapse' : 'Open 3D Studio'}
        </button>
      </header>

      {open && (
        <div className="panel-content lab-body">
          <div className="lab-toolbar" role="toolbar" aria-label="Visualization controls">
            <label className="tool-select">
              <span>Model</span>
              <select aria-label="Research model" value={model} onChange={e => { setModel(e.target.value as ResearchModel); setPage(0); }}>
                {MODELS.map(([id]) => <option key={id} value={id}>{modelShortNames[id]}</option>)}
              </select>
            </label>

            <label className="tool-select">
              <span>Security</span>
              <select aria-label="Research symbol" value={symbol} disabled={!displayed.symbols.length} onChange={e => { setSelection(e.target.value); clear(); }}>
                {symbol && !displayed.symbols.includes(symbol) && <option value={symbol}>{symbol} (no input)</option>}
                {displayed.symbols.map(s => <option key={s}>{s}</option>)}
              </select>
            </label>

            <label className="tool-select">
              <span>Source</span>
              <select aria-label="Research source" value={sourceId} onChange={e => { setSource(e.target.value); setFrozen(null); setSelection(''); clear(); }}>
                <option value={suppliedSource ? 'historical-bars' : rows ? 'iex-retained' : 'native-retained'}>
                  {suppliedSource ? 'Historical OHLCV' : rows ? 'IEX Level 1' : 'Native Depth'}
                </option>
                <option value="authored-research-v1">Authored Fixture</option>
              </select>
            </label>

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
              <button type="button" aria-pressed={logScale} onClick={() => setLogScale(v => !v)} title="Toggle linear / log vertical scale">
                {logScale ? 'Log Y' : 'Linear Y'}
              </button>
              <button type="button" aria-pressed={!!frozen} onClick={() => { setFrozen(frozen ? null : source); setCursor(null); }} title="Pause or resume incoming data updates">
                {frozen ? '▶ Resume' : '⏸ Pause'}
              </button>
              <button type="button" aria-pressed={twoD || failed} onClick={() => { if (failed) { setFailed(false); setTwoD(false); } else setTwoD(!twoD); }}>
                {failed ? 'Retry 3D' : twoD ? '3D' : '2D'}
              </button>
              {displayed.id === 'authored-research-v1' && (
                <button type="button" onClick={() => void exportAuthored()} title="Export verified fixture JSON">Export</button>
              )}
            </div>
          </div>

          {positions.length > 1 && (
            <div className="lab-timeline">
              <button type="button" className="step-btn" disabled={end <= first} onClick={() => { setCursor(Math.max(first, end - 1)); setPage(0); }} aria-label="Previous slice">‹</button>
              <input aria-label="Research time navigation" type="range" min={first} max={Math.max(first, last)} value={end} onChange={e => { setCursor(Number(e.target.value)); setPage(0); }} />
              <button type="button" className="step-btn" disabled={end >= last} onClick={() => { setCursor(Math.min(last, end + 1)); setPage(0); }} aria-label="Next slice">›</button>
              <button type="button" className={'follow-btn' + (cursor === null && !frozen ? ' active' : '')} onClick={clear}>Latest</button>
              <span className="timeline-readout">{frozen ? 'Paused' : cursor === null ? 'Live tail' : `Slice #${end}`}</span>
            </div>
          )}

          {exportError && <p className="error-banner" role="alert">{exportError}</p>}

          {plot.marks.length === 0 && (
            <div className="lab-empty" role="status">
              <p>No eligible observations for <b>{modelShortNames[model]}</b> in {symbol || 'selected source'}.</p>
              {eligible.length > 0 && (
                <div className="inline-controls">
                  {eligible.map(id => <button type="button" key={id} onClick={() => { setModel(id); setPage(0); }}>{modelShortNames[id]}</button>)}
                </div>
              )}
            </div>
          )}

          {!twoD && !failed ? (
            <OptionalBoundary fallback={<Research2D plot={plot} />}>
              <Suspense fallback={<div className="lab-loading" role="status">Initializing 3D WebGL renderer…</div>}>
                <Scene plot={plot} voxels={model === 'events' && voxels} logScale={logScale} onFailure={onFailure} orbitPaused={orbitPaused} onOrbitToggle={() => setOrbitPaused(value => !value)} />
              </Suspense>
            </OptionalBoundary>
          ) : (
            <Research2D plot={plot} note={failed ? 'WebGL unavailable — 2D projection active' : undefined} />
          )}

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
