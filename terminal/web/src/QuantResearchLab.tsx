import { useCallback, useEffect, useState } from 'react';
import { request } from './api';

interface FrontierPoint {
  risk_aversion: number;
  expected_cost_ticks: number;
  cost_std_ticks: number;
  first_bin_fraction: number;
}

interface TcaRow {
  strategy_name: string;
  paper_simulated: boolean;
  conserved: boolean;
  target_lots: number;
  filled_lots: number;
  unfilled_lots: number;
  aggressive_lots: number;
  passive_lots: number;
  arrival_mid: number | null;
  execution_vwap: number | null;
  implementation_shortfall_ticks: number | null;
  implementation_shortfall_bps: number | null;
  mean_first_horizon_markout: number | null;
}

interface AlmgrenChrissResponse {
  schema: string;
  origin: string;
  paper_simulated: boolean;
  plan: {
    kappa: number;
    expected_cost_ticks: number;
    cost_variance_ticks2: number;
    cost_std_ticks: number;
    bin_lots: number[];
    remaining_profile: number[];
  };
  frontier: FrontierPoint[];
  tca_comparison: TcaRow[];
}

interface MicrostructureResponse {
  schema: string;
  origin: string;
  steps: number;
  multi_level_ofi: {
    depth: number;
    cumulative_level_ofi: number[];
    total_weighted_ofi: number;
  };
  markout_grid: {
    horizon_ms: number;
    evaluated_trades: number;
    pending_trades: number;
    mean_effective_spread: number;
    mean_realized_spread: number;
    mean_price_impact: number;
    mean_markout: number;
    vwap_markout: number;
    std_error: number;
    t_stat: number;
    p_value: number;
  }[];
  vpin: {
    bucket_volume: number;
    window_buckets: number;
    bucket_count: number;
    series: number[];
    latest_vpin: number | null;
    mean_vpin: number | null;
    max_vpin: number | null;
  };
  kyle_lambda: {
    observations: number;
    alpha: number;
    lambda: number;
    r_squared: number;
    std_error: number;
    t_stat: number;
    p_value: number;
  };
  amihud: {
    observations: number;
    illiquidity: number;
    std_error: number;
    t_stat: number;
  };
}

export function AlmgrenChrissPanel() {
  const [targetLots, setTargetLots] = useState(1000);
  const [bins, setBins] = useState(10);
  const [riskAversion, setRiskAversion] = useState(0.02);
  const [volatility, setVolatility] = useState(2.0);
  const [tempImpact, setTempImpact] = useState(0.05);
  const [permImpact, setPermImpact] = useState(0.01);
  const [latencyNs, setLatencyNs] = useState(10000);
  const [driftTicks, setDriftTicks] = useState(15);
  const [data, setData] = useState<AlmgrenChrissResponse | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const run = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await request<AlmgrenChrissResponse>('/quant/almgren-chriss', {
        target_lots: targetLots,
        bins,
        risk_aversion: riskAversion,
        volatility,
        temporary_impact: tempImpact,
        permanent_impact: permImpact,
        entry_latency_ns: latencyNs,
        drift_ticks: driftTicks,
      });
      setData(res);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [targetLots, bins, riskAversion, volatility, tempImpact, permImpact, latencyNs, driftTicks]);

  useEffect(() => {
    void run();
  }, [run]);

  const maxSlice = data ? Math.max(1, ...data.plan.bin_lots) : 1;

  // Build SVG coordinates for the Mean-Variance Efficient Frontier
  const frontierPts = data?.frontier ?? [];
  const xMin = frontierPts.length ? Math.min(...frontierPts.map((p) => p.cost_std_ticks)) : 0;
  const xMax = frontierPts.length ? Math.max(...frontierPts.map((p) => p.cost_std_ticks)) : 1;
  const yMin = frontierPts.length ? Math.min(...frontierPts.map((p) => p.expected_cost_ticks)) : 0;
  const yMax = frontierPts.length ? Math.max(...frontierPts.map((p) => p.expected_cost_ticks)) : 1;
  const sx = (v: number) => 46 + ((v - xMin) / Math.max(1e-9, xMax - xMin)) * 280;
  const sy = (v: number) => 148 - ((v - yMin) / Math.max(1e-9, yMax - yMin)) * 124;

  return (
    <div className="quant-lab" data-testid="almgren-chriss-panel">
      <div className="quant-controls-bar">
        <label>Target lots<input type="number" min={10} max={1000000} step={100} value={targetLots} onChange={(e) => setTargetLots(Number(e.target.value))} /></label>
        <label>Bins<input type="number" min={2} max={32} value={bins} onChange={(e) => setBins(Number(e.target.value))} /></label>
        <label>Risk aversion λ<input type="number" min={0} max={10} step={0.005} value={riskAversion} onChange={(e) => setRiskAversion(Number(e.target.value))} /></label>
        <label>Volatility σ<input type="number" min={0.1} max={50} step={0.5} value={volatility} onChange={(e) => setVolatility(Number(e.target.value))} /></label>
        <label>Temp impact η<input type="number" min={0.001} max={10} step={0.01} value={tempImpact} onChange={(e) => setTempImpact(Number(e.target.value))} /></label>
        <label>Perm impact γ<input type="number" min={0} max={5} step={0.005} value={permImpact} onChange={(e) => setPermImpact(Number(e.target.value))} /></label>
        <label>Latency (ns)<input type="number" min={0} max={5000000} step={5000} value={latencyNs} onChange={(e) => setLatencyNs(Number(e.target.value))} /></label>
        <label>Drift (ticks)<input type="number" min={-100} max={100} step={5} value={driftTicks} onChange={(e) => setDriftTicks(Number(e.target.value))} /></label>
        <button type="button" className="primary-button" disabled={loading} onClick={() => void run()}>{loading ? 'Solving…' : 'Solve & Replay'}</button>
      </div>
      {error && <div className="error-banner" role="alert"><b>Notice</b><span>{error}</span></div>}
      {data && (
        <div className="quant-grid">
          <section className="panel">
            <header className="panel-header"><div><span className="eyebrow">OPTIMAL EXECUTION · C++20</span><h2>Almgren-Chriss Schedule (κ = {data.plan.kappa.toFixed(3)})</h2></div><span className="dock-pane-badge">PAPER SIMULATED</span></header>
            <div className="panel-content">
              <div className="quant-kpi-row">
                <div><span>Expected Shortfall</span><b>{data.plan.expected_cost_ticks.toFixed(1)} ticks</b></div>
                <div><span>Cost Std Dev</span><b>{data.plan.cost_std_ticks.toFixed(1)} ticks</b></div>
                <div><span>Bin 1 Front-Load</span><b>{((data.plan.bin_lots[0] / Math.max(1, targetLots)) * 100).toFixed(1)}%</b></div>
              </div>
              <div className="quant-bars" aria-label="Optimal slice schedule">
                {data.plan.bin_lots.map((lots, idx) => (
                  <div className="quant-bar-col" key={idx} title={`Bin ${idx + 1}: ${lots} lots (rem ${data.plan.remaining_profile[idx + 1]})`}>
                    <div className="quant-bar-fill" style={{ height: `${Math.max(4, (lots / maxSlice) * 100)}%` }} />
                    <span>{idx + 1}</span>
                  </div>
                ))}
              </div>
            </div>
          </section>

          <section className="panel">
            <header className="panel-header"><div><span className="eyebrow">MEAN-VARIANCE TRADEOFF</span><h2>Efficient Frontier</h2></div></header>
            <div className="panel-content">
              <svg viewBox="0 0 360 170" className="quant-svg" role="img" aria-label="Almgren-Chriss efficient frontier">
                <line x1="46" y1="148" x2="335" y2="148" stroke="currentColor" strokeOpacity="0.25" />
                <line x1="46" y1="18" x2="46" y2="148" stroke="currentColor" strokeOpacity="0.25" />
                {frontierPts.length > 1 && (
                  <polyline
                    fill="none"
                    stroke="#38bdf8"
                    strokeWidth="2"
                    points={frontierPts.map((p) => `${sx(p.cost_std_ticks)},${sy(p.expected_cost_ticks)}`).join(' ')}
                  />
                )}
                {frontierPts.map((p, i) => (
                  <circle key={i} cx={sx(p.cost_std_ticks)} cy={sy(p.expected_cost_ticks)} r="3.5" fill="#38bdf8">
                    <title>{`λ=${p.risk_aversion}: E=${p.expected_cost_ticks.toFixed(1)}, σ=${p.cost_std_ticks.toFixed(1)}`}</title>
                  </circle>
                ))}
                <circle
                  cx={sx(data.plan.cost_std_ticks)}
                  cy={sy(data.plan.expected_cost_ticks)}
                  r="5.5"
                  fill="#22c55e"
                  stroke="#090e17"
                  strokeWidth="1.5"
                />
                <text x="190" y="165" textAnchor="middle" fill="currentColor" fontSize="10" opacity="0.7">Cost Std Dev (ticks)</text>
                <text x="14" y="84" textAnchor="middle" fill="currentColor" fontSize="10" opacity="0.7" transform="rotate(-90 14 84)">E[Cost]</text>
              </svg>
            </div>
          </section>

          <section className="panel quant-span-2">
            <header className="panel-header"><div><span className="eyebrow">L3 EVENT-DRIVEN REPLAY</span><h2>Comparative Paper-Trading TCA (TWAP vs Almgren-Chriss)</h2></div></header>
            <div className="panel-content">
              <table className="quant-table">
                <thead>
                  <tr>
                    <th>Strategy</th>
                    <th>Filled / Target</th>
                    <th>Arrival Mid</th>
                    <th>Exec VWAP</th>
                    <th>IS (ticks)</th>
                    <th>IS (bps)</th>
                    <th>500µs Markout</th>
                    <th>Conserved</th>
                  </tr>
                </thead>
                <tbody>
                  {data.tca_comparison.map((row) => (
                    <tr key={row.strategy_name}>
                      <td><b>{row.strategy_name}</b></td>
                      <td>{row.filled_lots} / {row.target_lots}</td>
                      <td>{row.arrival_mid?.toFixed(2) ?? '—'}</td>
                      <td>{row.execution_vwap?.toFixed(2) ?? '—'}</td>
                      <td>{row.implementation_shortfall_ticks?.toFixed(2) ?? '—'}</td>
                      <td className={(row.implementation_shortfall_bps ?? 0) <= 2 ? 'bid-text' : 'ask-text'}>
                        {row.implementation_shortfall_bps != null ? `${row.implementation_shortfall_bps.toFixed(2)} bps` : '—'}
                      </td>
                      <td>{row.mean_first_horizon_markout?.toFixed(2) ?? '—'}</td>
                      <td>{row.conserved ? 'YES' : 'NO'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}

export function MicrostructureLabPanel() {
  const [steps, setSteps] = useState(240);
  const [seed, setSeed] = useState(42);
  const [bucketVolume, setBucketVolume] = useState(500);
  const [vpinWindow, setVpinWindow] = useState(5);
  const [ofiDepth, setOfiDepth] = useState(5);
  const [data, setData] = useState<MicrostructureResponse | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const run = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await request<MicrostructureResponse>('/quant/microstructure', {
        steps,
        seed,
        bucket_volume: bucketVolume,
        vpin_window: vpinWindow,
        ofi_depth: ofiDepth,
      });
      setData(res);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [steps, seed, bucketVolume, vpinWindow, ofiDepth]);

  useEffect(() => {
    void run();
  }, [run]);

  const vpinSeries = data?.vpin.series ?? [];
  const maxOfi = data ? Math.max(1, ...data.multi_level_ofi.cumulative_level_ofi.map((v) => Math.abs(v))) : 1;

  return (
    <div className="quant-lab" data-testid="microstructure-lab-panel">
      <div className="quant-controls-bar">
        <label>Events<input type="number" min={40} max={1000} step={40} value={steps} onChange={(e) => setSteps(Number(e.target.value))} /></label>
        <label>Seed<input type="number" min={1} max={999999} value={seed} onChange={(e) => setSeed(Number(e.target.value))} /></label>
        <label>VPIN Bucket Vol<input type="number" min={100} max={50000} step={100} value={bucketVolume} onChange={(e) => setBucketVolume(Number(e.target.value))} /></label>
        <label>VPIN Window<input type="number" min={2} max={30} value={vpinWindow} onChange={(e) => setVpinWindow(Number(e.target.value))} /></label>
        <label>OFI Depth<input type="number" min={1} max={10} value={ofiDepth} onChange={(e) => setOfiDepth(Number(e.target.value))} /></label>
        <button type="button" className="primary-button" disabled={loading} onClick={() => void run()}>{loading ? 'Computing…' : 'Run C++20 Estimators'}</button>
      </div>
      {error && <div className="error-banner" role="alert"><b>Notice</b><span>{error}</span></div>}
      {data && (
        <div className="quant-grid">
          <section className="panel">
            <header className="panel-header"><div><span className="eyebrow">ORDER FLOW TOXICITY · C++20</span><h2>VPIN ({data.vpin.bucket_count} buckets)</h2></div><span className="dock-pane-badge">{data.origin}</span></header>
            <div className="panel-content">
              <div className="quant-kpi-row">
                <div><span>Latest VPIN</span><b>{data.vpin.latest_vpin?.toFixed(3) ?? '—'}</b></div>
                <div><span>Mean VPIN</span><b>{data.vpin.mean_vpin?.toFixed(3) ?? '—'}</b></div>
                <div><span>Peak VPIN</span><b>{data.vpin.max_vpin?.toFixed(3) ?? '—'}</b></div>
              </div>
              <svg viewBox="0 0 340 120" className="quant-svg" role="img" aria-label="VPIN series">
                <line x1="16" y1="104" x2="328" y2="104" stroke="currentColor" strokeOpacity="0.2" />
                {vpinSeries.length > 1 && (
                  <polyline
                    fill="none"
                    stroke="#f59e0b"
                    strokeWidth="2"
                    points={vpinSeries.map((v, i) => `${16 + (i / (vpinSeries.length - 1)) * 312},${104 - Math.min(1, Math.max(0, v)) * 90}`).join(' ')}
                  />
                )}
              </svg>
            </div>
          </section>

          <section className="panel">
            <header className="panel-header"><div><span className="eyebrow">PRICE IMPACT REGRESSION · C++20</span><h2>Kyle&apos;s Lambda &amp; Amihud</h2></div></header>
            <div className="panel-content">
              <div className="quant-kpi-row">
                <div><span>Kyle λ</span><b>{data.kyle_lambda.lambda.toExponential(2)}</b></div>
                <div><span>R²</span><b>{(data.kyle_lambda.r_squared * 100).toFixed(1)}%</b></div>
                <div><span>t-stat (p)</span><b>{data.kyle_lambda.t_stat.toFixed(2)} ({data.kyle_lambda.p_value.toExponential(1)})</b></div>
              </div>
              <div className="quant-kpi-row">
                <div><span>Amihud ILLIQ</span><b>{data.amihud.illiquidity.toExponential(2)}</b></div>
                <div><span>Weighted OFI</span><b>{data.multi_level_ofi.total_weighted_ofi.toFixed(0)}</b></div>
                <div><span>Obs</span><b>{data.kyle_lambda.observations}</b></div>
              </div>
              <div className="quant-ofi-list">
                {data.multi_level_ofi.cumulative_level_ofi.map((v, l) => (
                  <div className="quant-ofi-row" key={l}>
                    <span>L{l + 1}</span>
                    <div className="quant-ofi-track">
                      <div className={`quant-ofi-bar ${v >= 0 ? 'pos' : 'neg'}`} style={{ width: `${Math.min(100, (Math.abs(v) / maxOfi) * 100)}%` }} />
                    </div>
                    <b>{v >= 0 ? `+${v}` : v}</b>
                  </div>
                ))}
              </div>
            </div>
          </section>

          <section className="panel quant-span-2">
            <header className="panel-header"><div><span className="eyebrow">SPREAD DECOMPOSITION · C++20</span><h2>Multi-Horizon Markout Grid</h2></div></header>
            <div className="panel-content">
              <table className="quant-table">
                <thead>
                  <tr>
                    <th>Horizon</th>
                    <th>Evaluated</th>
                    <th>Eff. Spread</th>
                    <th>Realized Spread</th>
                    <th>Price Impact</th>
                    <th>VWAP Markout</th>
                    <th>t-stat</th>
                    <th>p-value</th>
                  </tr>
                </thead>
                <tbody>
                  {data.markout_grid.map((h) => (
                    <tr key={h.horizon_ms}>
                      <td><b>{h.horizon_ms} ms</b></td>
                      <td>{h.evaluated_trades} ({h.pending_trades} pend)</td>
                      <td>{h.mean_effective_spread.toFixed(3)}</td>
                      <td>{h.mean_realized_spread.toFixed(3)}</td>
                      <td>{h.mean_price_impact.toFixed(3)}</td>
                      <td className={h.vwap_markout >= 0 ? 'bid-text' : 'ask-text'}>{h.vwap_markout.toFixed(3)}</td>
                      <td>{h.t_stat.toFixed(2)}</td>
                      <td>{h.p_value < 0.001 ? h.p_value.toExponential(1) : h.p_value.toFixed(4)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
