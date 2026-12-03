import {secHistoryRequest} from './secHistory';
import type {SECShardCoverage} from './secHistory';
import HistoricalMarket from './HistoricalMarket';
import CompanyCoverage from './CompanyCoverage';
import {AcceptanceView} from './AcceptanceView';
import {SECStatus} from './SECStatus';
import LiveMarket from './LiveMarket';
import {LiveIEX} from './LiveIEX';
import {PortfolioLab} from './PortfolioLab';
import {TabbedViews} from './TabbedViews';
import {HistoryArchive} from './HistoryArchive';
import {ResearchDiagnostics} from './ResearchDiagnostics';
import {OptionalBoundary} from './OptionalBoundary';
import {lazy,Suspense,memo,useEffect,useRef,useState} from 'react';
import {ResearchSummary} from './ResearchSummary';
import {InstitutionalReports} from './InstitutionalReports';
import {useScopedCalculation} from './useScopedCalculation';
const VolatilitySurface=lazy(()=>import('./VolatilitySurface').then(m=>({default:m.VolatilitySurface})));
const ResearchLab=lazy(()=>import('./ResearchLab'));
import {equityBarResearch} from './research3d';
import type {Point} from './VolatilitySurface';
import {request,readCompanyV2} from './api';
import {FinancialWorkspace} from './FinancialWorkspace';
import {FilingExplorer} from './FilingExplorer';
import {validateCompany} from './financial';
import type {CompanyV2} from './financial';
import {pretty,researchNumber} from './format';
import {Candlesticks,QuotePanel} from './EquityPanels';
import type {EquityPriceData} from './EquityPanels';
import OptionChain,{admitOptionPages} from './OptionChain';
import type {OptionMarket} from './OptionChain';
type Identity={symbol:string;company_name:string;exchange:string;cik:string|null;identity_source:string};
type Filing={form:string;filed:string;accepted_at:string|null;url:string;amendment:boolean;report_date?:string|null;accession?:string};
type Fact={concept:string;value:string;unit:string;start:string|null;end:string;filed:string;accession:string;form?:string;duration_days?:number|null};
type Workspace={sec_refresh?:{status:string;reason?:string;next_refresh_seconds?:number};instrument:Identity;classification:string;configuration:Record<string,{ready?:boolean;reason?:string;missing_configuration?:string[];action?:string;last_error?:string}>;load:{status:string};options_market:OptionMarket;capabilities:{sec_refresh:boolean;iex_refresh:boolean;options_quotes:boolean};fundamentals:{historical_coverage?:SECShardCoverage;filings_received_at?:string;status:string;reason?:string;received_at?:string;freshness?:string;last_refresh_error?:string|null;filings?:Filing[];financials?:{history:Record<string,Fact[]>;ratios:unknown};timeline?:{event:string;published_at:string|null;filing_date:string;url:string}[];institutional_holdings?:{reason:string}};prices:EquityPriceData};
type OptionResult={classification:string;metrics:Record<string,number>;implied_volatility:number|null;surface:Point[][];surface_scope:string;surface_coverage?:{total:number;available:number;unavailable:number};limitations:string[]};
const tabs=['Overview','Live Market','Financials','Filings','Institutional','Options','Quant & Risk','News'] as const;
function saved(key:string){try{const x=JSON.parse(localStorage.getItem(key)||'[]');return Array.isArray(x)?x.filter((s:unknown)=>typeof s==='string'&&/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(s)).slice(0,20):[]}catch{return []}}
function Details({value,label}:{value:unknown;label:string}){const [open,setOpen]=useState(false);return <details className="json-view" aria-label={label} onToggle={e=>setOpen(e.currentTarget.open)}><summary>{label}</summary>{open&&<pre>{pretty(value)}</pre>}</details>}
function Box({title,children}:{title:string;children:React.ReactNode}){return <section className="panel"><header className="panel-header"><h2>{title}</h2></header><div className="panel-content">{children}</div></section>}
function StockIntelligence({selectedSymbol='AAPL',selectionRevision=0,onMarketResearch}:{selectedSymbol?:string;selectionRevision?:number;onMarketResearch?:(symbol:string)=>void}){
 const [contract,setContract]=useState<CompanyV2|null>(null),[v2error,setV2Error]=useState('');
 const [query,setQuery]=useState(''),[company,setCompany]=useState<Workspace|null>(null),[tab,setTab]=useState<typeof tabs[number]>('Overview'),[watch,setWatch]=useState<string[]>(()=>saved('gig.stock.watch.v1')),[recent,setRecent]=useState<string[]>(()=>saved('gig.stock.recent.v1')),[error,setError]=useState(''),[busy,setBusy]=useState(false),[loading,setLoading]=useState(false),[spot,setSpot]=useState('100'),[strike,setStrike]=useState('100'),[sigma,setSigma]=useState('.2'),[years,setYears]=useState('1'),[right,setRight]=useState('call'),[timeframe,setTimeframe]=useState('1Day'),[target,setTarget]=useState(''),[returns,setReturns]=useState(Array.from({length:40},(_,i)=>i%3===0?'-0.01':'0.005').join(','));
 const symbol=company?.instrument.symbol??null;
 const optionCalc=useScopedCalculation<OptionResult>(JSON.stringify([symbol,spot,strike,sigma,years,right,target]));
 const researchCalc=useScopedCalculation<unknown>(JSON.stringify([symbol,returns]));
 const search=useScopedCalculation<Identity[]>(query);
 const options=optionCalc.result,quant=researchCalc.result,results=search.result??[];
 const selectVersion=useRef(0),mounted=useRef(true);
 const selectedRequest=useRef<AbortController|null>(null),operation=useRef<AbortController|null>(null);
 useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;selectVersion.current++;selectedRequest.current?.abort();operation.current?.abort()}},[]);
 const current=(version:number,signal:AbortSignal)=>mounted.current&&version===selectVersion.current&&!signal.aborted;
 function admitCompany(value:Workspace,symbol:string){
  if(value?.instrument?.symbol!==symbol||typeof value.instrument.identity_source!=='string'||
     typeof value.classification!=='string'||!value.configuration||!value.capabilities||!value.fundamentals||
     typeof value.fundamentals.status!=='string'||!value.prices||typeof value.load?.status!=='string')
   throw Error('Company response disagrees with the selected symbol');
  admitOptionPages(value.options_market);
  return value;
 }
 const select=async(symbol:string)=>{
  const version=++selectVersion.current;
  selectedRequest.current?.abort();operation.current?.abort();operation.current=null;
  const controller=new AbortController(),{signal}=controller;
  selectedRequest.current=controller;
  const path='/stocks/company?symbol='+encodeURIComponent(symbol);
  setCompany(null);setError('');setBusy(true);setLoading(false);
  try{
   let value=admitCompany(await request<Workspace>(path,undefined,10000,signal),symbol);
   if(!current(version,signal))return;
   setCompany(value);setRecent(old=>[symbol,...old.filter(x=>x!==symbol)].slice(0,8));setBusy(false);
   if(value.capabilities.sec_refresh||value.capabilities.iex_refresh||value.capabilities.options_quotes){
    setLoading(true);
    value=admitCompany(await request<Workspace>('/stocks/load',{symbol,timeframe},10000,signal),symbol);
    if(!current(version,signal))return;
    setCompany(value);
    for(let i=0;i<125&&value.load.status==='LOADING';i++){
     await new Promise(resolve=>setTimeout(resolve,500));
     if(!current(version,signal))return;
     value=admitCompany(await request<Workspace>(path,undefined,10000,signal),symbol);
     if(!current(version,signal))return;
     setCompany(value);
    }
   }
  }catch(e){if(current(version,signal))setError((e as Error).message)}
  finally{
   if(selectedRequest.current===controller)selectedRequest.current=null;
   if(current(version,signal)){setBusy(false);setLoading(false)}
  }
 };
 useEffect(()=>{void select(selectedSymbol)},[selectedSymbol,selectionRevision]);
 useEffect(()=>{const controller=new AbortController();setContract(null);setV2Error('');const symbol=company?.instrument.symbol;if(!symbol)return;
  void readCompanyV2(symbol,false,0,undefined,controller.signal).then(x=>{const validated=validateCompany(x,symbol);if(!controller.signal.aborted)setContract(validated)}).catch(e=>{if(!controller.signal.aborted)setV2Error((e as Error).message)});
  return()=>controller.abort();
 },[company?.instrument.symbol,company?.fundamentals.received_at,company?.fundamentals.filings_received_at]);
 useEffect(()=>{try{localStorage.setItem('gig.stock.watch.v1',JSON.stringify(watch))}catch{}},[watch]);useEffect(()=>{try{localStorage.setItem('gig.stock.recent.v1',JSON.stringify(recent))}catch{}},[recent]);
 const run=async(task:(signal:AbortSignal,version:number)=>Promise<void>)=>{
  if(operation.current)return;
  const controller=new AbortController(),{signal}=controller,version=selectVersion.current;
  operation.current=controller;
  setBusy(true);setError('');
  try{await task(signal,version)}catch(e){if(current(version,signal))setError((e as Error).message)}
  finally{if(operation.current===controller)operation.current=null;if(current(version,signal))setBusy(false)}
 };
 const refresh=(provider:string,optionContinuation:string|null=null)=>void run(async(signal,version)=>{
  if(!symbol)return;
  const end=new Date().toISOString().slice(0,10),start=new Date(Date.now()-(timeframe==='1Min'?3:timeframe==='1Hour'?14:90)*86400000).toISOString().slice(0,10);
  try{
   const value=admitCompany(await request<Workspace>('/stocks/refresh',{symbol,provider,...(provider==='alpaca'?{start,end,timeframe}:{}),
    ...(optionContinuation?{option_continuation:optionContinuation}:{})},30000,signal),symbol);
   if(current(version,signal))setCompany(value);
  }catch(error){
   if(provider==='sec'&&current(version,signal)){
    try{const cached=admitCompany(await request<Workspace>('/stocks/company?symbol='+encodeURIComponent(symbol),undefined,10000,signal),symbol);if(current(version,signal))setCompany(cached)}
    catch{/* Preserve the original acquisition error. */}
   }
   throw error;
  }
 });
 const readFilingBatch=(next=false)=>void run(async(signal,version)=>{
  if(!symbol||!company)return;
  const value=admitCompany(await request<Workspace>('/stocks/sec-history',secHistoryRequest(symbol,next?company.fundamentals.historical_coverage:undefined),30000,signal),symbol);
  if(current(version,signal))setCompany(value);
 });
 const calculateOptions=()=>optionCalc.run(async signal=>{
  const numeric=(text:string)=>{
   if(!/^(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?$/.test(text.trim())||!Number.isFinite(Number(text)))
    throw Error('Enter finite decimal option parameters.');
   return Number(text);
  };
  const value=await request<OptionResult>('/stocks/options',{
   spot:numeric(spot),strike:numeric(strike),years:numeric(years),volatility:numeric(sigma),rate:0,dividend:0,right,
   ...(target.trim()?{target_price:numeric(target)}:{}),
  },10000,signal);
  if(value?.classification!=='THEORETICAL_SCENARIO'||!Number.isFinite(value.metrics?.price)||
     value.implied_volatility!==null&&!Number.isFinite(value.implied_volatility)||
     !Array.isArray(value.surface)||value.surface.length!==9||value.surface.some(row=>!Array.isArray(row)||row.length!==17||
      row.some(point=>!point||!Number.isFinite(point.strike)||!Number.isFinite(point.years)||!Number.isFinite(point.volatility)||
       point.theoretical_price!==null&&!Number.isFinite(point.theoretical_price))))
   throw Error('Invalid theoretical option result');
  return value;
 });
 const calculateResearch=()=>researchCalc.run(async signal=>{
  const inputs=returns.split(',').map(value=>value.trim());
  const report=await request<{classification:string;count:number}>('/stocks/research',{returns:inputs},10000,signal);
  if(report?.classification!=='USER_AUTHORED_RESEARCH_INPUT'||report.count!==inputs.length)
   throw Error('Research response disagrees with the authored inputs');
  return report;
 });
 const searchCompanies=()=>search.run(async signal=>{
  const response=await request<{results:Identity[]}>('/stocks/search?q='+encodeURIComponent(query),undefined,10000,signal);
  if(!Array.isArray(response?.results)||response.results.length>20||response.results.some(item=>!item||
     !/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(item.symbol)||typeof item.company_name!=='string'))
   throw Error('Invalid stock search response');
  return response.results;
 });
 const id=company?.instrument;
 const priceReceipt=company?.prices.source_records?.find(row=>row.component==='bars');
 return <div className="atlas-stock company-workbench" data-testid="stock-workspace">
 {busy&&!company&&<div role="status"><p>Resolving selected stock…</p><div className="atlas-skeleton" aria-hidden="true"><span/><span/><span/></div></div>}
 {error&&<p role="alert" className="error-banner">{error}</p>}
 {id&&<><div className="company-masthead"><Box title={`${id.symbol} · ${id.company_name}`}><div className="company-identity-row"><span className="atlas-company-identity">{id.exchange} · CIK {id.cik||'not verified'}<span className="atlas-badge">{company.classification.replaceAll('_',' ')}</span><span>Latest cached filing: {company.fundamentals.filings?.[0]?.filed||'Unavailable'} · received {company.fundamentals.received_at?new Date(company.fundamentals.received_at).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'}):'No response loaded'}</span></span><div className="company-primary-actions"><button disabled={busy||loading||!onMarketResearch} onClick={()=>onMarketResearch?.(id.symbol)}>Open Level 1 research</button><button disabled={busy} onClick={()=>setWatch(old=>old.includes(id.symbol)?old.filter(s=>s!==id.symbol):[...old,id.symbol].slice(-20))}>{watch.includes(id.symbol)?'Remove from watchlist':'Add to watchlist'}</button><button disabled={busy||loading} onClick={()=>void select(id.symbol)}>Load available data</button></div></div><details className="company-source-actions"><summary>Source &amp; acquisition controls</summary><div className="inline-controls"><button disabled={busy||loading||!company.capabilities.sec_refresh} onClick={()=>refresh('sec')}>Refresh SEC disclosures</button><button disabled={busy||loading||!company.configuration.sec?.ready} onClick={()=>void run(async(signal,version)=>{await request('/stocks/sec-directory',{},10000,signal);if(current(version,signal))await select(id.symbol)})}>Resolve official SEC identities</button><button disabled={busy||loading||!company.capabilities.sec_refresh} onClick={()=>readFilingBatch()}>Load bounded older filings</button>{company.fundamentals.historical_coverage?.next_shard_offset!=null&&<button disabled={busy||loading||!company.capabilities.sec_refresh} onClick={()=>readFilingBatch(true)}>Read next advertised filing batch</button>}{company.fundamentals.historical_coverage&&<p className="panel-note">Filing batch offset {company.fundamentals.historical_coverage.shard_offset} of {company.fundamentals.historical_coverage.advertised_shards} advertised shards. Current filings plus the selected bounded batch replace this view;financial facts and their receipt remain unchanged. Not complete XBRL or point-in-time history.</p>}<label>Bar interval<select aria-label="Equity bar interval" value={timeframe} onChange={e=>setTimeframe(e.target.value)}><option value="1Day">Daily</option><option value="1Hour">Hourly</option><option value="1Min">Minute</option></select></label><button disabled={busy||loading||!company.capabilities.iex_refresh} onClick={()=>refresh('alpaca')}>Refresh authorized IEX prices</button></div></details><p className="panel-note">Identity:{id.identity_source.replaceAll('_',' ')}. Source access and data availability are separate; unavailable actions remain disabled.</p></Box></div>
 {loading&&<p role="status">Loading authorized sources for {id.symbol}…accepted sections appear independently.</p>}
 <TabbedViews label="Stock research sections" className="company-research-tabs" tabs={tabs} active={tab} onChange={setTab}>
 {(tab==='Overview'||tab==='Financials')&&<details className="company-sec-status"><summary>SEC disclosures · {company.fundamentals.status.replaceAll('_',' ')}</summary><SECStatus configuration={company.configuration.sec} facts={company.fundamentals} refresh={company.sec_refresh}/></details>}
 {tab==='Overview'&&<div className="company-overview"><div className="company-reported-summary"><FinancialWorkspace overview history={company.fundamentals.financials?.history||{}} contract={contract?.instrument.symbol===id.symbol?contract:null} error={v2error}/></div><div className="company-quote-summary"><QuotePanel prices={company.prices}/></div><div className="company-observed-history"><OptionalBoundary><Suspense fallback={<p role="status">Loading 3D equity landscape…</p>}><ResearchLab key={id.symbol} focusSymbol={id.symbol} suppliedSource={equityBarResearch(id.symbol,company.prices.bars||[],company.prices.origin||'UNAVAILABLE')} sourceStatus={company.prices.origin||'UNAVAILABLE'}/></Suspense></OptionalBoundary><details className="company-history-tools"><summary>Historical prices &amp; research datasets</summary><Box title={company.prices.origin==='HISTORICAL_SYNTHETIC'?'Authored price-history fixture':company.prices.origin==='OBSERVED_OFFICIAL_RESPONSE'?'Observed price history':'Historical price inputs'}><LiveIEX symbol={id.symbol}/><HistoricalMarket key={id.symbol} symbols={[id.symbol]} authorized={company.capabilities.iex_refresh}/><HistoryArchive key={id.symbol} symbol={id.symbol}/><Candlesticks bars={company.prices.bars||[]} source={{symbol:id.symbol,...company.prices}}/>{company.prices.history_integrity&&<p className="panel-note" role="note">Validated historical boundary · {company.prices.history_integrity.state} · {company.prices.history_integrity.record_count} returned bars · {company.prices.history_integrity.page_count} page(s) · {company.prices.history_integrity.has_more?'More provider pages exist;not fetched':'No further page advertised;not proof of complete history'} · {company.prices.history_integrity.gap_candidate_count} interval gap candidate(s),not verified missing exchange observations. Session calendar and corporate-action completeness remain unverified.</p>}<p>{company.prices.reason||company.prices.scope}</p><Details value={company.prices} label="Price provenance,source clock,VWAP and latest IEX quote/trade"/><p>Returned close change: {company.prices.price_change?`${company.prices.price_change.absolute.numerator} / ${company.prices.price_change.absolute.denominator}`:'Unavailable'} · first-to-last returned close,not necessarily prior-session change.</p><p>Returned-interval VWAP: {company.prices.vwap?.value?`${company.prices.vwap.value.numerator} / ${company.prices.vwap.value.denominator}`:'Unavailable;requires accepted bars and supplied VWAP'}</p></Box></details></div></div>}
 {tab==='Financials'&&<><AcceptanceView key={id.symbol} symbol={id.symbol}/><FinancialWorkspace history={company.fundamentals.financials?.history||{}} contract={contract?.instrument.symbol===id.symbol?contract:null} error={v2error}/><Details value={company.fundamentals} label="Full normalized SEC response,revisions and source metadata"/></>}
 {tab==='Live Market'&&<LiveMarket/>}
 {tab==='Filings'&&<FilingExplorer key={id.symbol} symbol={id.symbol}/>}
 {tab==='Institutional'&&<InstitutionalReports key={id.symbol}/>}
 {tab==='Options'&&<><OptionChain key={id.symbol} market={company.options_market} busy={busy||loading} onPage={company.capabilities.options_quotes?revision=>refresh('options',revision):undefined}/><Box title="Theoretical European options laboratory"><p>All numeric defaults are user-editable model assumptions,not prices for {id.symbol}.</p><form className="inline-controls" onSubmit={e=>{e.preventDefault();void calculateOptions()}}>{[['Scenario spot',spot,setSpot],['Scenario strike',strike,setStrike],['Years to expiry',years,setYears],['Scenario volatility',sigma,setSigma],['Optional theoretical target price',target,setTarget]].map(([label,value,set])=><label key={String(label)}>{String(label)}<input aria-label={String(label)} value={String(value)} onChange={e=>(set as (v:string)=>void)(e.target.value)}/></label>)}<select aria-label="Option right" value={right} onChange={e=>setRight(e.target.value)}><option value="call">Call</option><option value="put">Put</option></select><button disabled={busy||optionCalc.busy}>Calculate theoretical options</button></form>{optionCalc.error&&<p role="alert">{optionCalc.error}</p>}{options&&<><p data-testid="option-price">{options.classification} · Price {researchNumber(options.metrics.price)} · IV {options.implied_volatility===null?'not requested':researchNumber(options.implied_volatility)}</p><p role="status">Priced auxiliary grid: {options.surface_coverage?.available??153} / {options.surface_coverage?.total??153}. Out-of-domain derived strikes retain their coordinates with an unavailable price;valid base metrics are preserved.</p><OptionalBoundary><Suspense fallback={<p role="status">Loading optional theoretical 3D view…</p>}><VolatilitySurface rows={options.surface}/></Suspense></OptionalBoundary><Details value={options} label="Model Greeks,grid and assumptions"/></>}</Box></>}
 {tab==='Quant & Risk'&&<><PortfolioLab/><ResearchDiagnostics key={id.symbol} symbol={id.symbol} returns={returns} source={priceReceipt}/><Box title="Accepted price-history research"><p>{company.classification} · exact descriptive analytics on returned raw bars only. Missing or too-short samples remain unavailable.</p><Details value={company.prices.descriptive_research||{status:'UNAVAILABLE',reason:'Load authorized historical prices first'}} label="Returned-bar changes,drawdown,variance and empirical risk"/></Box><Box title="Authored causal research laboratory"><p>Supply decimal returns. No company observations are implied. Fixed-parameter HMM/GARCH/Kalman,empirical VaR/ES and causal five-lag strategy with explicit cost;no fitted alpha or calibrated forecasts.</p><textarea aria-label="Authored decimal returns" value={returns} maxLength={3500} onChange={e=>setReturns(e.target.value)} style={{width:'100%',minHeight:80}}/><button disabled={busy||researchCalc.busy} onClick={()=>void calculateResearch()}>Analyze authored returns</button>{researchCalc.error&&<p role="alert">{researchCalc.error}</p>}{quant!==null&&<><ResearchSummary value={quant}/><Details value={quant} label="Research risk,signals,strategy and reproducible parameters"/></>}</Box></>}
 {tab==='News'&&<Box title="Public disclosure event timeline"><p>{company.fundamentals.reason||'SEC publication events only. Third-party news and sentiment are unavailable;no invented articles or scores.'}</p>{company.fundamentals.timeline?.map((r,i)=><p key={i}><a href={r.url} target="_blank" rel="noopener noreferrer">{r.event}</a> · publication {r.published_at||'unavailable'} · filed {r.filing_date} · SEC EDGAR</p>)}</Box>}
 </TabbedViews>
 <details className="atlas-provider-details"><summary>Provider setup and data availability · configuration is not validation</summary><div className="notice">Company disclosures, venue-limited prices and theoretical models remain separate. Missing observations are never replaced with invented values.</div><Box title="Source access controls"><div className="stock-provider-grid">{['sec','alpaca','options'].map(p=>{const c=company.configuration[p];return <div key={p}><h3>{p==='alpaca'?'Existing Alpaca account · IEX':p==='options'?'Alpaca indicative options':'SEC EDGAR'}</h3><b>{c?.ready?'Configured · source request still requires validation':'Setup required'}</b><p>{c?.last_error||c?.reason||'Authorized source loading available.'}</p><p className="panel-note">{c?.missing_configuration?.join(', ')}</p><p className="panel-note">{c?.action}</p></div>})}</div><p className="panel-note">Use GitHub Settings → Codespaces → Secrets for ALPACA_API_KEY_ID and ALPACA_API_SECRET_KEY;grant this repository access and restart the Codespace/server. Existing APCA_* aliases work too,but conflicting pairs are refused. ALPACA_PAPER_BASE_URL is never used for market-data requests. No second account or paid OPRA subscription is requested. Existing-account research access remains subject to current feed,use and cloud permissions. Review gates remain mandatory;no SIP,paid feed or trading endpoint is enabled.</p></Box>{tab==='Overview'&&company&&<CompanyCoverage symbol={company.instrument.symbol} revision={JSON.stringify([company.fundamentals.received_at,company.fundamentals.status,company.fundamentals.last_refresh_error,company.configuration.sec?.last_error])}/>}</details>
 </>}
 <details className="atlas-local-search"><summary>Company search, watchlist & recent research</summary><Box title="Stock search"><form onSubmit={e=>{e.preventDefault();void searchCompanies()}} className="inline-controls"><input aria-label="Stock ticker or company" value={query} maxLength={80} onChange={e=>setQuery(e.target.value)} placeholder="AAPL,NVIDIA,Tesla…"/><button disabled={busy||search.busy}>Search stocks</button></form>{search.error&&<p role="alert">{search.error}</p>}<div className="inline-controls">{results.map(r=><button key={r.symbol} disabled={busy} onClick={()=>void select(r.symbol)}>{r.symbol} · {r.company_name}</button>)}</div><p className="panel-note">Bounded market discovery;SEC issuer mapping and feed entitlement are separate. Recent:{recent.map(s=><button key={s} disabled={busy} onClick={()=>void select(s)}>{s}</button>)}</p><p>Watchlist:{watch.map(s=><button key={s} disabled={busy} onClick={()=>void select(s)}>{s}</button>)}</p></Box></details>
 </div>
}

export default memo(StockIntelligence);
