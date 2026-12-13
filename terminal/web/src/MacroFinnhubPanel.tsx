import { useCallback, useEffect, useState } from 'react';
import { request } from './api';

interface FredSeriesItem {
  id: string;
  label: string;
  unit: string;
  value: number | null;
  previous: number | null;
  change: number | null;
  date: string | null;
  status: string;
}

interface FredResponse {
  status: string;
  origin: string;
  reason?: string | null;
  curve_regime?: string;
  series: FredSeriesItem[];
  yield_curve: { tenor: string; series_id: string; yield_pct: number; date: string | null }[];
}

interface FinnhubResponse {
  symbol: string;
  status: string;
  origin: string;
  reason?: string | null;
  quote: {
    price: number | null;
    change: number | null;
    change_pct: number | null;
    high: number | null;
    low: number | null;
    open: number | null;
    prev_close: number | null;
    timestamp: number | null;
  } | null;
  earnings: {
    period: string;
    quarter: number | null;
    year: number | null;
    actual: number | null;
    estimate: number | null;
    surprise: number | null;
    surprise_pct: number | null;
  }[];
  news: {
    headline: string;
    source: string;
    datetime: number | null;
    url: string | null;
  }[];
}

export function MacroPanel() {
  const [data, setData] = useState<FredResponse | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (refresh = false) => {
    setLoading(true);
    try {
      setData(await request<FredResponse>(`/macro/fred${refresh ? '?refresh=1' : ''}`));
    } catch {
      setData(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(false);
  }, [load]);

  const curve = data?.yield_curve ?? [];
  const yMin = curve.length ? Math.min(...curve.map((c) => c.yield_pct)) - 0.15 : 0;
  const yMax = curve.length ? Math.max(...curve.map((c) => c.yield_pct)) + 0.15 : 5;
  const sx = (i: number) => 36 + (curve.length > 1 ? (i / (curve.length - 1)) * 280 : 140);
  const sy = (v: number) => 116 - ((v - yMin) / Math.max(0.1, yMax - yMin)) * 96;

  const latestDate = data?.yield_curve.find((c) => c.date)?.date;
  const isLive = data?.status === 'LIVE_OBSERVED';

  return (
    <section className="panel" data-testid="macro-fred-panel">
      <header className="panel-header">
        <div>
          <h2>US Treasury Yield Curve &amp; Macro</h2>
        </div>
        <div className="inline-controls">
          {data?.curve_regime && data.curve_regime !== 'UNAVAILABLE' && (
            <span className="dock-pane-badge">{data.curve_regime}</span>
          )}
          <span className={`live-pill ${isLive ? 'is-live' : ''}`}>
            <i />
            {isLive ? `LIVE · FRED${latestDate ? ` (${latestDate})` : ''}` : data?.status === 'NOT_CONFIGURED' ? 'OFF' : data?.status || '…'}
          </span>
          <button type="button" disabled={loading} onClick={() => void load(true)}>
            {loading ? '…' : 'Refresh'}
          </button>
        </div>
      </header>
      <div className="panel-content">
        {!data || !isLive ? (
          <div className="empty-state">{data?.reason || 'Loading rates…'}</div>
        ) : (
          <div className="quant-grid">
            <div>
              <svg viewBox="0 0 350 142" className="quant-svg" role="img" aria-label="US Treasury Yield Curve">
                <defs>
                  <linearGradient id="gigYieldArea" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.22" />
                    <stop offset="100%" stopColor="var(--accent)" stopOpacity="0.0" />
                  </linearGradient>
                </defs>
                <line x1="36" y1="36" x2="326" y2="36" stroke="currentColor" strokeOpacity="0.08" strokeDasharray="2 3" />
                <line x1="36" y1="76" x2="326" y2="76" stroke="currentColor" strokeOpacity="0.08" strokeDasharray="2 3" />
                <line x1="36" y1="116" x2="326" y2="116" stroke="currentColor" strokeOpacity="0.22" />
                {curve.length > 1 && (
                  <>
                    <polygon
                      fill="url(#gigYieldArea)"
                      points={`36,116 ${curve.map((c, i) => `${sx(i)},${sy(c.yield_pct)}`).join(' ')} ${sx(curve.length - 1)},116`}
                    />
                    <polyline
                      fill="none"
                      stroke="var(--accent)"
                      strokeWidth="2"
                      strokeLinejoin="round"
                      points={curve.map((c, i) => `${sx(i)},${sy(c.yield_pct)}`).join(' ')}
                    />
                  </>
                )}
                {curve.map((c, i) => (
                  <g key={c.tenor}>
                    <circle cx={sx(i)} cy={sy(c.yield_pct)} r="3.5" fill="var(--atlas-surface)" stroke="var(--accent)" strokeWidth="2" />
                    <text x={sx(i)} y={sy(c.yield_pct) - 10} textAnchor="middle" fill="currentColor" fontSize="9.5" fontFamily="var(--mono)" fontWeight="600">
                      {c.yield_pct.toFixed(2)}%
                    </text>
                    <text x={sx(i)} y="133" textAnchor="middle" fill="currentColor" fontSize="9.5" fontFamily="var(--mono)" opacity="0.64">
                      {c.tenor}
                    </text>
                  </g>
                ))}
              </svg>
            </div>
            <div className="quant-kpi-row">
              {data.series
                .filter((s) => ['T10Y2Y', 'SOFR', 'VIXCLS', 'BAMLH0A0HYM2', 'DGS10', 'DGS2'].includes(s.id))
                .map((s) => (
                  <div key={s.id} title={s.date ? `Observed ${s.date}` : 'Unavailable'}>
                    <span>{s.label}</span>
                    <b>{s.value != null ? `${s.value.toFixed(2)}${s.unit === '%' ? '%' : ''}` : '—'}</b>
                    {s.change != null && (
                      <small className={s.change >= 0 ? 'bid-text' : 'ask-text'}>
                        {s.change >= 0 ? '+' : ''}{s.change.toFixed(2)}
                      </small>
                    )}
                  </div>
                ))}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

export function FinnhubPanel({ symbol }: { symbol: string }) {
  const [data, setData] = useState<FinnhubResponse | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (refresh = false) => {
    if (!symbol) return;
    setLoading(true);
    try {
      setData(
        await request<FinnhubResponse>(
          `/finnhub/snapshot?symbol=${encodeURIComponent(symbol)}${refresh ? '&refresh=1' : ''}`,
        ),
      );
    } catch {
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [symbol]);

  useEffect(() => {
    void load(false);
  }, [load]);

  const isLive = data?.status === 'LIVE_OBSERVED';
  const quoteTime = data?.quote?.timestamp ? new Date(data.quote.timestamp * 1000).toLocaleTimeString() : null;

  return (
    <section className="panel" data-testid="finnhub-catalysts-panel">
      <header className="panel-header">
        <div>
          <h2>{symbol} · Quote, Earnings &amp; News</h2>
        </div>
        <div className="inline-controls">
          <span className={`live-pill ${isLive ? 'is-live' : ''}`}>
            <i />
            {isLive ? `LIVE · Finnhub${quoteTime ? ` · ${quoteTime}` : ''}` : data?.status === 'NOT_CONFIGURED' ? 'OFF' : data?.status || '…'}
          </span>
          <button type="button" disabled={loading} onClick={() => void load(true)}>
            {loading ? '…' : 'Refresh'}
          </button>
        </div>
      </header>
      <div className="panel-content">
        {!data || !isLive ? (
          <div className="empty-state">{data?.reason || `Loading ${symbol}…`}</div>
        ) : (
          <div className="quant-lab">
            {data.quote && (
              <div className="quant-kpi-row">
                <div>
                  <span>Last Quote</span>
                  <b>${data.quote.price?.toFixed(2) ?? '—'}</b>
                </div>
                <div>
                  <span>Day Change</span>
                  <b className={(data.quote.change ?? 0) >= 0 ? 'bid-text' : 'ask-text'}>
                    {data.quote.change != null ? `${data.quote.change >= 0 ? '+' : ''}${data.quote.change.toFixed(2)}` : '—'}
                    {data.quote.change_pct != null ? ` (${data.quote.change_pct >= 0 ? '+' : ''}${data.quote.change_pct.toFixed(2)}%)` : ''}
                  </b>
                </div>
                <div>
                  <span>Day Range</span>
                  <b>{data.quote.low?.toFixed(2) ?? '—'} – {data.quote.high?.toFixed(2) ?? '—'}</b>
                </div>
              </div>
            )}

            <div className="quant-grid">
              <div>
                <h3 style={{ margin: '0 0 8px', fontSize: '0.82rem', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Quarterly EPS Surprises</h3>
                {data.earnings.length === 0 ? (
                  <div className="empty-state">No recent earnings records.</div>
                ) : (
                  <table className="quant-table">
                    <thead>
                      <tr><th>Period</th><th>Actual</th><th>Estimate</th><th>Surprise</th></tr>
                    </thead>
                    <tbody>
                      {data.earnings.map((e, i) => (
                        <tr key={`${e.period}-${i}`}>
                          <td>{e.period || `Q${e.quarter ?? ''} ${e.year ?? ''}`}</td>
                          <td>{e.actual != null ? e.actual.toFixed(2) : '—'}</td>
                          <td>{e.estimate != null ? e.estimate.toFixed(2) : '—'}</td>
                          <td className={(e.surprise_pct ?? 0) >= 0 ? 'bid-text' : 'ask-text'}>
                            {e.surprise_pct != null ? `${e.surprise_pct >= 0 ? '+' : ''}${e.surprise_pct.toFixed(2)}%` : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>

              <div>
                <h3 style={{ margin: '0 0 8px', fontSize: '0.82rem', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Recent News</h3>
                {data.news.length === 0 ? (
                  <div className="empty-state">No recent company headlines.</div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                    {data.news.slice(0, 6).map((n, i) => (
                      <div key={i} style={{ fontSize: '0.8rem', borderBottom: '1px solid var(--border, #1a2638)', paddingBottom: '5px' }}>
                        {n.url ? (
                          <a href={n.url} target="_blank" rel="noreferrer noopener" style={{ color: 'var(--text-1, #e6edf7)', textDecoration: 'none' }}>
                            {n.headline}
                          </a>
                        ) : (
                          <span>{n.headline}</span>
                        )}
                        <div style={{ fontSize: '0.7rem', color: 'var(--text-3, #8296b2)', marginTop: '2px' }}>
                          {n.source}{n.datetime ? ` · ${new Date(n.datetime * 1000).toLocaleDateString()}` : ''}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
