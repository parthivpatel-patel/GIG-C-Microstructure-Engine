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
 return <section className="universe-workspace" aria-label="Securities universe"><div className="product-lede"><div><span className="eyebrow">REFERENCE DATA / SECURITY MASTER</span><h2>Find the security.<br/>Then follow the evidence.</h2><p>Listings,SEC registrants and market-data entitlements are separate identities. Search never subscribes to a feed.</p></div><div className="coverage-card"><span>Accepted official directory</span><strong>{status?.actual_official_count??'—'}</strong><span>{status?.actual_official_count?'Listing identities · not tradability':'Listing data not acquired'}</span></div></div>
 <div className="universe-workbench"><aside className="directory-console" aria-label="Security discovery controls"><div className="directory-toolbar"><form onSubmit={e=>{e.preventDefault();setNotice('');setOffset(0);setQuery(draft)}} role="search"><label>Find a security<input aria-label="Search securities" placeholder="Ticker, reported alias or company" value={draft} maxLength={80} onChange={e=>setDraft(e.target.value)}/></label><button className="primary-button">Search directory</button></form><button disabled={busy||!status?.asset_reference?.ready} onClick={()=>void refresh('assets')}>Refresh Alpaca asset reference</button><button disabled={busy||!status?.approved} onClick={()=>void refresh('listing')}>{busy?'Validating both source files…':'Refresh official directory'}</button><button disabled={busy||!status?.sec_ready} onClick={()=>void refresh('sec')}>Refresh SEC registrants</button></div>
 {notice&&<p role="status">{notice}</p>}
 {error&&<p role="alert" className="error-banner">{error}</p>}{status&&!status.approved&&<p className="source-advisory">Official directory acquisition requires confirmed source-use rights. It is disabled here;SEC registrant discovery can operate independently with approved SEC configuration. Registrant identifiers are not verified exchange listings or feed entitlements.</p>}
 <div className="directory-filters inline-controls">{[['exchange','Exchange'],['security_type','Security classification'],['listing_status','Source activity status']].map(([key,label])=><label key={key}>{label}<select aria-label={label} value={filters[key]||''} onChange={e=>{setOffset(0);setFilters(old=>{const next={...old};if(e.target.value)next[key]=e.target.value;else delete next[key];return next})}}><option value="">All accepted values</option>{page?.available_filters?.[key]?.map(v=><option key={v} value={v}>{v.replaceAll('_',' ')}</option>)}</select></label>)}</div>{page?.filter_options_truncated&&<p>Filter options are bounded;not all source labels are listed.</p>}
 </aside><div className="directory-results"><p className="panel-note">Reference provenance:{page?.source.source_classifications?.map(s=>s.replaceAll('_',' ')).join(' + ')||'Awaiting source metadata'}. Reference identities are not market observations.</p><div className="directory-summary"><span>{page?.matches??'—'} matches</span><span>{page?.catalog_count??'—'} available identities</span><span>{status?.status||'Checking listing source'} · {status?.sec_identity_count||0} accepted SEC mappings</span><span>Alpaca reference:{status?.asset_reference?.accepted_count??0} identities · {status?.asset_reference?.status||'Not requested'} · received {status?.asset_reference?.source?.received_at||'not available'}</span><span>Last accepted listing:{status?.last_success||'not available'}</span></div>
 {status?.reconciliation&&<details>
  <summary>Listing source revision</summary>
  {status.reconciliation.status==='FIRST_COMPARABLE_SNAPSHOT'?<p>First accepted listing snapshot in this source class.</p>:
   <p>{status.reconciliation.added} newly reported · {status.reconciliation.no_longer_reported} absent from the current files · {status.reconciliation.changed} changed records · {status.reconciliation.unchanged} unchanged.</p>}
  <p>Current revision <code>{status.reconciliation.snapshot_sha256}</code></p>
  {status.reconciliation.previous_snapshot_sha256&&<p>Previous revision <code>{status.reconciliation.previous_snapshot_sha256}</code></p>}
  {Object.entries(status.reconciliation.example_symbols).map(([change,symbols])=>symbols.length?<p key={change}>{change.replaceAll('_',' ')} · {symbols.join(', ')}</p>:null)}
  {!!status.reconciliation.alias_matches?.count&&<section aria-label="Shared listing aliases">
   <h4>Shared aliases across listing revisions</h4>
   <p>{status.reconciliation.alias_matches.count} unique symbol pairs share an original listing alias. Security continuity remains unresolved.</p>
   <ul>{status.reconciliation.alias_matches.examples.map(pair=><li key={pair.previous_symbol}>
    {pair.previous_symbol} → {pair.current_symbol} · {pair.exchange} · {pair.shared_aliases.map(a=>a.field+' '+a.alias).join(', ')}
   </li>)}</ul>
  </section>}
  <p>Listing-file absence alone cannot establish a delisting or a ticker change.</p>
 </details>}
 {status?.asset_reference?.reconciliation&&<details>
  <summary>Alpaca asset reference changes</summary>
  <p>{status.asset_reference.reconciliation.counts.added} new IDs · {status.asset_reference.reconciliation.counts.absent} IDs absent · {status.asset_reference.reconciliation.counts.symbol_changed} symbol changes · {status.asset_reference.reconciliation.counts.listing_status_changed} activity changes.</p>
  <ul>{status.asset_reference.reconciliation.examples.map(change=><li key={change.asset_id}>
   {change.before.symbol} → {change.after.symbol} · {change.before.listing_status} → {change.after.listing_status} · {change.before.exchange} → {change.after.exchange} · provider ID <code>{change.asset_id}</code>
  </li>)}</ul>
  <p>These comparisons use identical provider asset IDs. Routing and exchange-listing status require separate source evidence.</p>
 </details>}
 {status?.sec_identity_source?.integrity&&<p className="source-advisory" data-testid="sec-reference-accounting">SEC reference: {status.sec_identity_source.integrity.input_rows} source entries · {status.sec_identity_source.integrity.accepted_rows} usable mappings · {status.sec_identity_source.integrity.excluded_rows} explicitly excluded (unsupported symbol syntax). No alias conversion or exchange-listing completeness inferred.</p>}
 {status?.issuer_coverage&&<p className="source-advisory" data-testid="listing-sec-overlap">
  Listing and SEC reference overlap · {status.issuer_coverage.classification==='HISTORICAL_SYNTHETIC'?'Authored fixtures':'Official responses'} · {status.issuer_coverage.exact_ticker_matches} exact ticker matches · {status.issuer_coverage.directory_only} listing only · {status.issuer_coverage.sec_reference_only} SEC reference only. Matching uses exact tickers only.
 </p>}
 <div className="atlas-table-scroll" tabIndex={0}><table className="universe-table"><caption>Security identities · {page?.source.authority.replaceAll('_',' ')||'Source pending'}</caption><thead><tr><th>Security</th><th>Listing exchange</th><th>Classification</th><th>SEC identity</th><th>Coverage</th><th>Research</th></tr></thead><tbody>{page?.results.map(r=><tr key={r.symbol}><th scope="row"><b>{r.symbol}</b><small>{r.name}</small>{r.aliases&&Object.entries(r.aliases).map(([scheme,alias])=>alias&&alias!==r.symbol?<small key={scheme}>{scheme} · {alias}</small>:null)}</th><td>{r.exchange}</td><td>{r.security_type?.replaceAll('_',' ')||'Unclassified seed'}</td><td>{r.cik||'Unverified'}</td><td>{r.identity_kind==='SEC_TICKER_MAPPING_ONLY'?'Registrant mapping only':r.listing_status?'Present in source':'Unverified fallback'}</td><td><button onClick={()=>onOpen(r.symbol)} aria-label={`Research ${r.symbol}`}>Open company</button></td></tr>)}</tbody></table></div>{page?.results.length===0&&<p className="atlas-empty">No identity matches this indexed ticker/name prefix. This does not prove a security is delisted.</p>}
 <div className="directory-pagination"><button disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-20))}>Previous securities</button><span>Rows {page?.results.length?offset+1:0}–{offset+(page?.results.length||0)}</span><button disabled={page?.next_offset==null} onClick={()=>setOffset(page!.next_offset!)}>Next securities</button></div><details><summary>Coverage,normalization and source rules</summary><p>{page?.source.coverage||'Fallback identity seeds only. Official files have not been imported.'} Test issues and unsupported source symbols are counted exclusions. No inferred security subtype or delisted history.</p><p>Search checks tickers, exact directory aliases and company-name prefixes. Share-class aliases are preserved without silently translating provider symbols. Financial facts may be unavailable even for a valid listing.</p></details></div></div></section>
}
