import {useState,useEffect,useRef} from 'react';import {DirectoryPageChanged,readSecurities,readDirectoryStatus,request} from './api';
import {validatePage,validateDirectoryStatus} from './directoryContract';
import type {Page,DirectoryStatus} from './directoryContract';
export default function UniverseWorkspace({onOpen}:{onOpen:(s:string)=>void}){const [filters,setFilters]=useState<Record<string,string>>({}),[draft,setDraft]=useState(''),[query,setQuery]=useState(''),[offset,setOffset]=useState(0),[page,setPage]=useState<Page|null>(null),[status,setStatus]=useState<DirectoryStatus|null>(null),[error,setError]=useState(''),[revision,setRevision]=useState(0),[busy,setBusy]=useState(false),version=useRef(0),lastQuery=useRef('');
 useEffect(()=>{const timer=setInterval(()=>setRevision(n=>n+1),30000);return()=>clearInterval(timer)},[]);
 const revisionPin=useRef<string|undefined>(undefined);
 const [notice,setNotice]=useState('');
 useEffect(()=>{
  const v=++version.current,c=new AbortController();
  const key=JSON.stringify([query,offset,filters]);
  if(lastQuery.current!==key){setPage(null);lastQuery.current=key}
  const expected=offset>0?revisionPin.current:undefined;
  setError('');
  void Promise.all([readSecurities(query,offset,c.signal,filters,expected),readDirectoryStatus(c.signal)]).then(([p,s])=>{
   if(v!==version.current||c.signal.aborted)return;
   const admitted=validatePage(p);
   if(expected&&admitted.directory_revision!==expected)throw new DirectoryPageChanged();
   if(offset===0)revisionPin.current=admitted.directory_revision;
   setPage(admitted);setStatus(validateDirectoryStatus(s));
  }).catch(failure=>{
   if(v!==version.current||c.signal.aborted)return;
   if(failure instanceof DirectoryPageChanged&&offset>0){
    revisionPin.current=undefined;
    setOffset(0);setPage(null);setNotice('The listing sources changed. Showing results from the first page.');
   }else setError('Directory unavailable;no listing identities have been invented.');
  });
  return()=>{version.current++;c.abort()};
 },[query,offset,revision,filters]);
 const refresh=async(kind:'listing'|'sec'|'assets'='listing')=>{setBusy(true);setError('');try{await request(kind==='sec'?'/stocks/sec-directory':kind==='assets'?'/stocks/assets-refresh':'/stocks/directory-refresh',{},30000);setOffset(0);setRevision(n=>n+1)}catch{setError(kind==='sec'?'SEC reference refresh rejected;accepted mappings are retained. Configuration readiness,transport and source validation are separate.':kind==='assets'?'Alpaca asset reference unavailable;check account permissions,credentials,cooldown and source access. Accepted snapshot retained.':'Official refresh rejected. Confirm source-use permission,cooldown and complete-file validation. Last accepted snapshot is retained.')}finally{setBusy(false)}};
 return <section className="universe-workspace equity-workspace" aria-label="Securities universe">
 <section className="panel equity-control-bar">
  <div className="equity-bar-top">
   <form className="equity-search-box" onSubmit={e=>{e.preventDefault();setNotice('');setOffset(0);setQuery(draft)}} role="search">
    <input aria-label="Search securities" placeholder="Search ticker, alias or company…" value={draft} maxLength={80} onChange={e=>setDraft(e.target.value)}/>
    <button className="primary-button">Search</button>
   </form>
   <div className="equity-bar-actions">
    {[['exchange','Exchange'],['security_type','Type'],['listing_status','Status']].map(([key,label])=><select key={key} aria-label={label} value={filters[key]||''} onChange={e=>{setOffset(0);setFilters(old=>{const next={...old};if(e.target.value)next[key]=e.target.value;else delete next[key];return next})}}><option value="">All {label}</option>{page?.available_filters?.[key]?.map(v=><option key={v} value={v}>{v.replaceAll('_',' ')}</option>)}</select>)}
    <button disabled={busy||!status?.asset_reference?.ready} onClick={()=>void refresh('assets')}>Sync Alpaca</button>
    <button disabled={busy||!status?.sec_ready} onClick={()=>void refresh('sec')}>Sync SEC</button>
    <button disabled={busy||!status?.approved} onClick={()=>void refresh('listing')}>{busy?'Syncing…':'Sync Listings'}</button>
   </div>
  </div>
  <div className="equity-strip-row">
   <span className="tag">{page?.matches??'—'} matches</span>
   <span className="tag">{page?.catalog_count??'—'} catalog</span>
   <span className="tag">SEC {status?.sec_identity_count||0}</span>
   <span className="tag">Alpaca {status?.asset_reference?.accepted_count??0}</span>
   {notice&&<span role="status" className="muted">{notice}</span>}
  </div>
  {error&&<p role="alert" className="error-banner">{error}</p>}
 </section>

 <section className="panel">
  <div className="atlas-table-scroll" tabIndex={0}>
   <table className="market-watch-table universe-table">
    <thead><tr><th>Security</th><th>Exchange</th><th>Type</th><th>CIK</th><th>Coverage</th><th>Action</th></tr></thead>
    <tbody>
     {page?.results.map(r=><tr key={r.symbol} onClick={()=>onOpen(r.symbol)}>
      <th scope="row"><button type="button" className="table-symbol-btn" onClick={()=>onOpen(r.symbol)}><strong>{r.symbol}</strong><small>{r.name}</small></button></th>
      <td>{r.exchange||'—'}</td>
      <td>{r.security_type?.replaceAll('_',' ')||'—'}</td>
      <td className="num-cell">{r.cik||'—'}</td>
      <td><span className="tag">{r.identity_kind==='SEC_TICKER_MAPPING_ONLY'?'SEC only':r.listing_status||'Seed'}</span></td>
      <td><button type="button" onClick={e=>{e.stopPropagation();onOpen(r.symbol)}} aria-label={`Research ${r.symbol}`}>Inspect ↗</button></td>
     </tr>)}
    </tbody>
   </table>
  </div>
  {page?.results.length===0&&<p className="empty-state">No matching securities in the current directory.</p>}
  <div className="book-foot">
   <span>Showing {page?.results.length?offset+1:0}–{offset+(page?.results.length||0)}</span>
   <div className="inline-controls">
    <button disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-20))}>Previous</button>
    <button disabled={page?.next_offset==null} onClick={()=>setOffset(page!.next_offset!)}>Next</button>
   </div>
  </div>
 </section>

 <details className="analytical-disclosure">
  <summary>Directory provenance &amp; source revisions</summary>
  <div className="panel-content">
   <p className="muted">Sources: {page?.source.source_classifications?.map(s=>s.replaceAll('_',' ')).join(' + ')||'Seed fallback'} · Last listing sync: {status?.last_success||'—'}</p>
   {status?.sec_identity_source?.integrity&&<p className="muted" data-testid="sec-reference-accounting">SEC: {status.sec_identity_source.integrity.accepted_rows} accepted / {status.sec_identity_source.integrity.input_rows} rows ({status.sec_identity_source.integrity.excluded_rows} excluded).</p>}
   {status?.issuer_coverage&&<p className="muted" data-testid="listing-sec-overlap">Overlap: {status.issuer_coverage.exact_ticker_matches} matched · {status.issuer_coverage.directory_only} listing-only · {status.issuer_coverage.sec_reference_only} SEC-only.</p>}
  </div>
 </details>
 </section>;
}
