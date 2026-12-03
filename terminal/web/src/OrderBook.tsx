import {useEffect, useRef, useState, type CSSProperties} from 'react';
import type {TerminalState} from './contracts';
import {price, rational, chartRatio, researchFraction} from './format';
import {formatAgeNs} from './axisFormat.ts';
import {displayedLadder} from './bookPresentation';

type InspectedLevel = {side: 'bid' | 'ask'; row: ReturnType<typeof displayedLadder>[number]};
type LadderView = 'split' | 'dom';

export function OrderBook({
  state,
  expanded = false,
  compact = false,
  defaultView = 'split',
}: {
  state: TerminalState;
  expanded?: boolean;
  compact?: boolean;
  defaultView?: LadderView;
}) {
  const initialLimit = defaultView === 'dom' ? 8 : expanded ? 40 : compact ? 5 : 10;
  const [view, setView] = useState<LadderView>(defaultView);
  const [depthLimit, setDepthLimit] = useState<number>(initialLimit);
  const limit = Math.min(40, Math.max(1, depthLimit));
  const domScrollRef = useRef<HTMLDivElement>(null);
  const spreadRowRef = useRef<HTMLTableRowElement>(null);

  useEffect(() => {
    if (view !== 'dom') return;
    const scroller = domScrollRef.current;
    const band = spreadRowRef.current;
    if (scroller && band) {
      scroller.scrollTop = Math.max(0, band.offsetTop - scroller.clientHeight / 2 + band.offsetHeight / 2);
    }
  }, [view, limit]);

  const bids = displayedLadder(state.book.bids, limit);
  const asks = displayedLadder(state.book.asks, limit);
  const maximum = [...bids, ...asks].reduce((max, row) => BigInt(row.quantity) > max ? BigInt(row.quantity) : max, 1n);
  const maxCum = [...bids, ...asks].reduce((max, row) => BigInt(row.cumulative) > max ? BigInt(row.cumulative) : max, 1n);
  const quantities = String(state.quantity_scale || '1');

  const bidTotal = bids.length ? BigInt(bids.at(-1)!.cumulative) : 0n;
  const askTotal = asks.length ? BigInt(asks.at(-1)!.cumulative) : 0n;
  const totalDepth = bidTotal + askTotal;
  const bidSharePct = totalDepth > 0n ? Math.round(chartRatio(bidTotal, totalDepth) * 100) : 50;

  const [inspected, setInspected] = useState<InspectedLevel | null>(null);
  const prevQuantities = useRef<Map<string, string>>(new Map());
  const changed = new Map<string, 'up' | 'down' | 'new'>();
  for (const [side, rows] of [['bid', bids], ['ask', asks]] as const) {
    for (const row of rows) {
      const key = `${side}:${row.price_ticks}`, before = prevQuantities.current.get(key);
      if (before === undefined && prevQuantities.current.size > 0) changed.set(key, 'new');
      else if (before !== undefined && before !== row.quantity) changed.set(key, BigInt(row.quantity) > BigInt(before) ? 'up' : 'down');
    }
  }
  useEffect(() => {
    const next = new Map<string, string>();
    for (const row of bids) next.set(`bid:${row.price_ticks}`, row.quantity);
    for (const row of asks) next.set(`ask:${row.price_ticks}`, row.quantity);
    prevQuantities.current = next;
  }, [state.revision, state.position, state.instrument, state.provider]);

  const nativeCounts = (state.feed as {native_depth_counts?: {bids?: number; asks?: number}}).native_depth_counts;
  const admittedBids = nativeCounts?.bids ?? state.book.bids.length;
  const admittedAsks = nativeCounts?.asks ?? state.book.asks.length;
  const activeInspected = inspected
    ? (inspected.side === 'bid' ? bids : asks).find(r => r.price_ticks === inspected.row.price_ticks) ?? null
    : null;
  const defaultInspected = activeInspected
    ? {side: inspected!.side, row: activeInspected}
    : bids[0] ? {side: 'bid' as const, row: bids[0]} : asks[0] ? {side: 'ask' as const, row: asks[0]} : null;

  const ageLabel = formatAgeNs(state.feed.data_age_ns);

  const splitLadder = (rows: typeof bids, side: 'bid' | 'ask') => (
    <div className={'ladder-side ' + side}>
      <div className="ladder-title">
        <span><i className={'dot ' + side} />{side === 'bid' ? 'Bids' : 'Asks'}</span>
        <span className="ladder-count">{rows.length} / {side === 'bid' ? admittedBids : admittedAsks}</span>
      </div>
      <div className="ladder-scroll" role="region" tabIndex={0} aria-label={side + ' price ladder'}>
        <table className="book-table">
          <caption className="sr-only">{side === 'bid' ? 'Bid' : 'Ask'} prices, size and cumulative displayed quantity</caption>
          <thead>
            <tr>
              <th scope="col">Price</th>
              <th scope="col">Size</th>
              <th scope="col">Total</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, idx) => {
              const key = `${side}:${row.price_ticks}`, delta = changed.get(key);
              const isSelected = defaultInspected?.side === side && defaultInspected.row.price_ticks === row.price_ticks;
              const isBest = idx === 0;
              return (
                <tr
                  key={row.price_ticks}
                  className={`book-row ${side}${isBest ? ' is-bbo' : ''}${delta ? ` delta-${delta}` : ''}${isSelected ? ' is-selected' : ''}`}
                  style={{
                    '--row-depth': `${(chartRatio(BigInt(row.quantity), maximum) * 100).toFixed(1)}%`,
                    '--cum-depth': `${(chartRatio(BigInt(row.cumulative), maxCum) * 100).toFixed(1)}%`,
                  } as CSSProperties}
                >
                  <th scope="row">
                    <button
                      type="button"
                      className="book-price-btn"
                      aria-pressed={isSelected}
                      aria-label={`Inspect exact ${side} level at ${row.price_ticks} price ticks`}
                      onClick={() => setInspected({side, row})}
                    >
                      {price(row.price_ticks, state.price_scale)}
                    </button>
                  </th>
                  <td className="num-cell">{price(row.quantity, quantities)}</td>
                  <td className="num-cell muted-cell">{price(row.cumulative, quantities)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!rows.length && <p className="empty-state">No accepted {side} levels</p>}
      </div>
    </div>
  );

  const domAsks = [...asks].reverse(); // Highest ask at top, best ask immediately above spread band

  const domLadder = () => (
    <div ref={domScrollRef} className="dom-ladder" role="region" tabIndex={0} aria-label="Centered institutional DOM price ladder">
      <table className="book-table dom-table">
        <caption className="sr-only">Institutional depth-of-market ladder with asks above inside spread and bids below</caption>
        <thead>
          <tr>
            <th scope="col">Bid Total</th>
            <th scope="col">Bid Size</th>
            <th scope="col" className="dom-price-col">Price</th>
            <th scope="col">Ask Size</th>
            <th scope="col">Ask Total</th>
          </tr>
        </thead>
        <tbody>
          {domAsks.map((row, idx) => {
            const key = `ask:${row.price_ticks}`, delta = changed.get(key);
            const isSelected = defaultInspected?.side === 'ask' && defaultInspected.row.price_ticks === row.price_ticks;
            const isBest = idx === domAsks.length - 1;
            return (
              <tr
                key={'ask-' + row.price_ticks}
                className={`book-row dom-row ask${isBest ? ' is-bbo' : ''}${delta ? ` delta-${delta}` : ''}${isSelected ? ' is-selected' : ''}`}
                style={{'--row-depth': `${(chartRatio(BigInt(row.quantity), maximum) * 100).toFixed(1)}%`} as CSSProperties}
              >
                <td className="num-cell empty-cell" />
                <td className="num-cell empty-cell" />
                <th scope="row" className="dom-price-cell">
                  <button
                    type="button"
                    className="book-price-btn"
                    aria-pressed={isSelected}
                    aria-label={`Inspect exact ask level at ${row.price_ticks} price ticks`}
                    onClick={() => setInspected({side: 'ask', row})}
                  >
                    {price(row.price_ticks, state.price_scale)}
                  </button>
                </th>
                <td className="num-cell ask-bar-cell">{price(row.quantity, quantities)}</td>
                <td className="num-cell muted-cell">{price(row.cumulative, quantities)}</td>
              </tr>
            );
          })}
          <tr ref={spreadRowRef} className="dom-spread-row">
            <td colSpan={5}>
              <div className="dom-inside-band">
                <span>Mid <strong>{rational(state.metrics.midprice, state.price_scale)}</strong></span>
                <span>Spread <strong>{rational(state.metrics.spread, state.price_scale)}</strong></span>
                <span>Imb <strong>{researchFraction(state.metrics.imbalance, 'return')}</strong></span>
                {ageLabel !== '—' && <span className="dom-age">Age {ageLabel}</span>}
              </div>
            </td>
          </tr>
          {bids.map((row, idx) => {
            const key = `bid:${row.price_ticks}`, delta = changed.get(key);
            const isSelected = defaultInspected?.side === 'bid' && defaultInspected.row.price_ticks === row.price_ticks;
            const isBest = idx === 0;
            return (
              <tr
                key={'bid-' + row.price_ticks}
                className={`book-row dom-row bid${isBest ? ' is-bbo' : ''}${delta ? ` delta-${delta}` : ''}${isSelected ? ' is-selected' : ''}`}
                style={{'--row-depth': `${(chartRatio(BigInt(row.quantity), maximum) * 100).toFixed(1)}%`} as CSSProperties}
              >
                <td className="num-cell muted-cell">{price(row.cumulative, quantities)}</td>
                <td className="num-cell bid-bar-cell">{price(row.quantity, quantities)}</td>
                <th scope="row" className="dom-price-cell">
                  <button
                    type="button"
                    className="book-price-btn"
                    aria-pressed={isSelected}
                    aria-label={`Inspect exact bid level at ${row.price_ticks} price ticks`}
                    onClick={() => setInspected({side: 'bid', row})}
                  >
                    {price(row.price_ticks, state.price_scale)}
                  </button>
                </th>
                <td className="num-cell empty-cell" />
                <td className="num-cell empty-cell" />
              </tr>
            );
          })}
        </tbody>
      </table>
      {!bids.length && !asks.length && <p className="empty-state">No accepted bid or ask levels</p>}
    </div>
  );

  return (
    <section className="panel orderbook-panel" aria-label="Displayed order book">
      <header className="panel-header book-header">
        <div className="book-title-cluster">
          <h2>Order Book</h2>
          <span className="tag">{state.origin}</span>
          <span className="tag">{state.feed_type === 'L2_AGGREGATE' ? 'L2' : 'L3'}</span>
          <span className={'tag ' + (state.feed.state === 'LIVE_VERIFIED' ? 'healthy' : '')}>{state.feed.state.replaceAll('_', ' ')}</span>
        </div>
        <div className="book-controls">
          <div className="segmented-toggle" role="group" aria-label="Order book layout">
            <button type="button" aria-pressed={view === 'dom'} onClick={() => setView('dom')}>DOM</button>
            <button type="button" aria-pressed={view === 'split'} onClick={() => setView('split')}>Split</button>
          </div>
          <label className="book-depth-select">
            <span className="sr-only">Visible depth levels</span>
            <select aria-label="Visible depth levels" value={limit} onChange={e => setDepthLimit(Number(e.target.value))}>
              {[5, 8, 10, 20, 40].map(n => <option key={n} value={n}>{n} lvls</option>)}
            </select>
          </label>
        </div>
      </header>

      <div className="book-market-summary">
        <div><span>Best Bid</span><strong className="bid-text">{price(state.book.bids[0]?.price_ticks, state.price_scale)}</strong></div>
        <div><span>Spread</span><strong>{rational(state.metrics.spread, state.price_scale)}</strong></div>
        <div><span>Midprice</span><strong>{rational(state.metrics.midprice, state.price_scale)}</strong></div>
        <div><span>Imbalance</span><strong>{researchFraction(state.metrics.imbalance, 'return')}</strong></div>
        <div><span>Best Ask</span><strong className="ask-text">{price(state.book.asks[0]?.price_ticks, state.price_scale)}</strong></div>
      </div>

      {totalDepth > 0n && (
        <div className="book-imbalance-meter" aria-label={`Displayed depth ratio ${bidSharePct}% bid vs ${100 - bidSharePct}% ask`}>
          <span className="imb-bid-label">{bidSharePct}% Bid</span>
          <div className="imb-track">
            <div className="imb-bid-fill" style={{width: `${bidSharePct}%`}} />
            <div className="imb-ask-fill" style={{width: `${100 - bidSharePct}%`}} />
          </div>
          <span className="imb-ask-label">{100 - bidSharePct}% Ask</span>
        </div>
      )}

      {view === 'dom' ? domLadder() : <div className="book-ladders">{splitLadder(bids, 'bid')}{splitLadder(asks, 'ask')}</div>}

      {defaultInspected && (
        <div className="book-exact-bar" aria-label="Selected level exact native values">
          <span className={'exact-side ' + defaultInspected.side}>{defaultInspected.side.toUpperCase()}</span>
          <dl>
            <div><dt>Price ticks</dt><dd>{defaultInspected.row.price_ticks}</dd></div>
            <div><dt>Quantity integer</dt><dd>{defaultInspected.row.quantity}</dd></div>
            <div><dt>Displayed cumulative</dt><dd>{defaultInspected.row.cumulative}</dd></div>
          </dl>
        </div>
      )}

      <div className="book-foot">
        <span>Showing {bids.length}/{admittedBids} bids · {asks.length}/{admittedAsks} asks</span>
        <span>Price scale {state.price_scale} · Qty scale {quantities} · Displayed totals only</span>
      </div>
    </section>
  );
}
