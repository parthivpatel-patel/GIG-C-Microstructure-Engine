import {useEffect,useState} from 'react';import {request} from './api';
import {useScopedCalculation} from './useScopedCalculation';
import {researchFraction,researchNumber} from './format';
import type {Fraction} from './contracts';
type Revision={revision:string;symbol:string;timeframe:string};
type Result={schema:string;classification:string;aligned_intervals:number;source_revisions:Record<string,string>;excluded_intervals:Record<string,number>;analysis:{historical_var:Fraction|null;historical_es:Fraction|null;gaussian_es:number;maximum_drawdown?:Fraction|null};limitations:string[]};
export function DatasetLab({rows}:{rows:Revision[]}){
 const [pinned,setSelected]=useState<string[]>([]),[weights,setWeights]=useState<Record<string,string>>({});
 const retained=new Set(rows.map(row=>row.revision));
 const selected=pinned.filter(revision=>retained.has(revision));
 const key=JSON.stringify(selected.map(revision=>[revision,weights[revision]??'']));
 const {result,error,busy,run}=useScopedCalculation<Result>(key);
 useEffect(()=>{
  const allowed=new Set(rows.map(row=>row.revision));
  setSelected(previous=>previous.every(revision=>allowed.has(revision))?previous:previous.filter(revision=>allowed.has(revision)));
 },[rows]);

 const calculate=()=>run(async signal=>{
  const revisions=Object.fromEntries(selected.map((revision,i)=>['ASSET_'+(i+1),revision]));
  const amounts=Object.fromEntries(selected.map((revision,i)=>['ASSET_'+(i+1),weights[revision]??'']));
  const result=await request<Result>('/stocks/dataset-analysis',{revisions,weights:amounts},10000,signal);
  if(result.schema!=='gig.dataset.analysis.v1'||!['SIMULATED','HISTORICAL'].includes(result.classification)||
     !result.analysis||!result.source_revisions||Object.keys(result.source_revisions).length!==selected.length||
     Object.entries(revisions).some(([alias,revision])=>result.source_revisions[alias]!==revision))
   throw Error('Invalid dataset analysis');
  return result;
 });
 function download(){if(!result||result.classification!=='SIMULATED')return;const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='gig-authored-dataset-research.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
 return <details><summary>Analyze selected immutable datasets</summary><p>Select1–4 revisions and explicitly enter net1 weights. Matches interval start AND end;20–64 shared intervals required. No calendar filling,price rounding or inferred holdings.</p>{rows.length===0&&<p>No retained datasets. Save an accepted snapshot or explicitly ingest an authorized interval first.</p>}{rows.map(r=><div className="inline-controls" key={r.revision}><label><input type="checkbox" aria-label={'Select dataset '+r.revision.slice(0,8)} checked={selected.includes(r.revision)} disabled={!selected.includes(r.revision)&&selected.length>=4} onChange={e=>setSelected(v=>e.target.checked?[...v,r.revision]:v.filter(x=>x!==r.revision))}/>{r.symbol} · {r.timeframe} · {r.revision.slice(0,8)}</label>{selected.includes(r.revision)&&<label>Explicit weight<input aria-label={'Dataset weight '+r.revision.slice(0,8)} value={weights[r.revision]||''} maxLength={20} onChange={e=>setWeights(v=>({...v,[r.revision]:e.target.value}))}/></label>}</div>)}<button disabled={busy||!selected.length} onClick={()=>void calculate()}>Analyze pinned dataset intervals</button>{busy&&<p role="status">Analyzing retained dataset intervals…</p>}{error&&<p role="alert">{error}</p>}{result&&<section data-testid="dataset-analysis"><h3>{result.classification} · {result.aligned_intervals} exact shared intervals</h3><dl><dt>Historical loss VaR</dt><dd>{researchFraction(result.analysis.historical_var,'return')}</dd><dt>Historical expected shortfall</dt><dd>{researchFraction(result.analysis.historical_es,'return')}</dd>
 <dt>Gaussian expected shortfall</dt><dd>{researchNumber(result.analysis.gaussian_es,'return')}</dd>
 <dt>Maximum drawdown</dt><dd>{researchFraction(result.analysis.maximum_drawdown,'return')}</dd></dl>{result.limitations.map(x=><p key={x}>{x}</p>)}{result.classification==='SIMULATED'?<button onClick={download}>Export authored derived research</button>:<p>Observed-data export disabled pending separate redistribution review.</p>}<details><summary>Revision identities,exclusions and calculation receipt</summary><pre>{JSON.stringify(result,null,2)}</pre></details></section>}</details>
}
