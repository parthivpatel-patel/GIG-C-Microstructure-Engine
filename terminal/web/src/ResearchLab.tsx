import {lazy,Suspense,useCallback,useMemo,useState,useEffect} from 'react';
import type {TerminalState} from './contracts';
import type {Observation} from './LiveMarket';
import {MODELS,buildResearchPlot,compatibleModels,nativeResearch,syntheticResearch,levelOneResearch} from './research3d';
import type {ResearchModel,ResearchSource} from './research3d';
import {OptionalBoundary} from './OptionalBoundary';
import './research3d.css';
import {authoredResearchBundle} from './researchExport';
const Scene=lazy(()=>import('./ResearchScene'));
const authored=syntheticResearch();
const empty:ResearchSource={id:'none',origin:'UNAVAILABLE',provider:'unavailable',coverage:'No input',symbols:[],books:[],events:[],quotes:[],notes:[]};
const emptyPlot=buildResearchPlot(empty,'height','',0);
const modelSubtitles:Record<ResearchModel,string>={
 height:'Displayed depth · discrete occupied levels',
 canyon:'Cumulative depth from midpoint',
 events:'Explicit order events',
 vwap:'Cumulative execution VWAP',
 flow:'Declared execution flow & VPIN',
 wheel:'Radial depth by level rank',
 dome:'Trailing log-return variation',
 ribbon:'Best bid / ask spread ribbon',
 quote_liquidity:'Level 1 best-quote size evolution',
 equity_trades:'Price & trade / bar volume landscape',
 price_return:'Price trajectory & step log-returns',
 realized_vol:'Realized volatility across sampling horizons',
};
export default function ResearchLab({history=[],rows,symbols=[],focusSymbol,suppliedSource,sourceStatus='Retained source',defaultOpen=false}:{history?:TerminalState[];rows?:Observation[];symbols?:string[];focusSymbol?:string;suppliedSource?:ResearchSource;sourceStatus?:string;defaultOpen?:boolean}){
 const [orbitPaused,setOrbitPaused]=useState(false);
 const [open,setOpen]=useState(defaultOpen),[sourceId,setSource]=useState(suppliedSource?'historical-bars':rows?'iex-retained':'native-retained'),[model,setModel]=useState<ResearchModel>(suppliedSource?(suppliedSource.bars?.length?'price_return':suppliedSource.barDerived?'dome':'ribbon'):rows?'ribbon':'height'),[selection,setSelection]=useState(''),[cursor,setCursor]=useState<number|null>(null),[depth,setDepth]=useState(6),[side,setSide]=useState<'both'|'bid'|'ask'>('both'),[voxels,setVoxels]=useState(true),[failed,setFailed]=useState(false),[twoD,setTwoD]=useState(false),[page,setPage]=useState(0),[frozen,setFrozen]=useState<ResearchSource|null>(null);
 useEffect(()=>{if(focusSymbol){setSelection(focusSymbol);setFrozen(null);setCursor(null);setPage(0)}},[focusSymbol]);
 const source=useMemo(()=>!open?empty:sourceId==='authored-research-v1'?authored:suppliedSource||(rows?levelOneResearch(rows,symbols):nativeResearch(history)),[open,sourceId,rows,symbols,history,suppliedSource]);
 const displayed=frozen||source,symbol=selection&&(displayed.symbols.includes(selection)||selection===focusSymbol)?selection:displayed.symbols[0]||'',positions=[...displayed.books,...displayed.events,...displayed.quotes,...(displayed.trades||[]),...(displayed.bars||[]),...(displayed.barDerived||[])].filter(r=>r.symbol===symbol).map(r=>r.ordinal),last=Math.max(0,...positions),first=positions.length?Math.min(...positions):0,end=cursor===null?last:Math.max(first,Math.min(last,cursor));
 const eligible=useMemo(()=>open?compatibleModels(displayed,symbol):[],[open,displayed,symbol]);
 const plot=useMemo(()=>open?buildResearchPlot(displayed,model,symbol,end,depth,side):emptyPlot,[open,displayed,model,symbol,end,depth,side]);
 const onFailure=useCallback(()=>setFailed(true),[]);
 const [exportError,setExportError]=useState('');
 const exportAuthored=async()=>{try{const bundle=authoredResearchBundle(displayed,model,symbol,end,depth,side),text=JSON.stringify(bundle),digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text)))).map(b=>b.toString(16).padStart(2,'0')).join(''),url=URL.createObjectURL(new Blob([JSON.stringify({payload:bundle,payload_sha256:digest},null,2)],{type:'application/json'})),a=document.createElement('a');a.href=url;a.download='gig-authored-research.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),0);setExportError('')}catch(e){setExportError((e as Error).message)}};
 const clear=()=>{setCursor(null);setPage(0)};
 return <section className="panel advanced-research" aria-label="3D quantitative laboratory"><header className="panel-header"><h2>3D Quantitative Laboratory</h2><button aria-expanded={open} onClick={()=>setOpen(!open)}>{open?'Collapse 3D':'Open 3D Lab'}</button></header>{open&&<div className="panel-content">
 <div className="research-lab-controls"><label>Source<select aria-label="Research source" value={sourceId} onChange={e=>{setSource(e.target.value);setFrozen(null);setSelection('');clear()}}><option value={suppliedSource?'historical-bars':rows?'iex-retained':'native-retained'}>{suppliedSource?'Historical bars / quotes':rows?'IEX Level 1 quotes & trades':'Native book history'}</option><option value="authored-research-v1">Authored fixture v1</option></select></label><label>Model<select aria-label="Research model" value={model} onChange={e=>{setModel(e.target.value as ResearchModel);setPage(0)}}>{MODELS.map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label><label>Symbol<select aria-label="Research symbol" value={symbol} disabled={!displayed.symbols.length} onChange={e=>{setSelection(e.target.value);clear()}}>{symbol&&!displayed.symbols.includes(symbol)&&<option value={symbol}>{symbol} (no input)</option>}{displayed.symbols.map(s=><option key={s}>{s}</option>)}</select></label>{['height','canyon','wheel'].includes(model)&&<label>Depth<select aria-label="Depth levels" value={depth} onChange={e=>{setDepth(Number(e.target.value));setPage(0)}}>{[3,6,12].map(v=><option key={v}>{v}</option>)}</select></label>}{['height','canyon','wheel','events'].includes(model)&&<label>Side<select aria-label="Book / event side" value={side} onChange={e=>{setSide(e.target.value as typeof side);setPage(0)}}><option value="both">Both</option><option value="bid">Bids</option><option value="ask">Asks</option></select></label>}{model==='events'&&<label>Glyph<select aria-label="Event glyph" value={voxels?'voxel':'point'} onChange={e=>setVoxels(e.target.value==='voxel')}><option value="voxel">Voxels</option><option value="point">Points</option></select></label>}</div>
 <div className="research-source-card" data-testid="advanced-provenance"><strong>{displayed.origin} · {symbol||'NO SYMBOL'}</strong><span>{displayed.provider} · {displayed.id==='authored-research-v1'?'Authored fixture':sourceStatus}</span><span>Capture {end} ({positions.length} retained) · {frozen?'Paused':cursor===null?'Following latest':'Historical slice'}</span></div>
 <div className="research-model-header"><h3>{MODELS.find(m=>m[0]===model)?.[1]}</h3><p>{modelSubtitles[model]}</p></div>
 <div className="research-time-controls"><button onClick={()=>{setFrozen(frozen?null:source);setCursor(null)}}>{frozen?'Resume input':'Pause input'}</button><button disabled={end<=first} onClick={()=>{setCursor(Math.max(first,end-1));setPage(0)}}>Prev</button><label>Timeline<input aria-label="Research time navigation" type="range" min={first} max={Math.max(first,last)} value={end} onChange={e=>{setCursor(Number(e.target.value));setPage(0)}}/></label><button disabled={end>=last} onClick={()=>{setCursor(Math.min(last,end+1));setPage(0)}}>Next</button><button onClick={clear}>Follow latest</button><button aria-pressed={twoD||failed} onClick={()=>{if(failed){setFailed(false);setTwoD(false)}else setTwoD(!twoD)}}>{failed?'Retry WebGL':twoD?'3D View':'2D View'}</button>{displayed.id==='authored-research-v1'&&<button onClick={()=>void exportAuthored()}>Export fixture JSON</button>}</div>{exportError&&<p role="alert">{exportError}</p>}
 {plot.marks.length===0&&<div className="notice" role="status"><p>No eligible observations for <b>{MODELS.find(m=>m[0]===model)?.[1]}</b> in {symbol||'selected source'}.</p>{eligible.length>0&&<div className="inline-controls"><span>Compatible models:</span>{eligible.map(id=><button key={id} onClick={()=>{setModel(id);setPage(0)}}>{MODELS.find(m=>m[0]===id)?.[1]}</button>)}</div>}</div>}
 {!twoD&&!failed?<OptionalBoundary fallback={<Research2D plot={plot}/>}><Suspense fallback={<p role="status">Loading 3D renderer…</p>}><Scene plot={plot} voxels={model==='events'&&voxels} onFailure={onFailure} orbitPaused={orbitPaused} onOrbitToggle={()=>setOrbitPaused(value=>!value)}/></Suspense></OptionalBoundary>:<><p role="status">{failed?'WebGL unavailable; displaying 2D projection. ':''}</p><Research2D plot={plot}/></>}
 <div className="research-axis-legend" aria-label="Research axes">{plot.axes.map((a,i)=><span key={i}><b>{['X','Y','Z'][i]}</b> {a}</span>)}</div>
 <div className="research-summaries">{plot.summary.map((s,i)=><span key={i}>{s}</span>)}</div>
 <details><summary>Methodology &amp; provenance</summary>{plot.notes.map((n,i)=><p key={i}>{n}</p>)}<p>Color legend: teal = bid / positive return · coral = ask / negative return · cyan = price / volume · violet = derived volatility / VWAP. Camera rotation never modifies underlying market data.</p></details>
 <details><summary>Exact sample table ({plot.marks.length})</summary><div className="atlas-table-scroll" tabIndex={0}><table><caption>{MODELS.find(m=>m[0]===model)?.[1]}</caption><thead><tr><th>Capture</th><th>Value</th><th>Inspection</th></tr></thead><tbody>{plot.marks.slice(Math.min(page,Math.max(0,Math.ceil(plot.marks.length/24)-1))*24,Math.min(page,Math.max(0,Math.ceil(plot.marks.length/24)-1))*24+24).map((m,i)=><tr key={i}><td>{m.ordinal}</td><td>{Number.isFinite(m.value)?m.value.toPrecision(7):'—'}</td><td>{m.label}</td></tr>)}</tbody></table></div><div className="inline-controls"><button disabled={page===0} onClick={()=>setPage(n=>n-1)}>Prev page</button><button disabled={(page+1)*24>=plot.marks.length} onClick={()=>setPage(n=>n+1)}>Next page</button></div></details>
 </div>}</section>;
}
function Research2D({plot}:{plot:ReturnType<typeof buildResearchPlot>}){return <figure className="research-2d"><svg viewBox="0 0 720 280" role="img" aria-label="2D projection of X and Y axes">{plot.marks.length>0&&<path d="M30 20V250H700" fill="none" stroke="currentColor" strokeOpacity="0.4"/>}{plot.marks.map((m,i)=><circle key={i} cx={40+(m.x+8)/16*640} cy={245-m.y/6*210} r={2.8} fill={m.color}><title>{m.label}</title></circle>)}</svg></figure>}
