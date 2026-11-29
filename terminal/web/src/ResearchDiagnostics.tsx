import {useEffect,useState} from 'react';
import {request} from './api';
import {useScopedCalculation} from './useScopedCalculation';
import {decoded} from './response';
import {researchFraction,researchNumber} from './format';
type Risk={schema:string;symbol:string;data_state:string;source_sha256:string[];bar_source_received_at:string;normalized_history_sha256:string;risk:{status:string;reason?:string;observations?:number;horizon?:string;units?:string;normal_parametric_var?:number;historical_var?:{numerator:string;denominator:string};historical_expected_shortfall?:{numerator:string;denominator:string};limitations?:string[]}};
type Models={schema:string;hmm:{status:string;converged?:boolean;iterations?:number;log_likelihood?:number;warning?:string};garch:{status:string;next_variance?:number;convergence?:string;warning?:string};kalman:{method:string}};
type MissingFilter={schema:string;classification:string;status:'FILTERED'|'UNIDENTIFIABLE_TRAINING_PREFIX';
 training_count:number;following_count:number;missing_count:number;input_sha256:string;
 observed_log_likelihood:number|null;states:{probabilities:[number,number];observed:boolean}[]};
type ExactValue={numerator:string;denominator:string};
type Scenarios={schema:string;classification:string;exposure:ExactValue;currency:string;
 cases:{shock:ExactValue;linear_pnl:ExactValue}[];limitations:string[]};
type HeldOut={status?:string;dataset_sha256?:string;unused_suffix_observations?:number;splits?:{training:number[];validation:number[];test:number[]};test_log_likelihood?:Record<string,number>;folds?:{training_end:number;test_end:number;result:HeldOut}[]};
function EvaluationScores({value}:{value:Record<string,unknown>}){const x=value as HeldOut,rows=x.folds?.slice(0,4).map((f,i)=>({label:`Fold ${i+1}: training ends ${f.training_end},test ends ${f.test_end}`,score:f.result.test_log_likelihood}))||[{label:x.splits?`Train ${x.splits.training.join('–')};validate ${x.splits.validation.join('–')};test ${x.splits.test.join('–')}`:'No eligible scored split',score:x.test_log_likelihood}];const show=(v:unknown)=>researchNumber(v,'likelihood');return <><p>Held-out test scores,not trading accuracy. Higher total log likelihood is better only for the same observations;different-length samples are not directly comparable.</p><div className="atlas-table-scroll" tabIndex={0} aria-label="Held-out model likelihood scores"><table><caption>Training-only parameters;no predictive significance established</caption><thead><tr><th>Chronological window</th><th>HMM</th><th>Grid GARCH</th><th>Constant Gaussian baseline</th></tr></thead><tbody>{rows.map((r,i)=><tr key={i}><th scope="row">{r.label}</th><td>{show(r.score?.hmm)}</td><td>{show(r.score?.garch)}</td><td>{show(r.score?.constant_gaussian)}</td></tr>)}</tbody></table></div>{x.unused_suffix_observations!==undefined&&<p>Unscored suffix: {x.unused_suffix_observations} observations(bounded fold budget).</p>}<details><summary>Training identity,holdouts and complete evidence</summary><pre>{JSON.stringify(value,null,2)}</pre></details></>}
export function ResearchDiagnostics({symbol,returns,source}:{symbol:string;returns:string;source?:{sha256:string;received_at:string}}){
 const sourceHash=source?.sha256,receipt=source?.received_at;
 const riskKey=sourceHash&&receipt?JSON.stringify([symbol,sourceHash,receipt]):null;
 const [boundRisk,setBoundRisk]=useState<{key:string;data?:Risk;error?:string}|null>(null);
 const [walkForward,setWalkForward]=useState(false),[trainEnd,setTrainEnd]=useState('20'),[validationEnd,setValidationEnd]=useState('30');
 const [quantity,setQuantity]=useState('1'),[scenarioPrice,setScenarioPrice]=useState('100'),[shocks,setShocks]=useState('-0.1,0.1');
 const fit=useScopedCalculation<Models>(returns);
 const evaluation=useScopedCalculation<Record<string,unknown>>(JSON.stringify(walkForward?[returns,true]:[returns,trainEnd,validationEnd]));
 const optimization=useScopedCalculation<Record<string,unknown>>(returns);
 const stress=useScopedCalculation<Scenarios>(JSON.stringify([quantity,scenarioPrice,shocks]));
 const busy=fit.busy||evaluation.busy||optimization.busy;
 const models=fit.result,evaluationResult=evaluation.result,optimized=optimization.result,scenario=stress.result;
 const riskState=boundRisk?.key===riskKey?boundRisk:null;
 const risk=riskState?.data;
 useEffect(()=>{
  if(!riskKey||!sourceHash||!receipt)return;
  const c=new AbortController(),timer=setTimeout(()=>c.abort('timeout'),10000);
  let active=true;
  const query=new URLSearchParams({source_sha256:sourceHash,received_at:receipt});
  void fetch('/api/v2/companies/'+encodeURIComponent(symbol)+'/risk?'+query,{signal:c.signal}).then(async response=>{
   const result=await decoded(response,c.signal) as Risk;
   if(result.schema!=='gig.backend.risk.v2'||result.symbol!==symbol||!result.risk||typeof result.risk.status!=='string'||
      !/^[a-f0-9]{64}$/.test(result.normalized_history_sha256)||!Array.isArray(result.source_sha256)||
      result.source_sha256.length!==1||result.source_sha256[0]!==sourceHash||result.bar_source_received_at!==receipt){
    throw Error('Risk response disagrees with the selected price source');
   }
   if(active&&!c.signal.aborted)setBoundRisk({key:riskKey,data:result});
  }).catch(failure=>{
   if(active&&(!c.signal.aborted||c.signal.reason==='timeout')){
    setBoundRisk({key:riskKey,error:c.signal.aborted?'Cached risk request timed out':(failure as Error).message});
   }
  }).finally(()=>clearTimeout(timer));
  return()=>{active=false;clearTimeout(timer);c.abort()};
 },[riskKey,symbol,sourceHash,receipt]);
 const input=()=>returns.split(',').map(value=>value.trim());
 const fitModels=()=>fit.run(async signal=>{
  const result=await request<Models>('/stocks/models',{returns:input()},10000,signal);
  if(result?.schema!=='gig.models.v1'||!result.hmm||!result.garch||!result.kalman)throw Error('Invalid model contract');
  return result;
 });
 const evaluate=()=>evaluation.run(async signal=>{
  if(!walkForward&&(!/^\d{1,3}$/.test(trainEnd)||!/^\d{1,3}$/.test(validationEnd)))throw Error('Enter both chronological split indices.');
  const selection=walkForward?{walk_forward:true}:{train_end:Number(trainEnd),validation_end:Number(validationEnd)};
  const result=await request<Record<string,unknown>>('/stocks/evaluation',{returns:input(),...selection},10000,signal);
  if(result?.schema!=='gig.evaluation.v1')throw Error('Invalid evaluation contract');
  return result;
 });
 const optimize=()=>optimization.run(async signal=>{
  const result=await request<Record<string,unknown>>('/stocks/garch-optimization',{returns:input()},10000,signal);
  if(result?.schema!=='gig.garch.optimization.v1')throw Error('Invalid GARCH optimization contract');
  return result;
 });
 const calculateStress=()=>stress.run(async signal=>{
  const values=shocks.split(',').map(value=>value.trim());
  const result=await request<Scenarios>('/stocks/scenarios',{quantity,price:scenarioPrice,shocks:values},10000,signal);
  const rational=(value:ExactValue|null|undefined)=>!!value&&typeof value.numerator==='string'&&
   /^-?\d{1,120}$/.test(value.numerator)&&typeof value.denominator==='string'&&/^[1-9]\d{0,119}$/.test(value.denominator);
  if(result?.schema!=='gig.scenarios.v1'||result.classification!=='USER_ASSUMPTIONS_NOT_OBSERVED_POSITIONS'||
    !rational(result.exposure)||typeof result.currency!=='string'||!Array.isArray(result.cases)||result.cases.length!==values.length||
    result.cases.some(row=>!row||!rational(row.shock)||!rational(row.linear_pnl))||!Array.isArray(result.limitations)||
    result.limitations.some(value=>typeof value!=='string'))throw Error('Invalid stress scenario contract');
  return result;
 });
 const exact=(v?:{numerator:string;denominator:string})=>researchFraction(v,'return');
 return <section className="panel"><header className="panel-header"><h2>Risk & model diagnostics</h2><span className="atlas-badge">IN-SAMPLE RESEARCH · NOT FORECAST QUALIFICATION</span></header><div className="panel-content">
 <h3>Accepted cached observations · {symbol}</h3><p className="panel-note">Price-cache receipt: {receipt||'Unavailable'}. Cached observations are not a live feed.</p><p>{risk?.data_state??(riskKey&&!riskState?'Loading cached risk':'Risk unavailable')} {risk&&<>· {risk.risk.status} · {risk.risk.reason||risk.risk.horizon}</>}</p>
 {riskState?.error&&<p role="alert">{riskState.error}</p>}
 {risk?.risk.status==='DESCRIPTIVE_RETURNED_INTERVAL'&&<><p>{risk.risk.observations} returns · 95% confidence convention · {risk.risk.units}</p><dl><dt>Historical loss VaR · approximate summary</dt><dd>{exact(risk.risk.historical_var)}</dd><dt>Historical expected shortfall · approximate summary</dt><dd>{exact(risk.risk.historical_expected_shortfall)}</dd><dt>Gaussian loss VaR(approximate)</dt><dd>{researchNumber(risk.risk.normal_parametric_var,'return')}</dd></dl>{risk.risk.limitations?.map(v=><p key={v} className="panel-note">{v}</p>)}<details><summary>Risk source hashes and method</summary><pre>{JSON.stringify(risk,null,2)}</pre></details></>}
 <h3>Diagnostic fits to the authored returns below</h3><p>Uses the editable authored-return input in this workspace. These are not {symbol} observations. Full-sample fitting makes historical probabilities unsuitable as causal trading signals.</p><button disabled={busy} onClick={()=>void fitModels()}>Fit diagnostic models</button>
 {fit.busy&&<p role="status">Fitting diagnostic models…</p>}{fit.error&&<p role="alert">{fit.error}</p>}
 {models&&<div className="atlas-financial-grid" data-testid="model-diagnostics"><article><h3>Two-state Gaussian HMM</h3><p>{models.hmm.status} · iterations {models.hmm.iterations??'unavailable'} · converged {String(models.hmm.converged??false)}</p><p>Log likelihood {researchNumber(models.hmm.log_likelihood,'likelihood')}</p><p>{models.hmm.warning}</p></article><article><h3>Bounded-grid GARCH</h3><p>{models.garch.status} · next conditional variance {researchNumber(models.garch.next_variance,'variance')}</p><p>{models.garch.convergence}</p><p>{models.garch.warning}</p></article><article><h3>Kalman local-level filter</h3><p>{models.kalman.method}</p></article><details><summary>Exact configuration and fit diagnostics</summary><pre>{JSON.stringify(models,null,2)}</pre></details></div>}
 <MissingObservationFilter training={returns}/>
 <details><summary>Chronological held-out likelihood evaluation</summary>
  <p>Fits training only. Validation and test update filtering and variance state. Supplied index order is not independently verified point-in-time data.</p>
  <label><input type="checkbox" checked={walkForward} onChange={e=>setWalkForward(e.target.checked)}/> Expanding-window walk-forward, up to four folds</label>
  {walkForward&&<p className="panel-note">20 initial training, 5 validation and 5 test observations.</p>}
  <div className="inline-controls">
   <label>Training split index (exclusive)<input aria-label="Training split index" disabled={walkForward} value={trainEnd} maxLength={3} inputMode="numeric" onChange={e=>setTrainEnd(e.target.value)}/></label>
   <label>Validation split index (exclusive)<input aria-label="Validation split index" disabled={walkForward} value={validationEnd} maxLength={3} inputMode="numeric" onChange={e=>setValidationEnd(e.target.value)}/></label>
   <button disabled={busy} onClick={()=>void evaluate()}>Evaluate chronological holdouts</button>
  </div>
  {evaluation.busy&&<p role="status">Evaluating chronological holdouts…</p>}{evaluation.error&&<p role="alert">{evaluation.error}</p>}
  {evaluationResult&&<div data-testid="evaluation-result"><p>{String(evaluationResult.status)}</p><EvaluationScores value={evaluationResult}/></div>}
 </details>
 <details><summary>Constrained conditional GARCH search</summary>
  <p>Deterministic search on authored returns with fixed sample mean and initial variance.</p>
  <button disabled={busy} onClick={()=>void optimize()}>Optimize conditional GARCH likelihood</button>
  {optimization.busy&&<p role="status">Searching the bounded parameter space…</p>}{optimization.error&&<p role="alert">{optimization.error}</p>}
  {optimized&&<div data-testid="garch-optimized"><p>{String(optimized.status)} · converged {String(optimized.converged??false)}</p>
   <p>Conditional log likelihood {researchNumber(optimized.log_likelihood,'likelihood')}</p>
   <details><summary>Search diagnostics and training receipt</summary><pre>{JSON.stringify(optimized,null,2)}</pre></details>
  </div>}
 </details>
 <details><summary>Authored single-asset stress scenarios</summary>
  <form className="inline-controls" onSubmit={e=>{e.preventDefault();void calculateStress()}}>
   <label>Scenario quantity<input value={quantity} maxLength={25} onChange={e=>setQuantity(e.target.value)}/></label>
   <label>Scenario price<input value={scenarioPrice} maxLength={25} onChange={e=>setScenarioPrice(e.target.value)}/></label>
   <label>Fractional price shocks<input value={shocks} maxLength={300} onChange={e=>setShocks(e.target.value)}/></label>
   <button disabled={stress.busy}>Calculate linear scenarios</button>
  </form>
  {stress.busy&&<p role="status">Calculating linear scenarios…</p>}{stress.error&&<p role="alert">{stress.error}</p>}
  {scenario&&<>
   <p>Exposure {researchFraction(scenario.exposure)} · {scenario.currency}</p>
   <table><caption>Linear profit and loss using your assumptions</caption>
    <thead><tr><th scope="col">Fractional price shock</th><th scope="col">Profit or loss</th></tr></thead>
    <tbody>{scenario.cases.map((row,i)=><tr key={i}><th scope="row">{researchFraction(row.shock,'return')}</th><td>{researchFraction(row.linear_pnl)}</td></tr>)}</tbody>
   </table>
   {scenario.limitations.map(value=><p className="panel-note" key={value}>{value}</p>)}
   <details><summary>Exact scenario output</summary><pre>{JSON.stringify(scenario,null,2)}</pre></details>
  </>}
 </details>
 </div></section>;
}

function MissingObservationFilter({training}:{training:string}){
 const [following,setFollowing]=useState('');
 const {result,busy,error,run}=useScopedCalculation<MissingFilter>(JSON.stringify([training,following]));
 const filter=()=>run(async signal=>{
  const prefix=training.split(',').map(value=>value.trim());
  const continuation=following.split(',').map(value=>value.trim()).map(value=>value==='NA'?null:value);
  if(continuation.some(value=>value==='')||continuation.length>256)
   throw Error('Supply up to 256 comma-separated decimal returns or NA for a missing observation.');
  const missing=continuation.filter(value=>value===null).length;
  const bytes=new TextEncoder().encode(JSON.stringify({following:continuation,training:prefix}));
  const hash=await crypto.subtle.digest('SHA-256',bytes);
  const expected=Array.from(new Uint8Array(hash),value=>value.toString(16).padStart(2,'0')).join('');
  if(signal.aborted)throw Error('Filter request cancelled');
  const data=await request<MissingFilter>('/stocks/models',{returns:prefix,filter_returns:continuation},10000,signal);
  if(!data||data.schema!=='gig.models.missing_hmm.v1'||data.classification!=='USER_AUTHORED_RESEARCH_INPUT'||
     data.training_count!==prefix.length||data.following_count!==continuation.length||data.missing_count!==missing||
     data.input_sha256!==expected||!Array.isArray(data.states))throw Error('Model filter source binding failed');
  if(data.status==='FILTERED'){
   if(!Number.isFinite(data.observed_log_likelihood)||data.states.length!==continuation.length||
      data.states.some((row,i)=>!row||row.observed!==(continuation[i]!==null)||!Array.isArray(row.probabilities)||
       row.probabilities.length!==2||row.probabilities.some(value=>typeof value!=='number'||!Number.isFinite(value)||value<0||value>1)||
       Math.abs(row.probabilities[0]+row.probabilities[1]-1)>1e-12))throw Error('Invalid filtered state probabilities');
  }else if(data.status!=='UNIDENTIFIABLE_TRAINING_PREFIX'||data.states.length||data.observed_log_likelihood!==null){
   throw Error('Invalid model filter status');
  }
  return data;
 });
 return <details><summary>Filter a following sequence with missing observations</summary>
  <p>Fit the two-state model on the authored return input. Then supply a separate, ordered continuation. Each NA advances the state without a return observation.</p>
  <form onSubmit={event=>{event.preventDefault();void filter()}}>
   <label>Following fractional returns<textarea value={following} maxLength={3000} onChange={event=>setFollowing(event.target.value)}/></label>
   <button disabled={busy||!following.trim()}>Filter following returns</button>
  </form>
  {busy&&<p role="status">Fitting training data and filtering the supplied continuation…</p>}
  {error&&<p role="alert">{error}</p>}
  {result&&<div>
   <p role="status">{result.status==='FILTERED'?`${result.following_count} following steps · ${result.missing_count} missing observations`:'Training data did not identify two states.'}</p>
   <p>Continuation log likelihood {researchNumber(result.observed_log_likelihood,'likelihood')} · input <code>{result.input_sha256}</code></p>
   {!!result.states.length&&<div className="atlas-table-scroll" role="region" tabIndex={0} aria-label="Following model state probabilities">
    <table><caption>Approximate probabilities from the fixed training fit</caption>
     <thead><tr><th scope="col">Step</th><th scope="col">Return supplied</th><th scope="col">State 1</th><th scope="col">State 2</th></tr></thead>
     <tbody>{result.states.map((row,i)=><tr key={i}><th scope="row">{i+1}</th>
      <td>{row.observed?'Yes':'Missing'}</td>
      <td>{researchNumber(row.probabilities[0])}</td><td>{researchNumber(row.probabilities[1])}</td>
     </tr>)}</tbody>
    </table>
   </div>}
  </div>}
 </details>;
}
