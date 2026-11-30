import {useState} from 'react';
import {admitForm13f,form13fDigest} from './form13f';
import type {Form13f} from './form13f';
import {readBoundedOfflineJson} from './offlineJson';
import {useScopedCalculation} from './useScopedCalculation';

const PAGE=24;
export function InstitutionalReports(){
 const [selection,setSelection]=useState<{file:File|null;revision:number}>({file:null,revision:0});
 const [expected,setExpected]=useState(''),[cusip,setCusip]=useState(''),[offset,setOffset]=useState(0);
 const {result,error,busy,run}=useScopedCalculation<Form13f>(JSON.stringify([selection.revision,expected]));
 const open=()=>run(async signal=>{
  if(!selection.file||!form13fDigest(expected))throw Error('Choose a Form 13F export and enter its expected SHA-256.');
  const raw=await readBoundedOfflineJson(selection.file,256*1024,12000,20,signal);
  const report=await admitForm13f(raw,expected);
  if(signal.aborted)throw Error('Import superseded');
  return report;
 });
 const rows=result?.holdings.filter(row=>!cusip||row.cusip===cusip)??[];
 const start=Math.min(offset,Math.max(0,Math.floor((rows.length-1)/PAGE)*PAGE));
 return <section className="panel" aria-label="Supplied Form 13F disclosures">
  <header className="panel-header"><h2>Delayed manager disclosures</h2></header>
  <div className="panel-content">
   <p>Open a private Form 13F information-table export with its expected digest. Each report describes one manager at quarter end. A CUSIP filter uses the reported identifier and does not infer company ownership.</p>
   <form className="inline-controls" onSubmit={event=>{event.preventDefault();setOffset(0);void open()}}>
    <label>Form 13F export<input type="file" accept=".json,application/json" onChange={event=>{
     const file=event.target.files?.[0]??null;
     setSelection(old=>({file,revision:old.revision+1}));
    }}/></label>
    <label>Expected export SHA-256<input value={expected} maxLength={64} spellCheck={false} autoComplete="off" onChange={event=>setExpected(event.target.value.trim())}/></label>
    <button disabled={busy||!selection.file||!form13fDigest(expected)}>Open Form 13F export</button>
   </form>
   {busy&&<p role="status">Opening the supplied information table…</p>}
   {error&&<p role="alert">{error}</p>}
   {result&&<>
    <p role="status">Manager CIK {result.source.manager_cik} · {result.source.form} · quarter ended {result.source.report_date} · filed {result.source.filed}</p>
    {result.source.form==='13F-HR/A'&&<p>Amendment shown as a separate filing.</p>}
    <label>Filter by exact reported CUSIP<input value={cusip} maxLength={9} onChange={event=>{setCusip(event.target.value.toUpperCase());setOffset(0)}}/></label>
    <div className="atlas-table-scroll" role="region" tabIndex={0} aria-label="Reported Form 13F positions">
     <table>
      <caption>Supplied rows {rows.length?start+1:0}–{Math.min(start+PAGE,rows.length)} of {rows.length} · original value unit {result.source.value_unit}</caption>
      <thead><tr><th scope="col">Issuer and class</th><th scope="col">CUSIP / FIGI</th><th scope="col">Position type and amount</th>
       <th scope="col">Reported value</th><th scope="col">Discretion and voting authority</th></tr></thead>
      <tbody>{rows.slice(start,start+PAGE).map(row=><tr key={row.row}>
       <th scope="row">{row.issuer} · {row.security_class}</th><td>{row.cusip}{row.figi&&` / ${row.figi}`}</td>
       <td>{row.put_call&&`${row.put_call} · `}{row.amount} {row.amount_unit}</td>
       <td>{row.reported_value} {result.source.value_unit}<br/>{row.value_usd} USD</td>
       <td>{row.investment_discretion}{row.other_managers&&<> · manager codes {row.other_managers}</>}<br/>
        Sole {row.voting_authority.sole} · shared {row.voting_authority.shared} · none {row.voting_authority.none}</td>
      </tr>)}</tbody>
     </table>
    </div>
    {!rows.length&&<p>No supplied row matches this reported CUSIP.</p>}
    {rows.length>PAGE&&<div className="inline-controls"><button disabled={start===0} onClick={()=>setOffset(start-PAGE)}>Previous holdings</button>
     <button disabled={start+PAGE>=rows.length} onClick={()=>setOffset(start+PAGE)}>Next holdings</button></div>}
    <details><summary>Supplied filing and byte identities</summary>
     <p>Accession {result.source.accession} · acceptance {result.source.accepted_at??'unavailable'}</p>
     <p>Information table <code>{result.source.source_sha256}</code></p><p>Original manifest <code>{result.source.manifest_sha256}</code></p>
     <p>Export <code>{result.sha256}</code></p>
     <p>The supplied byte receipts establish export identity. Issuer authentication and a complete holder registry require separate evidence.</p>
    </details>
   </>}
  </div>
 </section>;
}
