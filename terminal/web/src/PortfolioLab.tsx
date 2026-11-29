import {useState} from 'react';import {request} from './api';import {researchFraction,researchNumber} from './format';
import {useScopedCalculation} from './useScopedCalculation';
type Row={name:string;weight:string;returns:string};type F={numerator:string;denominator:string};type Result={schema:string;assets:string[];dataset_sha256:string;observations:number;historical_var:F;historical_es:F;gaussian_es:number;sample_covariance:F[][];correlation_approximate:(number|null)[][];limitations:string[]};
const initial:Row[]=[{name:'ASSET_A',weight:'0.6',returns:Array.from({length:20},(_,i)=>i%2?'-0.02':'0.01').join(',')},{name:'ASSET_B',weight:'0.4',returns:Array.from({length:20},(_,i)=>i%2?'0.015':'-0.005').join(',')}];
export function PortfolioLab(){
 const [rows,setRows]=useState(initial);
 const {result,error,busy,run}=useScopedCalculation<Result>(JSON.stringify(rows));

 function update(i:number,field:keyof Row,value:string){
  setRows(old=>old.map((r,j)=>i===j?{...r,[field]:value}:r));
 }
 function addAsset(){
  setRows(old=>{
   const name=['ASSET_A','ASSET_B','ASSET_C','ASSET_D'].find(name=>!old.some(row=>row.name===name));
   return old.length>=4||!name?old:[...old,{name,weight:'0',returns:Array(20).fill('0').join(',')}];
  });
 }
 const calculate=()=>run(async signal=>{
  if(new Set(rows.map(r=>r.name)).size!==rows.length)throw Error('Asset aliases must be unique');
  const body={assets:Object.fromEntries(rows.map(r=>[r.name,r.returns.split(',').map(x=>x.trim())])),
   weights:Object.fromEntries(rows.map(r=>[r.name,r.weight])),horizon:'one authored aligned interval'};
  if(new TextEncoder().encode(JSON.stringify(body)).length>4096)throw Error('Input exceeds the 4096-byte transport budget. Reduce observations or assets.');
  const result=await request<Result>('/stocks/portfolio',body,10000,signal);
  if(result.schema!=='gig.portfolio.v1'||!Array.isArray(result.assets)||
     result.assets.length!==rows.length||new Set(result.assets).size!==rows.length||
     rows.some(row=>!result.assets.includes(row.name)))throw Error('Invalid portfolio contract');
  return result;
 });
 return <details className="panel"><summary className="panel-header">Explicit portfolio risk laboratory</summary><div className="panel-content"><h2>Caller-supplied weights · no inferred holdings</h2><p>Defaults are authored fixtures,not selected-company observations. Arrays are assumed aligned by their shared index;no calendar or point-in-time authority is inferred. Weights must sum exactly1,gross exposure≤3.</p>{rows.map((r,i)=><fieldset key={i}><legend>Authored asset {i+1}</legend><div className="inline-controls"><label>Asset alias<input aria-label={`Portfolio alias ${i+1}`} value={r.name} maxLength={8} onChange={e=>update(i,'name',e.target.value)}/></label><label>Equity weight<input aria-label={`Portfolio weight ${i+1}`} value={r.weight} maxLength={20} onChange={e=>update(i,'weight',e.target.value)}/></label>{rows.length>1&&<button onClick={()=>setRows(old=>old.filter((_,j)=>i!==j))}>Remove asset {i+1}</button>}</div><label>Aligned fractional returns<textarea aria-label={`Portfolio returns ${i+1}`} maxLength={1500} value={r.returns} onChange={e=>update(i,'returns',e.target.value)} style={{width:'100%',minHeight:80}}/></label></fieldset>)}<div className="inline-controls"><button disabled={rows.length>=4} onClick={addAsset}>Add authored asset</button><button disabled={busy} onClick={()=>void calculate()}>Calculate portfolio risk</button></div>{busy&&<p role="status">Calculating authored portfolio risk…</p>}{error&&<p role="alert">{error}</p>}{result&&<div data-testid="portfolio-result"><p>USER-SUPPLIED RESEARCH · {result.observations} aligned intervals · confidence95% · fractional equity return</p><div className="atlas-financial-grid"><article><h3>Historical loss VaR</h3><strong>{researchFraction(result.historical_var,'return')}</strong></article><article><h3>Historical expected shortfall</h3><strong>{researchFraction(result.historical_es,'return')}</strong></article><article><h3>Gaussian expected shortfall</h3><strong>{researchNumber(result.gaussian_es,'return')}</strong></article></div><p>Dataset <code>{result.dataset_sha256}</code></p><div className="atlas-table-scroll" tabIndex={0} role="region" aria-label="Portfolio covariance matrix"><table><caption>Sample covariance(n−1) · approximate return²;exact ratios in details · not a forecast</caption><thead><tr><th scope="col">Asset</th>{result.assets.map(n=><th scope="col" key={n}>{n}</th>)}</tr></thead><tbody>{result.assets.map((n,i)=><tr key={n}><th scope="row">{n}</th>{result.sample_covariance[i].map((v,j)=><td key={j}>{researchFraction(v,'variance')}</td>)}</tr>)}</tbody></table></div>{result.limitations.map(v=><p className="panel-note" key={v}>{v}</p>)}<details><summary>Portfolio formulas,exposures and exact evidence</summary><pre>{JSON.stringify(result,null,2)}</pre></details></div>}</div></details>;
}
