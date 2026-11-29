import {rational} from './format';
import type {Fraction} from './contracts';
type ModelResult={classification?:string;kalman?:{filtered_mean:number[]};garch?:{one_step_variance:number[];fitted:boolean};hmm?:{high_volatility_probability:number[];fitted:boolean};historical_risk?:{var:Fraction;expected_shortfall:Fraction;confidence:string;tail_count:number};strategy?:{turnover_units:number}};
export function ResearchSummary({value}:{value:unknown}){const x=value as ModelResult;if(!x||typeof x!=='object')return null;const last=(v:number[]|undefined)=>Array.isArray(v)&&typeof v.at(-1)==='number'&&Number.isFinite(v.at(-1))?v.at(-1)!.toPrecision(6):'Unavailable';return <section aria-label="Authored model diagnostics"><p className="notice">USER-AUTHORED INPUT · fixed parameters, not fitted forecasts. No predictive accuracy claim.</p><div className="atlas-ratio-grid">{[['Kalman filtered return',last(x.kalman?.filtered_mean),'Scalar fixed noise assumptions; latest filtered mean, not a price target.'],['GARCH one-step variance',last(x.garch?.one_step_variance),'Return-squared units; fixed coefficients, not an estimated model.'],['HMM high-volatility probability',last(x.hmm?.high_volatility_probability),'Forward-filter state weight; not confidence in a prediction.'],['Historical VaR · 95%',rational(x.historical_risk?.var),'Worst ceil(5%N) loss order statistic; same input horizon.'],['Historical expected shortfall',rational(x.historical_risk?.expected_shortfall),'Mean of the same empirical tail; small samples are unstable.']].map(([name,value,note])=><article className="atlas-ratio-card" key={name}><h3>{name}</h3><strong>{value}</strong><p>{note}</p></article>)}</div></section>}
type CostSummary={
 filled_lots:string;unfilled_lots:string;execution_vwap?:{value:Fraction|null};
 gross_notional?:Fraction;delay_cost?:Fraction;spread_cost?:Fraction;fees:Fraction;
 slippage?:Fraction;opportunity_cost?:Fraction;implementation_shortfall?:Fraction;currency_shortfall:Fraction;
};
type SimulationResult={
 origin?:string;algorithm?:string;provenance?:{scenario?:string;terminal_midpoint_ticks?:string;authored_fee_input?:string};
 costs?:{data?:{result?:{summary?:CostSummary}}};
 plan?:{data?:{children?:{decision_time:string;order:{id:string;quantity:string}}[]}};
 simulation?:{data?:{state?:{exchange_fills?:{maker:string;taker:string;price:string;quantity:string}[]}}};
};

function NativeCostBreakdown({summary:s}:{summary:CostSummary}){
 const metrics:[string,Fraction|null|undefined,string][]=[
  ['Execution VWAP',s.execution_vwap?.value,'ticks'],
  ['Gross notional',s.gross_notional,'tick lots'],
  ['Decision delay',s.delay_cost,'tick lots'],
  ['Spread cost',s.spread_cost,'tick lots'],
  ['Slippage',s.slippage,'tick lots'],
  ['Fees',s.fees,'tick lots'],
  ['Unfilled opportunity cost',s.opportunity_cost,'tick lots'],
  ['Implementation shortfall',s.implementation_shortfall,'tick lots'],
  ['Currency shortfall',s.currency_shortfall,'declared currency'],
 ];
 return <details><summary>Exact native transaction costs</summary>
  <div className="atlas-table-scroll" role="region" aria-label="Native transaction-cost breakdown" tabIndex={0}>
   <table><caption>Signed costs from the simulated fills and authored benchmarks</caption>
    <thead><tr><th scope="col">Component</th><th scope="col">Exact fraction</th><th scope="col">Units</th></tr></thead>
    <tbody>{metrics.map(([label,amount,unit])=><tr key={label}><th scope="row">{label}</th>
     <td>{amount?<code>{amount.numerator}/{amount.denominator}</code>:'Unavailable'}</td><td>{unit}</td></tr>)}</tbody>
   </table>
  </div>
 </details>;
}

export function SimulationSummary({value}:{value:unknown}){
 const x=value as SimulationResult;
 const s=x?.costs?.data?.result?.summary,orders=x?.plan?.data?.children,fills=x?.simulation?.data?.state?.exchange_fills;
 if(x?.origin!=='SIMULATED'||!s)return <p>Structured native summary unavailable.</p>;
 return <>
  <p>{x.algorithm??'Native schedule'} · {x.provenance?.scenario??'authored simulation'}</p>
  {x.provenance?.terminal_midpoint_ticks&&<p>Authored terminal midpoint {x.provenance.terminal_midpoint_ticks} ticks</p>}
  {x.provenance?.authored_fee_input!==undefined&&<p>Authored fee per filled lot <code>{x.provenance.authored_fee_input}</code> ticks. Negative values represent rebates.</p>}
  <div className="atlas-financial-grid">
   {[['Filled lots',s.filled_lots],['Unfilled lots',s.unfilled_lots],
     ['Opportunity cost · tick lots',rational(s.opportunity_cost)],
     ['Currency shortfall',rational(s.currency_shortfall)],['Fees · tick lots',rational(s.fees)]].map(([name,v])=>
     <article className="atlas-fact-card" key={name}><h3>{name}</h3><strong>{v??'Unavailable'}</strong></article>)}
  </div>
  <NativeCostBreakdown summary={s}/>
  <div className="atlas-table-scroll" role="region" aria-label="Native child schedules" tabIndex={0}>
   <table><caption>Simulated child orders</caption>
    <thead><tr><th scope="col">Order ID</th><th scope="col">Decision time (ns)</th><th scope="col">Quantity (lots)</th></tr></thead>
    <tbody>{orders?.map(o=><tr key={o.order.id}><th scope="row">{o.order.id}</th><td>{o.decision_time}</td><td>{o.order.quantity}</td></tr>)}</tbody>
   </table>
  </div>
  <div className="atlas-table-scroll" role="region" aria-label="Native simulated fills" tabIndex={0}>
   <table><caption>Native simulated exchange fills</caption>
    <thead><tr><th scope="col">Maker</th><th scope="col">Taker</th><th scope="col">Price (ticks)</th><th scope="col">Quantity (lots)</th></tr></thead>
    <tbody>{fills?.map((f,i)=><tr key={i}><th scope="row">{f.maker}</th><td>{f.taker}</td><td>{f.price}</td><td>{f.quantity}</td></tr>)}</tbody>
   </table>
  </div>
 </>;
}
