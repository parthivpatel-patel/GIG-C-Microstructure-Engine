import { useCallback, useEffect, useState } from 'react';
import { request } from './api';

type ProviderTab = 'polygon' | 'alphavantage' | 'twelvedata' | 'nasdaq';

function fmtCap(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—';
  if (v >= 1e12) return `$${(v / 1e12).toFixed(2)}T`;
  if (v >= 1e9) return `$${(v / 1e9).toFixed(2)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(2)}M`;
  return `$${v.toLocaleString()}`;
}

function fmtNum(v: number | null | undefined, digits = 2, suffix = ''): string {
  if (v == null || !Number.isFinite(v)) return '—';
  return `${v.toFixed(digits)}${suffix}`;
}

export function MultiProviderPanel({ symbol }: { symbol: string }) {
  const [tab, setTab] = useState<ProviderTab>('polygon');
  const [interval, setInterval] = useState('1day');
  const [dataset, setDataset] = useState('USTREASURY/YIELD');
  const [payload, setPayload] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (refresh = false) => {
    setLoading(true);
    try {
      const q = refresh ? '&refresh=1' : '';
      let path = `/providers/polygon?symbol=${encodeURIComponent(symbol)}${q}`;
      if (tab === 'alphavantage') path = `/providers/alphavantage?symbol=${encodeURIComponent(symbol)}${q}`;
      else if (tab === 'twelvedata') path = `/providers/twelvedata?symbol=${encodeURIComponent(symbol)}&interval=${encodeURIComponent(interval)}${q}`;
      else if (tab === 'nasdaq') path = `/providers/nasdaq?dataset=${encodeURIComponent(dataset)}${q}`;
      setPayload(await request<Record<string, unknown>>(path));
    } catch {
      setPayload(null);
    } finally {
      setLoading(false);
    }
  }, [tab, symbol, interval, dataset]);

  useEffect(() => {
    void load(false);
  }, [load]);

  const status = String(payload?.status || 'LOADING');
  const reason = typeof payload?.reason === 'string' ? payload.reason : '';

  const polyBar = payload?.prev_bar as Record<string, number | null> | null | undefined;
  const polyRef = payload?.reference as Record<string, string | number | null> | null | undefined;
  const polyMkt = payload?.market_status as Record<string, string | boolean> | null | undefined;
  const av = payload?.overview as Record<string, string | number | null> | null | undefined;
  const tdQuote = payload?.quote as Record<string, string | number | null> | null | undefined;
  const tdBars = (Array.isArray(payload?.bars) ? payload.bars : []) as Record<string, string | number | null>[];
  const ndlCols = (Array.isArray(payload?.columns) ? payload.columns : []) as string[];
  const ndlRows = (Array.isArray(payload?.rows) ? payload.rows : []) as unknown[][];

  const isLive = status === 'LIVE_OBSERVED';

  return (
    <section className="panel" data-testid="multi-provider-panel">
      <header className="panel-header">
        <div>
          <h2>{symbol} · Market Data</h2>
        </div>
        <div className="inline-controls">
          <span className={`live-pill ${isLive ? 'is-live' : ''}`}>
            <i />
            {isLive ? 'LIVE' : status === 'NOT_CONFIGURED' ? 'OFF' : status}
          </span>
          <button type="button" disabled={loading} onClick={() => void load(true)}>
            {loading ? '…' : 'Refresh'}
          </button>
        </div>
      </header>
      <div className="panel-content">
        <div className="workbench-view-switch" role="group" aria-label="External data provider">
          {([
            ['polygon', 'Polygon.io'],
            ['alphavantage', 'Alpha Vantage'],
            ['twelvedata', 'Twelve Data'],
            ['nasdaq', 'Nasdaq Data Link'],
          ] as [ProviderTab, string][]).map(([id, label]) => (
            <button key={id} type="button" aria-pressed={tab === id} onClick={() => setTab(id)}>
              {label}
            </button>
          ))}
          {tab === 'twelvedata' && (
            <select aria-label="Twelve Data interval" value={interval} onChange={(e) => setInterval(e.target.value)}>
              <option value="1day">1D</option>
              <option value="1h">1H</option>
              <option value="15min">15m</option>
              <option value="5min">5m</option>
            </select>
          )}
          {tab === 'nasdaq' && (
            <select aria-label="Nasdaq Data Link dataset" value={dataset} onChange={(e) => setDataset(e.target.value)}>
              <option value="USTREASURY/YIELD">USTREASURY/YIELD</option>
              <option value="USTREASURY/REALYIELD">USTREASURY/REALYIELD</option>
              <option value="MULTPL/SP500_PE_RATIO_MONTH">MULTPL/SP500_PE_RATIO_MONTH</option>
            </select>
          )}
        </div>

        {status !== 'LIVE_OBSERVED' ? (
          <div className="empty-state">{reason || `Awaiting ${tab} response…`}</div>
        ) : tab === 'polygon' ? (
          <div className="quant-lab">
            <div className="quant-kpi-row">
              <div><span>Prev Close / VWAP</span><b>{fmtNum(polyBar?.close)} / {fmtNum(polyBar?.vwap)}</b></div>
              <div><span>Market Cap</span><b>{fmtCap(polyRef?.market_cap as number | null)}</b></div>
              <div><span>US Market Status</span><b>{String(polyMkt?.market || '—').toUpperCase()} ({String(polyRef?.primary_exchange || '—')})</b></div>
            </div>
            <div className="quant-kpi-row">
              <div><span>Prev Range (L–H)</span><b>{fmtNum(polyBar?.low)} – {fmtNum(polyBar?.high)}</b></div>
              <div><span>Prev Volume</span><b>{polyBar?.volume != null ? Number(polyBar.volume).toLocaleString() : '—'}</b></div>
              <div><span>Industry</span><b>{String(polyRef?.sic_description || '—')}</b></div>
            </div>
          </div>
        ) : tab === 'alphavantage' && av ? (
          <div className="quant-lab">
            <div className="quant-kpi-row">
              <div><span>P/E · Forward P/E</span><b>{fmtNum(av.pe_ratio as number | null)} · {fmtNum(av.forward_pe as number | null)}</b></div>
              <div><span>EV / EBITDA · PEG</span><b>{fmtNum(av.ev_to_ebitda as number | null)} · {fmtNum(av.peg_ratio as number | null)}</b></div>
              <div><span>Analyst Target</span><b>${fmtNum(av.analyst_target_price as number | null)}</b></div>
            </div>
            <div className="quant-kpi-row">
              <div><span>Profit Margin · ROE</span><b>{fmtNum(av.profit_margin != null ? Number(av.profit_margin) * 100 : null, 1, '%')} · {fmtNum(av.roe_ttm != null ? Number(av.roe_ttm) * 100 : null, 1, '%')}</b></div>
              <div><span>Beta · Div Yield</span><b>{fmtNum(av.beta as number | null)} · {fmtNum(av.dividend_yield != null ? Number(av.dividend_yield) * 100 : null, 2, '%')}</b></div>
              <div><span>52W Range</span><b>${fmtNum(av.week_52_low as number | null)} – ${fmtNum(av.week_52_high as number | null)}</b></div>
            </div>
          </div>
        ) : tab === 'twelvedata' ? (
          <div className="quant-lab">
            {tdQuote && (
              <div className="quant-kpi-row">
                <div><span>Close ({String(tdQuote.currency || 'USD')})</span><b>{fmtNum(tdQuote.close as number | null)}</b></div>
                <div><span>Change</span><b className={(Number(tdQuote.change) || 0) >= 0 ? 'bid-text' : 'ask-text'}>{fmtNum(tdQuote.change as number | null)} ({fmtNum(tdQuote.percent_change as number | null, 2, '%')})</b></div>
                <div><span>Exchange · Date</span><b>{String(tdQuote.exchange || '—')} · {String(tdQuote.datetime || '—')}</b></div>
              </div>
            )}
            {tdBars.length > 0 && (
              <table className="quant-table">
                <thead><tr><th>Date</th><th>Open</th><th>High</th><th>Low</th><th>Close</th><th>Volume</th></tr></thead>
                <tbody>
                  {tdBars.slice(0, 8).map((b, i) => (
                    <tr key={i}>
                      <td>{String(b.datetime || '—')}</td>
                      <td>{fmtNum(b.open as number | null)}</td>
                      <td>{fmtNum(b.high as number | null)}</td>
                      <td>{fmtNum(b.low as number | null)}</td>
                      <td><b>{fmtNum(b.close as number | null)}</b></td>
                      <td>{b.volume != null ? Number(b.volume).toLocaleString() : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        ) : (
          <table className="quant-table">
            <thead><tr>{ndlCols.slice(0, 8).map((c) => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>
              {ndlRows.slice(0, 8).map((row, ri) => (
                <tr key={ri}>{row.slice(0, 8).map((cell, ci) => <td key={ci}>{cell == null ? '—' : String(cell)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
