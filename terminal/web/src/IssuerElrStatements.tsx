import {useEffect,useRef,useState} from 'react';
import {requestV2} from './api';
import {readOfflineJson} from './offlineJson';
import {
 validateIssuerElrStatementsPacket,
 validateCorpusCompletenessPacket,
 type IssuerElrStatementsPacket,
 type CorpusCompletenessPacket,
} from './issuerElrCorpusContract';

export function IssuerElrStatements({
 symbol,
 cik,
 asOf,
 form,
 collectionSha256,
}:{
 symbol:string;
 cik:string|null;
 asOf?:string;
 form?:string;
 collectionSha256?:string;
}){
 const [elrPacket,setElrPacket]=useState<IssuerElrStatementsPacket|null>(null);
 const [corpusPacket,setCorpusPacket]=useState<CorpusCompletenessPacket|null>(null);
 const [selectedElr,setSelectedElr]=useState(0);
 const [selectedPeriod,setSelectedPeriod]=useState(0);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const serial=useRef(0);
 const abort=useRef<AbortController|null>(null);

 useEffect(()=>{
  serial.current++;
  abort.current?.abort();
  setElrPacket(null);
  setCorpusPacket(null);
  setSelectedElr(0);
  setSelectedPeriod(0);
  setBusy(false);
  setError('');
  return()=>{serial.current++;abort.current?.abort();};
 },[symbol,cik,collectionSha256]);

 async function loadAdmittedElr(){
  if(!cik||!asOf||!collectionSha256)return;
  const n=++serial.current;
  abort.current?.abort();
  const c=new AbortController();
  abort.current=c;
  setBusy(true);
  setError('');
  try{
   const raw=await requestV2('/sec-filings/analyze',{
    method:'POST',
    body:JSON.stringify({
     symbol,
     as_of:asOf,
     form:form||'10-K',
     action:'elr',
     collection_sha256:collectionSha256,
     label_language:'en-US',
    }),
    signal:c.signal,
   });
   const validated=validateIssuerElrStatementsPacket(raw);
   if(validated.issuer_cik!==cik)throw Error('issuer_elr_cik_mismatch');
   if(n!==serial.current)return;
   setElrPacket(validated);
   setSelectedElr(0);
   setSelectedPeriod(0);
  }catch{
   if(n===serial.current)setError('All-ELR statement reconstruction unavailable or failed strict admission.');
  }finally{
   if(n===serial.current)setBusy(false);
  }
 }

 async function loadOfflineFile(file:File,kind:'elr'|'corpus'){
  if(!cik)return;
  const n=++serial.current;
  abort.current?.abort();
  const c=new AbortController();
  abort.current=c;
  setBusy(true);
  setError('');
  try{
   if(file.size===0||file.size>4*1024*1024)throw Error('size');
   const raw=await readOfflineJson(file,c.signal);
   if(kind==='elr'){
    const validated=validateIssuerElrStatementsPacket(raw);
    if(validated.issuer_cik!==cik)throw Error('cik');
    if(n!==serial.current)return;
    setElrPacket(validated);
    setSelectedElr(0);
    setSelectedPeriod(0);
   }else{
    const validated=validateCorpusCompletenessPacket(raw);
    if(validated.cik!==cik)throw Error('cik');
    if(n!==serial.current)return;
    setCorpusPacket(validated);
   }
  }catch{
   if(n===serial.current)setError(`Offline ${kind==='elr'?'all-ELR statement':'corpus completeness'} file failed strict admission.`);
  }finally{
   if(n===serial.current)setBusy(false);
  }
 }

 const activeElr=elrPacket?.elrs[selectedElr]||null;
 const activePeriod=activeElr?.periods[selectedPeriod]||null;

 return (
  <section aria-label="All-ELR issuer statements and corpus completeness" aria-busy={busy}>
   <h4>All-ELR issuer statements &amp; corpus completeness</h4>
   <p>Exact issuer presentation ELRs with declared roleType definitions, hierarchy depth and XBRL 2.1 / LRR preferredLabel roles. No inferred GAAP aliases or filled values.</p>
   <div className="atlas-controls">
    {cik&&asOf&&collectionSha256&&(
     <button disabled={busy} onClick={()=>void loadAdmittedElr()}>
      {busy?'Reconstructing issuer ELRs…':'Reconstruct all issuer ELRs'}
     </button>
    )}
    <label>Open all-ELR export
     <input type="file" accept="application/json,.json" disabled={!cik||busy} onChange={e=>{const f=e.target.files?.[0];e.target.value='';if(f)void loadOfflineFile(f,'elr');}}/>
    </label>
    <label>Open corpus completeness export
     <input type="file" accept="application/json,.json" disabled={!cik||busy} onChange={e=>{const f=e.target.files?.[0];e.target.value='';if(f)void loadOfflineFile(f,'corpus');}}/>
    </label>
   </div>
   {error&&<p role="alert">{error}</p>}
   {elrPacket&&(
    <section aria-label="Reconstructed issuer ELRs">
     <p role="status">{elrPacket.elr_count} issuer presentation ELR(s) · accession {elrPacket.accession} · DTS <code>{elrPacket.dts_sha256.slice(0,12)}</code></p>
     {elrPacket.elrs.length>0&&(
      <div className="atlas-controls">
       <label>Extended Link Role (ELR)
        <select value={selectedElr} onChange={e=>{setSelectedElr(Number(e.target.value));setSelectedPeriod(0);}}>
         {elrPacket.elrs.map((elr,i)=>(
          <option key={elr.role_uri} value={i}>{elr.role_type?.definition||elr.role_uri} ({elr.status})</option>
         ))}
        </select>
       </label>
       {activeElr&&activeElr.periods.length>0&&(
        <label>ELR period
         <select value={selectedPeriod} onChange={e=>setSelectedPeriod(Number(e.target.value))}>
          {activeElr.periods.map((p,i)=>(
           <option key={`${p.start||'instant'}-${p.end}`} value={i}>{p.start||'Instant'} → {p.end}</option>
          ))}
         </select>
        </label>
       )}
      </div>
     )}
     {activeElr&&activePeriod&&(
      <div className="atlas-table-scroll" tabIndex={0} aria-label="Issuer ELR statement table">
       <table>
        <caption>{activeElr.role_type?.definition||activeElr.role_uri}</caption>
        <thead><tr><th scope="col">Line item</th><th scope="col">Presentation role</th><th scope="col">Reported value / status</th></tr></thead>
        <tbody>
         {activeElr.hierarchy.map((item,idx)=>{
          const row=activePeriod.rows[idx];
          const badges=[
           item.is_total?'Total':null,
           item.is_negated_display?'Negated':null,
           item.is_period_start?'Period Start':null,
           item.is_period_end?'Period End':null,
          ].filter(Boolean);
          return (
           <tr key={`${item.concept}-${idx}`}>
            <th scope="row" style={{paddingLeft:`${item.depth*1.1}rem`}}>
             {item.label.text||item.concept.split('}').at(-1)}
             <small> {item.concept.split('}').at(-1)}</small>
            </th>
            <td>{badges.length?badges.join(' · '):item.abstract?'Abstract':'Standard'}</td>
            <td>{row?.value??row?.status??'MISSING'}</td>
           </tr>
          );
         })}
        </tbody>
       </table>
      </div>
     )}
    </section>
   )}
   {corpusPacket&&(
    <section aria-label="Issuer corpus completeness summary">
     <h5>Corpus completeness ({corpusPacket.form_family})</h5>
     <p role="status">
      {corpusPacket.status} · {corpusPacket.present_count}/{corpusPacket.expected_count} ingested · {corpusPacket.missing_count} missing · {corpusPacket.ambiguous_count} ambiguous · {corpusPacket.extra_unlisted_count} extra
     </p>
     {corpusPacket.missing_accessions.length>0&&<p>Missing accessions: {corpusPacket.missing_accessions.join(', ')}</p>}
     {corpusPacket.ambiguous_accessions.length>0&&<p>Ambiguous accessions: {corpusPacket.ambiguous_accessions.join(', ')}</p>}
    </section>
   )}
  </section>
 );
}
