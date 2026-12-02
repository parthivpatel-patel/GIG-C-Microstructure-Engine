import {IexBackfill} from './IexBackfill';
import {TradeTapePanel} from './TradeTapePanel';
import type {TradeTape} from './tradeTape';
import HistoricalMarket from './HistoricalMarket';
import {lazy,Suspense,useEffect,useRef,useState} from 'react';
import {validateMarketState,validateMarketDirectory} from './marketContract';
import {consumeMarketStream} from './marketStream';
import {request} from './api';
import {currentGeneration} from './marketPlot';
import {rational} from './format';
import {OptionalBoundary} from './OptionalBoundary';
const ResearchLab=lazy(()=>import('./ResearchLab'));
const Cloud=lazy(()=>import('./QuoteCloud'));
export type Observation={symbol:string;kind:string;timestamp:string;state:string;receipt_index:number;generation:number;source_timestamp_ns:string;source_sha256?:string;identity_sha256?:string;origin?:string;source_session_id?:string;received_at_ns?:string;received_at?:string;receive_age_seconds:number;out_of_order:boolean;data:Record<string,string>;instrument_metadata?:{name:string;exchange:string;identity_source:{authority:string;as_of:string|null}}};
type Rational={numerator:string;denominator:string};
export type NativeQuoteAnalytics={
 source_session_id:string;source_sha256:string;source_timestamp_ns:string;receipt_index:number;generation:number;origin:string;
}&({status:'AVAILABLE';engine:'native_C++20_AggregateDepth';level:'L1_SINGLE_VENUE_ONLY';metrics:Record<'spread'|'midpoint'|'microprice'|'depth_imbalance'|'bid_depth'|'ask_depth',Rational|null>}|{status:'UNAVAILABLE';reason:string});
export type TradeInputReceipt=[receipt:number,kind:'trade'|'correction'|'cancel',source:string,identity:string];
export type Feed={last_failure?:{category:string;phase:string;provider_code:string|null;code:string}|null;source_session_id?:string;trade_reconciliation?:Record<string,TradeTape>;trade_reconciliation_inputs?:Record<string,TradeInputReceipt[]>;native_quote_analytics?:Record<string,NativeQuoteAnalytics>;channels?:string[];schema:string;state:string;phase:string;connection_count:number;symbol_health:Record<string,{state:string;retained_current_generation:number}>;session_evidence:Record<string,{state:string;authority:string}>;reason:string|null;generation:number;symbols:string[];history:Observation[];observations:Observation[];readiness:{ready:boolean;reason:string|null;symbol_limit:number|null;retained_observation_scope_current?:boolean};metrics:Record<string,Record<string,Rational|number|string|null>>;accepted_observations:number;out_of_order_observations:number;retention_evictions:number;consecutive_failures:number};
function number(v:unknown){if(v===null||v===undefined)return 'Unavailable';if(typeof v==='object'&&'numerator' in v&&'denominator' in v){const r=v as Rational;return rational(r)}return String(v)}
export default function LiveMarket({comparison=false,focus}:{comparison?:boolean;focus?:{symbol:string;revision:number}}={}){
 const [feed,setFeed]=useState<Feed|null>(null),[error,setError]=useState(''),[selected,setSelected]=useState<string[]>(()=>{try{const x=JSON.parse(localStorage.getItem('gig.iex.pins.v1')||'null');if(Array.isArray(x)&&x.length&&x.length<=30&&x.every(v=>typeof v==='string'&&/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(v))&&new Set(x).size===x.length)return x}catch{}return ['AAPL','MSFT']}),[bars,setBars]=useState(false),[busy,setBusy]=useState(false),[paused,setPaused]=useState<Feed|null>(null),[cloud,setCloud]=useState(false),[windowSize,setWindow]=useState(256),[streamAttempt,setStreamAttempt]=useState(0),[query,setQuery]=useState(''),[directory,setDirectory]=useState('Reading accepted directory;listing identity does not grant feed entitlement'),[directoryProblem,setDirectoryProblem]=useState(false),[focusNotice,setFocusNotice]=useState(''),[choices,setChoices]=useState<string[]>(selected),[watch,setWatch]=useState<string[]>(()=>{try{const x=JSON.parse(localStorage.getItem('gig.iex.watch.v1')||'[]');if(Array.isArray(x)&&x.length<=30&&x.every(s=>typeof s==='string'&&/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(s)))return Array.from(new Set(x))}catch{}return []});
 useEffect(()=>{if(!focus?.revision)return;const symbol=focus.symbol;if(!/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(symbol)){setError('Invalid requested research identity');return}setChoices(a=>Array.from(new Set([symbol,...a])).slice(0,100));setWatch(a=>Array.from(new Set([symbol,...a])).slice(0,20));setFocusNotice(`${symbol} selected for research;pin it within the subscription limit to acquire authorized input. No provider connection was started.`)},[focus?.symbol,focus?.revision]);
 const directoryRequest=useRef<AbortController|null>(null);
 async function searchDirectory(value:string,initial=false){
  directoryRequest.current?.abort();
  const controller=new AbortController();directoryRequest.current=controller;
  try{
   const raw=await request('/stocks/market-search?q='+encodeURIComponent(value),undefined,10000,controller.signal);
   if(controller.signal.aborted)return;
   const result=validateMarketDirectory(raw);
   const symbols=result.results.map(r=>r.symbol);
   setChoices(old=>initial?[...new Set([...old,...symbols])].slice(0,100):symbols);
   setDirectory(`${result.catalog_count} catalog identities · ${result.source.authority.replaceAll('_',' ')} · as of ${result.source.as_of||'unavailable'}`);
   setDirectoryProblem(false);
  }catch{
   if(!controller.signal.aborted){
    setDirectory('Stock directory unavailable. Saved symbols do not establish current listing or feed coverage.');
    setDirectoryProblem(true);
   }
  }finally{if(directoryRequest.current===controller)directoryRequest.current=null}
 }
 useEffect(()=>{
  void searchDirectory('',true);
  return()=>directoryRequest.current?.abort();
 },[]);
 const stream=useRef<AbortController|null>(null);
 const command=useRef<AbortController|null>(null);
 useEffect(()=>()=>{command.current?.abort();command.current=null},[]);
 useEffect(()=>{
  if(busy)return;
  const controller=new AbortController();stream.current=controller;
  async function connect(){
   for(let attempt=0;!controller.signal.aborted&&attempt<5;attempt++){
    try{
     await consumeMarketStream(controller.signal,raw=>{
      if(controller.signal.aborted)return;
      setFeed(validateMarketState(raw));setError('');
     });
    }catch(e){if(!controller.signal.aborted)setError((e as Error).message)}
    if(controller.signal.aborted)break;
    await new Promise<void>(resolve=>{
     const done=()=>{clearTimeout(timer);controller.signal.removeEventListener('abort',done);resolve()};
     const timer=setTimeout(done,Math.min(16000,1000*2**attempt));
     controller.signal.addEventListener('abort',done,{once:true});
    });
   }
   if(!controller.signal.aborted)setError('Stock push retry budget exhausted;use Reconnect browser stream');
  }
  void connect();
  return()=>{controller.abort();if(stream.current===controller)stream.current=null};
 },[streamAttempt,busy]);
 useEffect(()=>{try{localStorage.setItem('gig.iex.pins.v1',JSON.stringify(selected))}catch{}},[selected]);
 useEffect(()=>{try{localStorage.setItem('gig.iex.watch.v1',JSON.stringify(watch))}catch{}},[watch]);
 const act=async(stop=false)=>{
  if(command.current)return;
  const controller=new AbortController();command.current=controller;
  stream.current?.abort();setPaused(null);setFeed(null);setBusy(true);
  try{
   const state=await request('/stocks/live',stop?{action:'stop'}:{
    action:'start',symbols:selected,channels:bars?['quotes','trades','bars']:['quotes','trades'],
   },10000,controller.signal);
   if(controller.signal.aborted)return;
   setFeed(validateMarketState(state));setError('');
  }catch(e){if(!controller.signal.aborted)setError((e as Error).message)}
  finally{
   if(command.current===controller){command.current=null;setBusy(false)}
  }
 };
 const pauseEligible=!!feed&&!error&&feed.readiness.retained_observation_scope_current!==false;
 const displayPaused=!!paused&&pauseEligible&&feed?.source_session_id===paused.source_session_id&&feed?.generation===paused.generation;
 useEffect(()=>{if(paused&&!displayPaused)setPaused(null)},[paused,displayPaused]);
 const shown=error||!pauseEligible?null:displayPaused?paused:feed,limit=feed?.readiness.symbol_limit||4,rows=currentGeneration(shown?.history||[],shown?.generation??-1).slice(-windowSize),symbols=shown?.symbols.length?shown.symbols:selected;
 return <section aria-label="Multi-stock market workspace" className={"panel market-workbench "+(comparison?"market-workbench-comparison":"")}><header className="panel-header"><div><span className="eyebrow">VENUE-LIMITED OBSERVATIONS</span><h2>{comparison?'Multi-stock research comparison':'Live market comparison'}</h2></div><span className="tag">{displayPaused?'PAUSED DISPLAY':error?'UNAVAILABLE':feed?.state||'UNAVAILABLE'}</span></header><div className="panel-content market-workbench-body"><aside className="market-console" aria-label="Market source and subscriptions">
 <p className="market-boundary">IEX Level 1 only · no SIP/NBBO,depth or native book mutation. Explicit opt-in acquisition. Search the accepted security directory;at most {limit} concurrent symbols. Proof-authorized browser push coalesces bounded snapshots up to four times per second;not a tick-complete tape.</p>
 <form className="inline-controls" onSubmit={e=>{e.preventDefault();void searchDirectory(query)}}>
  <label>Search authorized stock directory<input value={query} maxLength={80} onChange={e=>{
   directoryRequest.current?.abort();setQuery(e.target.value);
  }}/></label><button>Find stocks</button>
 </form><p className="panel-note" role={directoryProblem?'alert':'status'}>{directory}</p>{focusNotice&&<p role="status">{focusNotice}</p>}<fieldset><legend>Pin stocks for one shared stream</legend><div className="inline-controls">{Array.from(new Set([...selected,...choices])).map(s=><span key={s}><label><input type="checkbox" checked={selected.includes(s)} disabled={busy||!selected.includes(s)&&selected.length>=limit} onChange={()=>setSelected(a=>a.includes(s)?a.filter(x=>x!==s):[...a,s])}/>{s}</label><button type="button" aria-label={watch.includes(s)?`Remove ${s} from watchlist`:`Save ${s} to watchlist`} onClick={()=>setWatch(w=>w.includes(s)?w.filter(x=>x!==s):[...w,s].slice(-20))}>{watch.includes(s)?'Saved':'Save'}</button></span>)}</div></fieldset><details><summary>Saved research watchlist · {watch.length} symbols (not subscriptions)</summary><div className="inline-controls">{watch.length?watch.map(s=><button key={s} disabled={!selected.includes(s)&&selected.length>=limit} onClick={()=>setSelected(a=>a.includes(s)?a.filter(x=>x!==s):[...a,s])}>{s} saved research</button>):<p>No saved symbols. Save identifiers from search results without acquiring data.</p>}</div></details>
 <div className="inline-controls"><label><input type="checkbox" checked={bars} onChange={e=>setBars(e.target.checked)}/>Include minute bars</label><button disabled={busy||!selected.length||selected.length>limit||!feed?.readiness.ready} onClick={()=>void act()}>Apply authorized subscriptions</button><button disabled={busy} onClick={()=>void act(true)}>Stop shared stream</button><button disabled={!pauseEligible} onClick={()=>setPaused(displayPaused?null:feed)}>{displayPaused?'Resume current display':'Pause visualization'}</button><label>Retained view<select value={windowSize} onChange={e=>setWindow(Number(e.target.value))}><option value={32}>32 observations</option><option value={64}>64 observations</option><option value={256}>256 observations</option></select></label><button onClick={()=>setCloud(!cloud)} aria-pressed={cloud}>{cloud?'Hide Level 1 3D':'Enable Level 1 3D'}</button></div>
 <button onClick={()=>setStreamAttempt(n=>n+1)}>Reconnect browser stream</button><p role="status">Current transport:{feed?.phase||'Checking'} · {feed?.reason||feed?.readiness.reason||'No provider error reported'} · retries {feed?.consecutive_failures||0} · upstream opens (lifetime) {feed?.connection_count||0}. {displayPaused?'Display frozen;ingestion continues. Values below are retained,not current.':''}</p>{feed?.last_failure&&<p className="panel-note">Provider diagnostic: {feed.last_failure.category} · phase {feed.last_failure.phase} · code {feed.last_failure.provider_code??feed.last_failure.code}. The phase classifies the rejection;no entitlement is inferred from an unknown provider code.</p>}{error&&<p role="alert">{error}</p>}
 </aside><div className="market-observation-stage">
 <ObservationDetails collapsed={comparison}><div className="stock-provider-grid">{symbols.map(s=>{const q=shown?.observations.find(x=>x.symbol===s&&x.kind==='quote'),t=shown?.observations.find(x=>x.symbol===s&&x.kind==='trade'),m=shown?.metrics[s],native=shown?.native_quote_analytics?.[s];return <article className="panel" key={s}><div className="panel-content"><h3>{s} <span className="tag">{displayPaused?'PAUSED':error?'UNAVAILABLE':q?.state||'UNAVAILABLE'}</span></h3><p className="panel-note">{q?.instrument_metadata?.name||'Identity metadata unavailable'} · {q?.instrument_metadata?.exchange||'Unknown listing exchange'} · {q?.instrument_metadata?.identity_source.authority||'No identity authority'}</p><div className="inline-controls"><div>Bid <strong>{q?.data.bid||'—'}</strong> × {q?.data.bid_size||'—'}</div><div>Ask <strong>{q?.data.ask||'—'}</strong> × {q?.data.ask_size||'—'}</div></div><p>Last print {t?.data.price||'Unavailable'} · size {t?.data.size||'—'} · {displayPaused?'PAUSED':error?'UNAVAILABLE':t?.state||'UNAVAILABLE'}</p><p className="panel-note">Feed {shown?.symbol_health?.[s]?.state||'UNAVAILABLE'} · session {shown?.session_evidence?.[s]?.state||'UNKNOWN'} ({shown?.session_evidence?.[s]?.authority||'no schedule authority'}).</p><p className="panel-note">Source {q?.timestamp||'unavailable'} · received {q?.received_at_ns??'unavailable'} ns · receive age {q?number(q.receive_age_seconds)+'s':'unavailable'} · clocks unsynchronized;not network latency.</p><details><summary>Window analytics and exact metrics</summary><dl>{[['Spread','spread'],['Midprice','midprice'],['Relative spread','relative_spread'],['Quote observations / source second','quote_frequency_per_source_second'],['Trade prints / source second','trade_frequency_per_source_second'],['Best-quote size imbalance','best_quote_size_imbalance'],['Retained mid return','retained_mid_return'],['Unannualized log-mid variation','realized_log_mid_volatility'],['Trade size sum (uncorrected window)','observed_trade_size_sum']].map(([label,key])=><div key={key}><dt>{label}</dt><dd title={JSON.stringify(m?.[key]??null)}>{number(m?.[key])}</dd></div>)}</dl></details>{native?.status==='AVAILABLE'?<p className="panel-note">Native best-quote microprice <strong title={JSON.stringify(native.metrics.microprice)}>{number(native.metrics.microprice)}</strong> · quote receipt {native.receipt_index} · {native.origin==='HISTORICAL_SYNTHETIC'?'synthetic':'IEX observed'}</p>:native?.status==='UNAVAILABLE'?<p className="panel-note">Native microprice unavailable for quote receipt {native.receipt_index}.</p>:null}<QuoteTrace rows={rows.filter(r=>r.symbol===s&&r.kind==='quote'&&!r.out_of_order)}/></div></article>})}</div></ObservationDetails>
 {comparison&&<><div className="atlas-table-scroll" tabIndex={0}><table className="market-comparison-table"><caption>Shared retained window · exact backend metrics,approximate formatting · no synchronized-close return</caption><thead><tr><th>Symbol</th><th>State</th><th>Spread</th><th>Mid return</th><th>Log-mid variation</th></tr></thead><tbody>{symbols.map(s=><tr key={s}><th>{s}</th><td>{shown?.symbol_health?.[s]?.state||'Unavailable'}</td><td>{number(shown?.metrics[s]?.spread)}</td><td>{number(shown?.metrics[s]?.retained_mid_return)}</td><td>{number(shown?.metrics[s]?.realized_log_mid_volatility)}</td></tr>)}</tbody></table></div><button aria-pressed={cloud} onClick={()=>setCloud(!cloud)}>{cloud?'Hide coordinated 3D':'Open coordinated 3D comparison'}</button>{cloud&&<OptionalBoundary><Suspense fallback={<p role="status">Loading coordinated comparison…</p>}><Cloud rows={rows} symbols={symbols} initialMode="comparison"/></Suspense></OptionalBoundary>}</>}
 {cloud&&!comparison&&<OptionalBoundary><Suspense fallback={<p role="status">Loading optional Level 1 renderer…</p>}><div className="stock-provider-grid">{symbols.map(symbol=><Cloud key={symbol} rows={rows.map(r=>({...r,state:displayPaused?'PAUSED':error?'UNAVAILABLE':r.state}))} symbols={[symbol]}/>)}</div></Suspense></OptionalBoundary>}
 {!displayPaused&&pauseEligible&&feed?.readiness.ready&&feed.phase==='SUBSCRIBED'&&feed.source_session_id&&<IexBackfill key={feed.source_session_id+':'+feed.generation} capture={feed.source_session_id} generation={feed.generation}/>}
 {shown?.trade_reconciliation&&<TradeTapePanel tapes={shown.trade_reconciliation}/>}
 <OptionalBoundary><Suspense fallback={<p role="status">Loading Level 1 research…</p>}><ResearchLab rows={rows} symbols={symbols} focusSymbol={focus?.revision?focus.symbol:undefined} sourceStatus={displayPaused?'PARENT_DISPLAY_PAUSED':error?'BROWSER_TRANSPORT_UNAVAILABLE':shown?.phase||'UNAVAILABLE'}/></Suspense></OptionalBoundary>
 {comparison&&<HistoricalMarket symbols={symbols}/>}
 <p className="panel-note">Accepted {feed?.accepted_observations||0} · out-of-order {feed?.out_of_order_observations||0} · retention evictions {feed?.retention_evictions||0}. Global history capped at256;display window is incomplete. Older timestamps remain diagnostic without rolling back latest prices. Subscription changes use acknowledged in-place handover on the shared socket;transition gaps remain explicit.</p><details><summary>Analytics and licensing boundaries</summary><p>Exact server-side rational metrics,formatted approximately for display. Spread and mid use valid ordered nonzero best quotes;imbalance is best-quote sizes only. Realized log-mid variation uses retained ordered observations,not annualized volatility or a forecast. Corrections suppress unreconciled trade aggregates. No previous-session-close comparison or market-open assertion.</p><p>LIVE L2/L3 — NOT AUTHORIZED. Native synthetic historical L3 remains in the separate replay workspace. Provider configuration is not entitlement verification.</p></details>
 </div></div></section>
}
function QuoteTrace({rows}:{rows:Observation[]}){const values=rows.flatMap(r=>[Number(r.data.bid),Number(r.data.ask)]).filter(Number.isFinite);if(!values.length)return <p>No quote trajectory available.</p>;const lo=Math.min(...values),hi=Math.max(...values),span=hi-lo||1;return <figure><svg viewBox="0 0 400 120" role="img" aria-label="Discrete retained bid and ask observations;capture order horizontal,price vertical" style={{width:'100%',height:120}}>{rows.map((r,i)=><g key={r.receipt_index}>{['bid','ask'].map(k=><circle key={k} cx={10+i/Math.max(1,rows.length-1)*380} cy={hi===lo?60:110-(Number(r.data[k])-lo)/span*100} r="2.5" fill={k==='bid'?'#35cdb0':'#f27b89'}><title>{r.symbol} {k} {r.data[k]} at {r.timestamp} · {r.state}</title></circle>)}</g>)}</svg><figcaption>Discrete bid/ask · capture order → · price {lo}–{hi} · no interpolated depth</figcaption></figure>}

function ObservationDetails({collapsed,children}:{collapsed:boolean;children:React.ReactNode}){return collapsed?<details className="comparison-observations"><summary>Per-symbol quotes,trades and source diagnostics</summary>{children}</details>:<>{children}</>}
