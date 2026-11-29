import {useEffect,useRef,useState} from 'react';
import {request} from './api';
import type {Fraction} from './contracts';

const labels={
  ofi:'Top-of-book order-flow imbalance',
  quote_intensity:'Quote observations per logical second',
  window_return:'Midpoint return',
  realized_variance:'Midpoint realized variance',
} as const;
const coverageLabels={
  fresh_fraction:'Fresh two-sided share of the window',
  mean_spread:'Time-weighted spread (ticks)',
  mean_bid_quantity:'Time-weighted best bid quantity (lots)',
  mean_ask_quantity:'Time-weighted best ask quantity (lots)',
} as const;
type Metric={value:Fraction|null;unavailable:string|null};
type Flow={
  schema:string;origin:string;dataset:string;fixture_sha256:string;position:number;
  clock:string;as_of_elapsed_ns:string;window_ns:string;
  trade_observations_used:false;provider_requested:false;
  metrics:Record<keyof typeof labels,Metric>;parents:{journal_prefix:string}[];
  quote_coverage:Record<keyof typeof coverageLabels,Metric>;
  source_references:{window_open_quote_prefix:string|null;window_close_quote_prefix:string|null;trades:[]};
};
function admit(raw:unknown,position:number,fixture:string):Flow{
  const f=raw as Flow;
  if(!f||f.schema!=='gig.terminal.authored_quote_flow.v1'||f.origin!=='HISTORICAL_SYNTHETIC'||
     f.dataset!=='terminal-authored-v2'||f.fixture_sha256!==fixture||f.position!==position||
     f.clock!=='AUTHORED_LOGICAL_50MS'||f.as_of_elapsed_ns!==String((position-1)*50000000)||
     f.window_ns!==String(Math.min(20,position-1)*50000000)||
     f.trade_observations_used!==false||f.provider_requested!==false||
     !Array.isArray(f.parents)||f.parents.length!==position||
     f.parents.some((parent,i)=>parent.journal_prefix!==String(i+1)))throw Error('Invalid authored quote flow');
  const sources=f.source_references;
  if(!sources||Object.keys(sources).sort().join(',')!=='trades,window_close_quote_prefix,window_open_quote_prefix'||
     !Array.isArray(sources.trades)||sources.trades.length||
     sources.window_open_quote_prefix!==null&&sources.window_open_quote_prefix!==String(position-Math.min(20,position-1))||
     sources.window_close_quote_prefix!==null&&sources.window_close_quote_prefix!==String(position))
    throw Error('Invalid native window quote references');
  const admitMetric=(metric:Metric|undefined)=>{
    if(!metric||(metric.value===null?typeof metric.unavailable!=='string':
      !metric.value||!/^[-]?(0|[1-9][0-9]{0,38})$/.test(metric.value.numerator)||
      !/^[1-9][0-9]{0,38}$/.test(metric.value.denominator)))throw Error('Invalid exact quote metric');
  };
  for(const key of Object.keys(labels) as (keyof typeof labels)[])admitMetric(f.metrics?.[key]);
  if(!f.quote_coverage||Object.keys(f.quote_coverage).length!==4)throw Error('Missing quote coverage');
  for(const key of Object.keys(coverageLabels) as (keyof typeof coverageLabels)[]){
    admitMetric(f.quote_coverage[key]);
    const point=f.quote_coverage[key].value;
    if(point&&!/^\d+$/.test(point.numerator))throw Error('Invalid negative quote coverage');
  }
  const fresh=f.quote_coverage.fresh_fraction.value;
  if(!fresh||BigInt(fresh.numerator)>BigInt(fresh.denominator))throw Error('Invalid fresh quote fraction');
  return f;
}

export function NativeQuoteFlow({position,fixture}:{position:number;fixture:string}){
  const [report,setReport]=useState<Flow|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const pending=useRef<AbortController|null>(null);
  useEffect(()=>{
    setReport(null);setBusy(false);setError('');
    return()=>{pending.current?.abort();pending.current=null};
  },[fixture]);
  async function capture(){
    pending.current?.abort();
    const current=new AbortController();
    pending.current=current;
    setBusy(true);setError('');
    try{
      const candidate=admit(await request('/research/native-quote-flow',{position,source_references:true,quote_coverage:true},10000,current.signal),position,fixture);
      if(pending.current===current)setReport(candidate);
    }catch{
      if(pending.current===current)setError('Native quote flow is unavailable for this replay position.');
    }finally{
      if(pending.current===current){pending.current=null;setBusy(false)}
    }
  }
  return <section aria-label="Native authored quote flow" aria-busy={busy}>
    <button type="button" onClick={()=>void capture()} disabled={busy||position<2}>Calculate native quote flow</button>
    {error&&<p role="alert">{error}</p>}
    {report&&report.fixture_sha256===fixture&&report.position<=position&&<>
      <p>Authored replay position {report.position} · {Number(report.window_ns)/1000000} ms logical window. Quotes only.</p>
      <dl>{(Object.keys(labels) as (keyof typeof labels)[]).map(key=>{
        const value=report.metrics[key].value;
        return <div key={key}><dt>{labels[key]}</dt><dd>{value?<code>{value.numerator}/{value.denominator}</code>:'Unavailable'}</dd></div>;
      })}</dl>
      <p>The weighted means use only the fresh two-sided intervals.</p>
      <dl>{(Object.keys(coverageLabels) as (keyof typeof coverageLabels)[]).map(key=>{
        const value=report.quote_coverage[key].value;
        return <div key={key}><dt>{coverageLabels[key]}</dt><dd>{value?<code>{value.numerator}/{value.denominator}</code>:'Unavailable'}</dd></div>;
      })}</dl>
      <details><summary>Source lineage</summary><p>Fixture SHA-256 <code>{report.fixture_sha256}</code></p><p>{report.parents.length} native replay quote references.</p>
        <p>Opening quote prefix {report.source_references.window_open_quote_prefix??'unavailable'} · closing quote prefix {report.source_references.window_close_quote_prefix??'unavailable'}.</p>
      </details>
    </>}
  </section>;
}
