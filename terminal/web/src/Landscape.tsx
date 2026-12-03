import {OptionalBoundary} from './OptionalBoundary';
import {lazy, Suspense, useState} from 'react';
import type {TerminalState} from './contracts';
import {chartRatio, price} from './format';
import {formatPrice, formatTimeLabel, wallClockMs} from './axisFormat';
import {DepthChart} from './DepthChart';

export {DepthChart} from './DepthChart';
const ThreeLandscape = lazy(() => import('./Landscape3D').then(m => ({default: m.Landscape})));

function frameAxisLabel(frame: TerminalState, index: number, spanMs: number): string {
  const time = frame.source_timestamp_ns || frame.replay_time_ns;
  if (time && time !== 'UNAVAILABLE') return formatTimeLabel(time, spanMs);
  if (frame.mode === 'LIVE') {
    const rev = String(frame.revision ?? '').trim();
    return rev && rev !== '0' ? `Rev ${rev}` : `Obs ${index + 1}`;
  }
  return `#${frame.position}`;
}

/**
 * Bookmap-style 2D liquidity heatmap across retained snapshots.
 * Strictly renders supplied price levels and quantities; empty slots remain dark.
 */
function LiquidityHeatmap({history}: {history: TerminalState[]}) {
  const frames = history.slice(-40);
  const last = frames.at(-1);
  if (!frames.length || !last) return <DepthChart state={last} />;

  const priceSet = new Set<bigint>();
  let maxQ = 1n;
  for (const f of frames) {
    for (const lvl of [...f.book.bids.slice(0, 12), ...f.book.asks.slice(0, 12)]) {
      priceSet.add(BigInt(lvl.price_ticks));
      const q = BigInt(lvl.quantity);
      if (q > maxQ) maxQ = q;
    }
  }
  const prices = [...priceSet].sort((a, b) => (a > b ? -1 : a < b ? 1 : 0)); // High price at top
  if (!prices.length) return <DepthChart state={last} />;

  const pScale = Number(last.price_scale || '1') || 1;
  const qScale = String(last.quantity_scale || '1');
  const wallTimes = frames.map(f => wallClockMs(f.source_timestamp_ns || f.replay_time_ns)).filter((v): v is number => v !== null);
  const spanMs = wallTimes.length > 1 ? Math.max(...wallTimes) - Math.min(...wallTimes) : 0;

  const W = 720, H = 260, padL = 68, padR = 14, padT = 14, padB = 26;
  const plotW = W - padL - padR, plotH = H - padT - padB;
  const colW = plotW / Math.max(1, frames.length);
  const rowH = plotH / Math.max(1, prices.length);
  const rowIndex = new Map<string, number>(prices.map((p, i) => [p.toString(), i]));

  const bidPath: string[] = [];
  const askPath: string[] = [];
  frames.forEach((f, fi) => {
    const cx = padL + (fi + 0.5) * colW;
    if (f.book.bids[0]) {
      const r = rowIndex.get(f.book.bids[0].price_ticks);
      if (r !== undefined) bidPath.push(`${cx.toFixed(1)},${(padT + (r + 0.5) * rowH).toFixed(1)}`);
    }
    if (f.book.asks[0]) {
      const r = rowIndex.get(f.book.asks[0].price_ticks);
      if (r !== undefined) askPath.push(`${cx.toFixed(1)},${(padT + (r + 0.5) * rowH).toFixed(1)}`);
    }
  });

  const labelStep = Math.max(1, Math.ceil(prices.length / 6));
  const firstLabel = frameAxisLabel(frames[0], 0, spanMs);
  const lastLabel = frameAxisLabel(last, frames.length - 1, spanMs);

  return (
    <figure className="heatmap-figure" aria-label="2D order-book liquidity heatmap">
      <svg viewBox={`0 0 ${W} ${H}`} className="heatmap-svg" role="img" aria-label="Liquidity intensity over retained snapshots">
        <rect x={padL} y={padT} width={plotW} height={plotH} fill="var(--atlas-bg)" rx="4" />
        {frames.map((f, fi) => {
          const x = padL + fi * colW;
          const obsTag = frameAxisLabel(f, fi, spanMs);
          return (
            <g key={fi}>
              {f.book.bids.slice(0, 12).map(lvl => {
                const r = rowIndex.get(lvl.price_ticks);
                if (r === undefined) return null;
                const intensity = Math.max(0.15, chartRatio(BigInt(lvl.quantity), maxQ));
                return (
                  <rect
                    key={'b' + lvl.price_ticks}
                    x={x}
                    y={padT + r * rowH}
                    width={Math.max(2, colW - 0.5)}
                    height={Math.max(2, rowH - 0.5)}
                    fill="var(--bid)"
                    fillOpacity={0.14 + intensity * 0.78}
                  >
                    <title>{`Bid ${price(lvl.price_ticks, f.price_scale)} · Size ${price(lvl.quantity, qScale)} · ${obsTag}`}</title>
                  </rect>
                );
              })}
              {f.book.asks.slice(0, 12).map(lvl => {
                const r = rowIndex.get(lvl.price_ticks);
                if (r === undefined) return null;
                const intensity = Math.max(0.15, chartRatio(BigInt(lvl.quantity), maxQ));
                return (
                  <rect
                    key={'a' + lvl.price_ticks}
                    x={x}
                    y={padT + r * rowH}
                    width={Math.max(2, colW - 0.5)}
                    height={Math.max(2, rowH - 0.5)}
                    fill="var(--ask)"
                    fillOpacity={0.14 + intensity * 0.78}
                  >
                    <title>{`Ask ${price(lvl.price_ticks, f.price_scale)} · Size ${price(lvl.quantity, qScale)} · ${obsTag}`}</title>
                  </rect>
                );
              })}
            </g>
          );
        })}
        {bidPath.length > 1 && <polyline fill="none" stroke="var(--bid)" strokeWidth="1.6" points={bidPath.join(' ')} />}
        {askPath.length > 1 && <polyline fill="none" stroke="var(--ask)" strokeWidth="1.6" points={askPath.join(' ')} />}
        {prices.map((p, i) => i % labelStep === 0 || i === prices.length - 1 ? (
          <text key={p.toString()} x={padL - 8} y={padT + (i + 0.5) * rowH + 3} textAnchor="end" className="heatmap-tick">
            {formatPrice(Number(p) / pScale)}
          </text>
        ) : null)}
        <text x={padL} y={H - 7} className="heatmap-tick">{firstLabel}</text>
        <text x={padL + plotW / 2} y={H - 7} textAnchor="middle" className="heatmap-tick">{frames.length} retained frames</text>
        <text x={padL + plotW} y={H - 7} textAnchor="end" className="heatmap-tick">{lastLabel}</text>
      </svg>
    </figure>
  );
}

export function Landscape({history, fallback = false}: {history: TerminalState[]; fallback?: boolean}) {
  const [view, setView] = useState<'heatmap' | 'depth' | '3d'>('heatmap');
  if (view === '3d' && !fallback) {
    return (
      <OptionalBoundary fallback={<DepthChart state={history.at(-1)} />}>
        <Suspense fallback={<section className="panel loading-panel" role="status">Loading 3D terrain…<DepthChart state={history.at(-1)} /></section>}>
          <ThreeLandscape history={history} />
        </Suspense>
      </OptionalBoundary>
    );
  }
  return (
    <section className="panel landscape-panel" aria-label="Liquidity landscape">
      <header className="panel-header lab-header">
        <div className="lab-title-group">
          <h2>Liquidity Heatmap</h2>
          <span className="lab-pill muted">{view === 'heatmap' ? '2D Heat' : '2D Depth'}</span>
        </div>
        <div className="segmented-toggle" role="group" aria-label="Landscape view mode">
          <button type="button" aria-pressed={view === 'heatmap'} onClick={() => setView('heatmap')}>Heatmap</button>
          <button type="button" aria-pressed={view === 'depth'} onClick={() => setView('depth')}>Depth</button>
          <button type="button" disabled={fallback} aria-pressed={false} onClick={() => setView('3d')}>3D Terrain</button>
        </div>
      </header>
      <div className="fallback-view" data-testid="landscape-fallback">
        {view === 'heatmap' ? <LiquidityHeatmap history={history} /> : <DepthChart state={history.at(-1)} />}
      </div>
    </section>
  );
}
