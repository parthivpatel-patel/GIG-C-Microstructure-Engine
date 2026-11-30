import {useEffect,useRef,useState} from 'react';
import {readSecFilingReadiness,requestV2} from './api';
import {readOfflineJson} from './offlineJson';

const accessionPattern=/^[0-9]{10}-[0-9]{2}-[0-9]{6}$/;
const targetPattern=/^[A-Za-z_][A-Za-z0-9_.-]{0,127}$/;
const hashPattern=/^[a-f0-9]{64}$/;
type Candidate={accession:string;filed:string;form:string;accepted_at:string|null;shard?:string};
type Schedule={rows:Candidate[];truncated:boolean};
function validDate(value:unknown):value is string{
 return typeof value==='string'&&/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(value)&&
  Number(value.slice(0,4))>0&&Number.isFinite(Date.parse(value))&&new Date(value).toISOString().startsWith(value);
}
function admittedSchedule(raw:unknown,cik:string,start:string,end:string):Schedule{
 const value=raw as {schema?:string;issuer_cik?:string;start?:string;end?:string;complete_history?:boolean;truncated?:boolean;
  entries?:{filing:Candidate;metadata_sources:{url:string;sha256:string}[]}[]};
 if(!value||value.schema!=='gig.sec.filing_schedule.v1'||value.issuer_cik!==cik||value.start!==start||value.end!==end||
  value.complete_history!==false||typeof value.truncated!=='boolean'||!Array.isArray(value.entries)||value.entries.length>8){
  throw Error('Invalid filing schedule');
 }
 const seen=new Set<string>(),recent='https://data.sec.gov/submissions/CIK'+cik+'.json';
 const historical=new RegExp('^https://data[.]sec[.]gov/submissions/(CIK'+cik+'-submissions-[0-9]{3}[.]json)$');
 const rows=value.entries.map(entry=>{
  const f=entry?.filing,sources=entry?.metadata_sources;
  if(!f||!accessionPattern.test(f.accession)||seen.has(f.accession)||!validDate(f.filed)||
     f.filed<start||f.filed>end||!['10-K','10-Q','10-K/A','10-Q/A'].includes(f.form)||
     f.accepted_at!==null&&(typeof f.accepted_at!=='string'||f.accepted_at.length>40)||
     !Array.isArray(sources)||!sources.length||sources.length>5||
     sources.some(s=>!s||typeof s.url!=='string'||!hashPattern.test(s.sha256)||s.url!==recent&&!historical.test(s.url))){
   throw Error('Invalid filing schedule entry');
  }
  seen.add(f.accession);
  const shard=sources.some(s=>s.url===recent)?undefined:historical.exec(sources[0].url)?.[1];
  return {accession:f.accession,form:f.form,filed:f.filed,accepted_at:f.accepted_at,shard};
 });
 return {rows,truncated:value.truncated};
}

export function FilingAcquisition({symbol,cik,onInstalled}:{symbol:string;cik:string|null;onInstalled?:(collection:string)=>void}){
 const [ready,setReady]=useState(false),[start,setStart]=useState(''),[end,setEnd]=useState('');
 const [schedule,setSchedule]=useState<Schedule|null>(null),[accession,setAccession]=useState('');
 const [amends,setAmends]=useState(''),[manifest,setManifest]=useState<File|null>(null);
 const [selectTarget,setSelectTarget]=useState(false),[targetName,setTargetName]=useState('');
 const [imports,setImports]=useState<File|null>(null);
 const [transform,setTransform]=useState(''),[numericBounds,setNumericBounds]=useState(false),[busy,setBusy]=useState(false);
 const [error,setError]=useState(''),[receipt,setReceipt]=useState('');
 const [retention,setRetention]=useState(false),[revision,setRevision]=useState('');
 const active=useRef<AbortController|null>(null);
 useEffect(()=>{
  if(!cik)return;
  const controller=new AbortController();
  void readSecFilingReadiness(symbol,controller.signal).then(raw=>{
   const value=raw as {schema:string;symbol:string;cik:string;ready:boolean;checkpoint_retention_ready?:boolean};
   if(controller.signal.aborted)return;
   const permitted=value?.schema==='gig.sec.filing_acquisition.readiness.v1'&&
      value.symbol===symbol&&value.cik===cik&&value.ready===true;
   setReady(permitted);setRetention(permitted&&value.checkpoint_retention_ready===true);
  }).catch(()=>{if(!controller.signal.aborted){setReady(false);setRetention(false)}});
  return()=>{controller.abort();active.current?.abort()};
 },[symbol,cik]);
 if(!ready||!cik)return null;
 const issuer=cik;
 async function run(action:'discover'|'ingest'|'save-checkpoint'|'restore-checkpoint'){
  active.current?.abort();
  const controller=new AbortController();active.current=controller;
  const {signal}=controller;
  setBusy(true);setError('');setReceipt('');
  try{
   if(action==='save-checkpoint'||action==='restore-checkpoint'){
    if(action==='restore-checkpoint'&&!hashPattern.test(revision))throw Error('Exact checkpoint digest is required');
    const result=await requestV2<{schema:string;action:string;issuer_cik:string;revision_sha256:string;
                                   collection_sha256:string;filings:number;network_used:boolean}>(
     '/sec-filings/acquire',{action,symbol,...(action==='restore-checkpoint'?{revision_sha256:revision}:{})},signal);
    const expected=action==='save-checkpoint'?'SAVED':'RESTORED';
    if(result?.schema!=='gig.sec.filing_checkpoint.receipt.v1'||result.action!==expected||result.issuer_cik!==issuer||
       result.network_used!==false||!hashPattern.test(result.revision_sha256)||!hashPattern.test(result.collection_sha256)||
       !Number.isSafeInteger(result.filings)||result.filings<1||result.filings>8||
       action==='restore-checkpoint'&&result.revision_sha256!==revision)throw Error('Invalid checkpoint receipt');
    if(!signal.aborted){
     setRevision(result.revision_sha256);
     if(expected==='RESTORED')onInstalled?.(result.collection_sha256);
     setReceipt(expected==='SAVED'?'Private filing checkpoint saved.':'Private filing checkpoint restored into the company cache.');
    }
   }else if(action==='discover'){
    if(!validDate(start)||!validDate(end)||start>end)throw Error('Filing date range is required');
    setSchedule(null);
    const result=await requestV2('/sec-filings/acquire',{action,symbol,start,end},signal);
    if(!signal.aborted)setSchedule(admittedSchedule(result,issuer,start,end));
   }else{
    if(!accessionPattern.test(accession)||amends&&!accessionPattern.test(amends))throw Error('Exact accession is required');
    if(manifest&&(!manifest.size||manifest.size>16384))throw Error('Invalid manifest size');
    if(selectTarget&&targetName!==''&&!targetPattern.test(targetName))throw Error('Invalid inline target name');
    if(imports&&(!imports.size||imports.size>4096))throw Error('Invalid namespace map size');
    const inline_manifest=manifest?await readOfflineJson(manifest,signal):undefined;
    const namespace_locations=imports?await readOfflineJson(imports,signal):undefined;
    if(imports&&(!namespace_locations||typeof namespace_locations!=='object'||Array.isArray(namespace_locations)||
       !Object.keys(namespace_locations).length||Object.keys(namespace_locations).length>16||
       Object.values(namespace_locations).some(uri=>typeof uri!=='string'||!uri.startsWith('https://')||uri.length>512))){
     throw Error('Invalid supplied namespace map');
    }
    if(signal.aborted)return;
    const shard=schedule?.rows.find(row=>row.accession===accession)?.shard;
    const result=await requestV2<{schema:string;status:string;issuer_cik:string;accession:string;installed:boolean;collection_sha256:string}>(
     '/sec-filings/acquire',{action,symbol,accession,...(shard?{metadata_shard:shard}:{}),...(amends?{amends_accession:amends}:{}),
     ...(manifest?{inline_manifest,...(transform?{transformation_profile:transform}:{}),...(selectTarget?{target_name:targetName}:{})}:{}),
      ...(numericBounds?{numeric_profile:'NUMERIC_BOUND_RESTRICTIONS_V6'}:{}),
      ...(imports?{namespace_locations}:{})},signal);
    if(signal.aborted)return;
    if(result?.schema!=='gig.sec.filing_ingestion.v1'||result.status!=='ACCEPTED'||result.issuer_cik!==issuer||
       result.accession!==accession||result.installed!==true||!hashPattern.test(result.collection_sha256))throw Error('Invalid filing receipt');
    setReceipt('Filing '+accession+' admitted to the company cache. Collection '+result.collection_sha256);
    onInstalled?.(result.collection_sha256);
   }
  }catch{
   if(!signal.aborted)setError('SEC filing operation unavailable. Check the date range, exact accession, source receipts and processing permission.');
  }finally{
   if(active.current===controller){active.current=null;if(!signal.aborted)setBusy(false)}
  }
 }
 return <details>
  <summary>Acquire authorized SEC filings</summary>
  <form onSubmit={e=>{e.preventDefault();void run('discover')}}>
   <label>Filed from<input type="date" required disabled={busy} value={start} onChange={e=>setStart(e.target.value)}/></label>
   <label>Filed through<input type="date" required disabled={busy} value={end} onChange={e=>setEnd(e.target.value)}/></label>
   <button disabled={busy}>Find filing accessions</button>
  </form>
  {schedule&&<p role="status">{schedule.rows.length} eligible filings{schedule.truncated?' · bounded results; more metadata may be available':''}</p>}
  {schedule?.rows.length!==0&&schedule&&<ul aria-label="Discovered filings">{schedule.rows.map(row=><li key={row.accession}>
   <button type="button" disabled={busy} onClick={()=>{setAccession(row.accession);setAmends('')}}>{row.form} · {row.filed} · {row.accession}</button>
   {row.accepted_at&&<span> · accepted {row.accepted_at}</span>}
  </li>)}</ul>}
  <form onSubmit={e=>{e.preventDefault();void run('ingest')}}>
   <label>Exact accession<input required disabled={busy} value={accession} maxLength={20} onChange={e=>setAccession(e.target.value)}/></label>
   <label>Earlier accession for an amendment (optional)<input disabled={busy} value={amends} maxLength={20} onChange={e=>setAmends(e.target.value)}/></label>
   <label>Original inline document manifest (optional)<input type="file" accept="application/json,.json" disabled={busy}
    onChange={e=>{setManifest(e.target.files?.[0]??null);setTransform('');setSelectTarget(false);setTargetName('')}}/></label>
   {manifest&&<label>Inline transformation profile<select disabled={busy} value={transform} onChange={event=>setTransform(event.target.value)}>
      <option value="">Legacy inline transformations</option>
      <option value="REGISTRY_2015_NUMERIC_V2">Registry 3 numeric subset</option>
      <option value="REGISTRY_2015_2022_SCALAR_V3">Registry 3–5 decimal, fixed-value and date subset</option>
      <option value="REGISTRY_2015_2022_SCALAR_V4">Registry 3–5 scalar subset with Registry 4/5 short-year dates</option>
     </select>
   </label>}
   {manifest&&<label><input type="checkbox" checked={selectTarget} disabled={busy}
    onChange={e=>setSelectTarget(e.target.checked)}/>Select one Inline XBRL target</label>}
   {manifest&&selectTarget&&<label>Inline target name (blank selects the default target)
    <input disabled={busy} value={targetName} maxLength={128} pattern="[A-Za-z_][A-Za-z0-9_.\-]{0,127}"
     onChange={e=>setTargetName(e.target.value)}/>
   </label>}
   <label>Namespace to approved schema URL map (optional)<input type="file" accept="application/json,.json" disabled={busy}
    onChange={e=>setImports(e.target.files?.[0]??null)}/></label>
   <label><input type="checkbox" checked={numericBounds} disabled={busy} onChange={e=>setNumericBounds(e.target.checked)}/>
    Apply inherited numeric bounds from supplied schemas
   </label>
   <button disabled={busy}>Acquire selected filing</button>
  </form>
  {retention&&<form onSubmit={event=>{event.preventDefault();void run('restore-checkpoint')}}>
   <label>Private checkpoint SHA-256<input disabled={busy} value={revision} maxLength={64}
    onChange={event=>setRevision(event.target.value)}/></label>
   <button type="button" disabled={busy} onClick={()=>void run('save-checkpoint')}>Save current filing checkpoint</button>
   <button disabled={busy||!hashPattern.test(revision)}>Restore into empty company cache</button>
  </form>}
  {busy&&<p role="status">Processing the selected SEC filing operation…</p>}
  {error&&<p role="alert">{error}</p>}
  {receipt&&<p role="status">{receipt}</p>}
 </details>;
}
