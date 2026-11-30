import {useEffect,useRef,useState} from 'react';
import {requestV2} from './api';
import {StatementComparison,StatementComparisonView} from './StatementComparison';
import {readOfflineJson,readBoundedOfflineJson,MAX_OFFLINE_BYTES} from './offlineJson';
import {verifySourceAccounting,verifyInlineAudit,MAX_SOURCE_ACCOUNTING_BYTES,MAX_SOURCE_ACCOUNTING_NODES,ORIGINAL_CALCULATION_FACTS} from './financialSourceContract';
import type {SourceAccountingPacket,InlineAuditPacket,StatementLabel} from './financialSourceContract';
import {createSourceImportGuard} from './sourceImportGuard';

import {verifyStatementComparison} from './statementComparisonContract';
import type {StatementComparisonPacket} from './statementComparisonContract';
import {acceptanceNanoseconds} from './acceptanceContract';

import {SourceCalculationView} from './SourceCalculations';
import {verifyCalculationPacket} from './xbrlCalculationReport';
import type {CalculationPacket} from './xbrlCalculationReport';

type Kind='accounting'|'inline';
type Packet=SourceAccountingPacket|InlineAuditPacket;
type Slot={packet:Packet|null;busy:boolean;error:string};
const empty=():Slot=>({packet:null,busy:false,error:''});

/** The file path used by both controls always passes the strict byte reader first. */
export async function readSourceEvidence(kind:Kind,file:Blob,symbol:string,cik:string|null,signal?:AbortSignal):Promise<Packet>{
 const maxBytes=kind==='accounting'?MAX_SOURCE_ACCOUNTING_BYTES:MAX_OFFLINE_BYTES;
 if(!cik||!['accounting','inline'].includes(kind)||!file.size||file.size>maxBytes)throw Error('Unavailable identity or file size');
 const raw=await(kind==='accounting'?readBoundedOfflineJson(file,maxBytes,MAX_SOURCE_ACCOUNTING_NODES,32,signal):readOfflineJson(file,signal));
 const packet=await(kind==='accounting'?verifySourceAccounting(raw,symbol,cik):verifyInlineAudit(raw,symbol,cik));
 if(signal?.aborted)throw new DOMException('Offline import aborted','AbortError');
 return packet;
}

/** Each local import is independent. An identity change invalidates all pending work. */
export function SourceAccounting({symbol,cik}:{symbol:string;cik:string|null}){
 const identity=JSON.stringify([symbol,cik]);
 const guard=useRef<ReturnType<typeof createSourceImportGuard>|null>(null);
 const gate=guard.current??=createSourceImportGuard(identity);gate.setIdentity(identity);
 const [accounting,setAccounting]=useState<Slot>(empty),[inline,setInline]=useState<Slot>(empty);
 useEffect(()=>{setAccounting(empty());setInline(empty());return()=>gate.invalidate()},[symbol,cik,gate]);
 async function load(kind:Kind,file:File){
  const request=gate.begin(kind,identity);if(!request)return;
  const set=kind==='accounting'?setAccounting:setInline;set({packet:null,busy:true,error:''});
  const active=request.isCurrent;
  try{
   const packet=await readSourceEvidence(kind,file,symbol,cik,request.signal);
   if(active())set({packet,busy:false,error:''});
  }catch{if(active())set({packet:null,busy:false,error:kind==='accounting'?'Source-accounting export unavailable: issuer, cutoff, original source, relationships or integrity did not pass.':'Inline-source audit unavailable: issuer, cutoff, original set, immutable profiles or integrity did not pass.'})}
 }
 return <section aria-label="Original-source accounting and inline audit"><h4>Original-source accounting and inline audit</h4>
  <p>Open private accounting exports up to 1 MiB and inline audit exports up to 256 KiB. Imports are read only and make no provider request. Caller-designated statement roles do not establish GAAP classifications. Missing and conflicting values remain unavailable.</p>
  {!cik&&<p role="status">An exact SEC issuer identity is required to admit these exports.</p>}
  <section aria-label="Private source-accounting import" aria-busy={accounting.busy}><label>Open source-accounting export<input type="file" accept="application/json,.json" disabled={!cik||accounting.busy} onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)void load('accounting',file)}}/></label>
   <SourceImportFeedback kind="accounting" busy={accounting.busy} error={accounting.error}/>
   {accounting.packet?.schema==='gig.backend.company_source_accounting.v1'&&accounting.packet.instrument.symbol===symbol&&accounting.packet.instrument.cik===cik&&<SourceAccountingView packet={accounting.packet}/>}
  </section>
  <section aria-label="Private original-inline audit import" aria-busy={inline.busy}><label>Open original-inline audit export<input type="file" accept="application/json,.json" disabled={!cik||inline.busy} onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)void load('inline',file)}}/></label>
   <SourceImportFeedback kind="inline" busy={inline.busy} error={inline.error}/>
   {inline.packet?.schema==='gig.backend.company_inline_source_audit.v1'&&inline.packet.instrument.symbol===symbol&&inline.packet.instrument.cik===cik&&<InlineAuditView packet={inline.packet}/>}
  </section>
  <StatementComparison symbol={symbol} cik={cik}/>
 </section>;
}

const statementKinds=[['balance_sheet','Balance sheet'],['income_statement','Income statement'],['cash_flow_statement','Cash flow statement']] as const;
type RoleBinding={presentation_role:string;accounting_role:string;calculation_role?:string;calculation_fact_scope?:string;period_start?:string;period_end?:string};
type KindKey=typeof statementKinds[number][0];
type RetainedKind=Kind|'comparison'|'calculation';
type RoleBindings=Partial<Record<KindKey,RoleBinding>>;
type UpdateRole=(kind:KindKey,field:keyof RoleBinding,value:string)=>void;

function roleRequest(roles:RoleBindings,undimensioned:boolean,labelLanguage:string){
 if(Object.values(roles).some(row=>row?.period_start&&(!row.period_end||row.period_start>row.period_end))){
  throw Error('A valid period end date is required for a duration');
 }
 return Object.fromEntries(statementKinds.map(([kind])=>[kind,{
  presentation_role:roles[kind]?.presentation_role||null,accounting_role:roles[kind]?.accounting_role||null,
  ...(undimensioned?{context_scope:'UNDIMENSIONED_REPORT_ENTITY'}:{}),
  ...(labelLanguage?{label_language:labelLanguage}:{}),
  ...(roles[kind]?.calculation_role?{calculation_role:roles[kind]?.calculation_role}:{}),
  ...(roles[kind]?.calculation_role&&roles[kind]?.calculation_fact_scope
   ?{calculation_fact_scope:ORIGINAL_CALCULATION_FACTS}:{}),
  ...(roles[kind]?.period_end?{period_selection:{start:roles[kind]?.period_start||null,end:roles[kind]?.period_end}}:{}),
 }]));
}

function StatementRoleFields({roles,update,disabled,presentationRoles}:{
 roles:RoleBindings;update:UpdateRole;disabled:boolean;presentationRoles?:string[];
}){
 return <>{statementKinds.map(([key,label])=><fieldset key={key} disabled={disabled}>
  <legend>{label}</legend>
  <label>Presentation role{presentationRoles?<select value={roles[key]?.presentation_role??''}
   onChange={e=>update(key,'presentation_role',e.target.value)}>
   <option value="">Unassigned</option>{presentationRoles.map(role=><option key={role} value={role}>{role}</option>)}
  </select>:<input value={roles[key]?.presentation_role??''} maxLength={512}
   onChange={e=>update(key,'presentation_role',e.target.value)}/>}</label>
  <label>Exact accounting relationship role (optional)<input value={roles[key]?.accounting_role??''} maxLength={512}
   onChange={e=>update(key,'accounting_role',e.target.value)}/></label>
  <label>Exact calculation role (optional)<input value={roles[key]?.calculation_role??''} maxLength={512}
   onChange={e=>update(key,'calculation_role',e.target.value)}/></label>
  <label><input type="checkbox" disabled={!roles[key]?.calculation_role}
   checked={Boolean(roles[key]?.calculation_role&&roles[key]?.calculation_fact_scope)}
   onChange={e=>update(key,'calculation_fact_scope',e.target.checked?ORIGINAL_CALCULATION_FACTS:'')}/>
   Include reported calculation participants outside the presentation role</label>
  <label>Period end (optional)<input type="date" value={roles[key]?.period_end??''}
   onChange={e=>update(key,'period_end',e.target.value)}/></label>
  <label>Period start (leave blank for an instant)<input type="date" value={roles[key]?.period_start??''}
   onChange={e=>update(key,'period_start',e.target.value)}/></label>
 </fieldset>)}</>;
}


export function RetainedSourceAnalysis({symbol,cik,asOf,form,collection,presentationRoles}:{
 symbol:string;cik:string;asOf:string;form:string;collection:string;presentationRoles:string[];
}){
 const [roles,setRoles]=useState<RoleBindings>({}),[earlierRoles,setEarlierRoles]=useState<RoleBindings>({});
 const [separateEarlierRoles,setSeparateEarlierRoles]=useState(false);
 const [packet,setPacket]=useState<Packet|StatementComparisonPacket|CalculationPacket|null>(null),[pending,setPending]=useState<RetainedKind|null>(null);
 const [previous,setPrevious]=useState('');
 const [undimensioned,setUndimensioned]=useState(false);
 const [labelLanguage,setLabelLanguage]=useState('');
 const [calculationRole,setCalculationRole]=useState('');
 const [calculationProfile,setCalculationProfile]=useState('exact');
 const [error,setError]=useState('');
 const active=useRef<AbortController|null>(null);
 useEffect(()=>()=>active.current?.abort(),[]);
 function updateRoles(setter:typeof setRoles):UpdateRole{
  return (kind,field,value)=>setter(current=>{
   const row=current[kind]??{presentation_role:'',accounting_role:''};
   return {...current,[kind]:{...row,[field]:value}};
  });
 }
 async function run(action:RetainedKind){
  active.current?.abort();
  const controller=new AbortController();active.current=controller;
  const {signal}=controller;
  setPending(action);setPacket(null);setError('');
  try{
   const statementAction=action==='accounting'||action==='comparison';
   const bindings=statementAction?roleRequest(roles,undimensioned,labelLanguage):{};
   const earlier=action==='comparison'&&separateEarlierRoles?roleRequest(earlierRoles,undimensioned,labelLanguage):null;
   if(action==='comparison'&&acceptanceNanoseconds(previous)>=acceptanceNanoseconds(asOf)){
    throw Error('An earlier acceptance cutoff is required');
   }
   const raw=await requestV2('/sec-filings/analyze',{
    symbol,as_of:asOf,form,action,collection_sha256:collection,...(action==='accounting'||action==='comparison'?{roles:bindings}:{}),
    ...(action==='comparison'?{previous_as_of:previous}:{}),
    ...(earlier?{previous_roles:earlier}:{}),
    ...(action==='calculation'?{calculation_role:calculationRole||null,calculation_profile:calculationProfile}:{}),
   },signal);
   const result=await (action==='accounting'?verifySourceAccounting(raw,symbol,cik):
    action==='inline'?verifyInlineAudit(raw,symbol,cik):action==='calculation'?
      verifyCalculationPacket(raw,symbol,cik):verifyStatementComparison(raw,symbol,cik));
   if(!signal.aborted){
    if(result.collection_sha256!==collection)throw Error('Filing analysis selection changed');
    const admitted=result.schema==='gig.backend.company_source_accounting.v1'?[result]:
     result.schema==='gig.backend.statement_vintage_comparison.v1'?result.entries:[];
    for(const [index,entry] of admitted.entries()){
     const expected=index===0&&earlier?earlier:bindings;
     for(const [kind,section] of Object.entries(entry.accounting.statements)){
      const binding=expected[kind],period=binding?.period_selection;
      if(!binding||section.presentation_role!==binding.presentation_role||section.accounting_role!==binding.accounting_role||
         section.calculation_role!==binding.calculation_role||section.calculation_fact_scope!==binding.calculation_fact_scope||
         section.context_scope!==binding.context_scope||
         section.label_language!==binding.label_language||section.period_selection?.start!==period?.start||
         section.period_selection?.end!==period?.end)throw Error('Filing role or period selection changed');
     }
    }
    if(result.schema==='gig.backend.statement_vintage_comparison.v1'){
     if(result.entries.length!==2||result.entries[0].as_of!==previous||result.entries[1].as_of!==asOf||result.form_family!==form){
      throw Error('Filing comparison cutoffs changed');
     }
    }else if(result.as_of!==asOf)throw Error('Filing analysis cutoff changed');
    setPacket(result);
   }
  }catch{
   if(!signal.aborted)setError('Accepted SEC source analysis unavailable for this filing selection.');
  }finally{
   if(active.current===controller){active.current=null;if(!signal.aborted)setPending(null)}
  }
 }
 return <details aria-busy={pending!==null}>
  <summary>Analyze installed SEC originals</summary>
  <p>Accepted filing cutoff <time dateTime={asOf}>{asOf}</time>. Analysis uses the current private cache.</p>
  <form onSubmit={e=>{e.preventDefault();void run('accounting')}}>
   <StatementRoleFields roles={roles} update={updateRoles(setRoles)} disabled={pending!==null}
    presentationRoles={presentationRoles}/>
   <label>Original label language (optional)<input disabled={pending!==null} value={labelLanguage}
    placeholder="en-US" maxLength={44} pattern="[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,4}"
    onChange={event=>setLabelLanguage(event.target.value)}/></label>
   <label><input type="checkbox" checked={undimensioned} disabled={pending!==null}
    onChange={event=>setUndimensioned(event.target.checked)}/>Use only undimensioned contexts for the reporting entity</label>
   <button disabled={pending!==null||!Object.values(roles).some(row=>row?.presentation_role)}>Analyze statement roles</button>
  </form>
  <button disabled={pending!==null} onClick={()=>void run('inline')}>Analyze original inline source</button>
  <label>Earlier acceptance cutoff<input disabled={pending!==null} maxLength={40} value={previous}
   onChange={e=>setPrevious(e.target.value)} placeholder="2024-02-10T12:00:00Z"/></label>
  <label><input type="checkbox" checked={separateEarlierRoles} disabled={pending!==null}
   onChange={e=>setSeparateEarlierRoles(e.target.checked)}/>Designate different roles for the earlier filing</label>
  {separateEarlierRoles&&<section aria-label="Earlier filing roles">
   <StatementRoleFields roles={earlierRoles} update={updateRoles(setEarlierRoles)} disabled={pending!==null}/>
  </section>}
  <button disabled={pending!==null||!previous||!Object.values(roles).some(row=>row?.presentation_role)||
    separateEarlierRoles&&!Object.values(earlierRoles).some(row=>row?.presentation_role)}
   onClick={()=>void run('comparison')}>Compare filing cutoffs</button>
  <form onSubmit={e=>{e.preventDefault();void run('calculation')}}>
   <label>Exact calculation role (optional)<input disabled={pending!==null} value={calculationRole}
    onChange={e=>setCalculationRole(e.target.value)} maxLength={512}/></label>
   <label>Calculation profile<select disabled={pending!==null} value={calculationProfile}
    onChange={e=>setCalculationProfile(e.target.value)}>
    <option value="exact">Signed-unit relationships</option>
    <option value="decimal-weights">Original decimal weights</option>
    <option value="effective-explicit">Effective explicit dimensions without defaults</option>
    <option value="effective-defaults">Effective explicit dimensions with source-backed defaults</option>
    <option value="effective-participants">Exact calculation participants with applicable dimensions</option>
   </select></label>
   <button disabled={pending!==null}>Analyze calculation relationships</button>
  </form>
  {pending==='comparison'?<p role="status">Comparing installed filing vintages…</p>:
      pending==='calculation'?<p role="status">Binding exact calculation intervals to the installed source…</p>:
   pending&&<SourceImportFeedback kind={pending} busy error=""/>}
  {error&&<p role="alert">{error}</p>}
  {packet?.schema==='gig.backend.company_source_accounting.v1'&&<SourceAccountingView packet={packet}/>}
  {packet?.schema==='gig.backend.company_inline_source_audit.v1'&&<InlineAuditView packet={packet}/>}
  {packet?.schema==='gig.backend.statement_vintage_comparison.v1'&&<StatementComparisonView packet={packet}/>}
  {packet&&'rounding_mode' in packet&&<SourceCalculationView packet={packet}/>}
 </details>;
}

export function SourceImportFeedback({kind,busy,error}:{kind:Kind;busy:boolean;error:string}){return <>{busy&&<p role="status">{kind==='accounting'?'Validating original-source accounting bindings…':'Validating inline-set receipts and source identities…'}</p>}{error&&<p role="alert">{error}</p>}</>}

function Confidence(){return <p>Source confidence: supplied original audit receipt. When a receipt is available, the backend reports reconstruction of supplied originals. This browser validates the export contract and source bindings; it does not validate original XML bytes or independently authenticate the issuer. Complete financial statements, complete history and full standards conformance are not established.</p>}
function Cutoff({packet}:{packet:{as_of:string;cutoff_ns:string;collection_sha256:string}}){return <><p>Exact acceptance cutoff: <time dateTime={packet.as_of}>{packet.as_of}</time> · nanoseconds <code>{packet.cutoff_ns}</code></p><p>Collection SHA-256: <code>{packet.collection_sha256}</code></p></>}
type Accounting=SourceAccountingPacket['accounting'];
type Statements=Accounting['statements'];
type Row=Statements[keyof Statements]['periods'][number]['rows'][number];

export function SourceAccountingView({packet}:{packet:SourceAccountingPacket}){
 const a=packet.accounting;
 const audit=a.accounting_report?.source_audit;
 return <section aria-label="Admitted source-accounting evidence"><h5>Source-accounting evidence · {packet.status}</h5><Confidence/><Cutoff packet={packet}/>
  <p role="status">{packet.reason??'Supported supplied-source accounting views'} · no missing values are filled and no contradictory reported fact is selected.</p>
  {a.source_filing&&<details><summary>Filing and original-source identities</summary><p>{a.source_filing.form} · filed {a.source_filing.filed} · accession {a.source_filing.accession}</p><p>Accepted {a.source_filing.accepted_at??'unavailable'} · received {a.source_filing.received_at??'unavailable'} · origin {a.source_filing.origin}</p><p>Original source SHA-256: <code>{a.source_filing.source_sha256}</code></p><p>Original parsed SHA-256: <code>{a.original_parsed_sha256??'unavailable'}</code></p><p>Admitted parsed SHA-256: <code>{a.admitted_parsed_sha256??'unavailable'}</code></p><p>Original DTS SHA-256: <code>{a.dts_sha256??'unavailable'}</code></p></details>}
  {audit&&'inline_documents'in audit&&<details><summary>Original inline filing documents</summary>
   {audit.inline_documents.map(doc=><p key={doc.uri}>{doc.uri} · <code>{doc.source_sha256}</code></p>)}
  </details>}
  <ReportedPeriods contexts={packet.source?.contexts}/>
  <ReportLinkbases graph={packet.dts}/>
  {packet.source?.document_set?.numeric_nesting&&<p>{packet.source.document_set.numeric_nesting.edges.length} original inline numeric nesting relationships. Each tag retains its own concept, context and accuracy.</p>}
  {packet.source?.document_set?.footnotes&&<details><summary>Original inline filing footnotes</summary>
   <ul>{packet.source.document_set.footnotes.notes.map(note=><li key={note.id}>
    <p lang={note.language}>{note.title&&<strong>{note.title} · </strong>}{note.text}</p>
    <details><summary>Referenced original facts and document segments</summary>
     {packet.source!.document_set!.footnotes!.relationships.filter(arc=>arc.footnote_id===note.id).map(arc=><p key={arc.source_fact_id}>
      Fact <code>{arc.source_fact_id}</code> · relationship {arc.source.document_uri} · node {arc.source.node_ordinal}</p>)}
     {note.segments.map(segment=><p key={segment.document_uri+':'+segment.node_ordinal}>{segment.document_uri} · node {segment.node_ordinal} · <code>{segment.document_sha256}</code></p>)}
    </details></li>)}</ul>
  </details>}
  {a.accounting_report?.excluded_source_content&&<details><summary>Other taxonomy relationships</summary>
   <ul>{a.accounting_report.excluded_source_content.map(entry=><li key={JSON.stringify([entry.source_uri,entry.kind])}>{entry.count} {entry.kind} · {entry.source_uri} · <code>{entry.source_sha256}</code></li>)}</ul>
  </details>}
  {a.lineage&&<details><summary>Explicit supplied amendment lineage · {a.lineage.status}</summary><p>Each supplied source remains separate. No additive amendment filling or complete-history claim.</p>{a.lineage.sources.map(s=><p key={s.source.accession}>{s.source.accession} · accepted {s.source.accepted_at??'unavailable'} · original <code>{s.source.source_sha256}</code> · admitted parsed <code>{s.parsed_sha256}</code></p>)}</details>}
  {Object.entries(a.statements).map(([kind,statement])=><section key={kind} aria-label={`${kind.replaceAll('_',' ')} source view`}><h6>{kind.replaceAll('_',' ')} · {statement.status}</h6><p>Caller-designated presentation role: {statement.presentation_role??'unavailable'} · accounting relationship role: {statement.accounting_role??'unavailable'}</p>{statement.calculation_role&&<p>Calculation role {statement.calculation_role} · {statement.calculation_role_status==='SOURCE_ROLE_PRESENT'?'present in filing':'unavailable in selected filing'}</p>}{statement.calculation_fact_scope&&<p>Calculation checks include matching reported facts from the original role outside the presentation rows.</p>}{statement.context_scope&&<p>Undimensioned reporting-entity contexts · {statement.excluded_context_fact_count} out-of-scope facts retained in the original filing.</p>}{statement.period_selection&&<p>Selected period {statement.period_selection.start?`${statement.period_selection.start} to `:''}{statement.period_selection.end}{statement.period_selection.start?'':' (instant)'}</p>}{statement.reason&&<p role="status">{statement.reason==='EXACT_PERIOD_NOT_REPORTED'?'The selected filing has no in-scope facts for this exact period.':statement.reason}</p>}
   {statement.periods.map((period,index)=><section key={index} aria-label={`${kind.replaceAll('_',' ')} period ${index+1}`}><p><strong>Exact reported period: {period.start??'Instant'} → {period.end}</strong></p>
    <div role="region" aria-label={`${kind.replaceAll('_',' ')} source-accounting table ${index+1}`} tabIndex={0} style={{overflowX:'auto'}}><table><caption>Original source facts and explicit relationship classifications; incomplete statement</caption><thead><tr><th scope="col">Source concept</th><th scope="col">Reported value and status</th><th scope="col">Units and source evidence</th></tr></thead><tbody>{period.rows.map(row=><AccountingRow key={row.concept} row={row} label={statement.labels?.[row.concept]}/>)}</tbody></table></div>
    {period.calculations.length>0&&<details><summary>Exact source calculation intervals</summary><p>Diagnostics retain missing inputs and original aspects; they do not select reported values or certify accounting validity.</p>{period.calculations.map((check,i)=><div key={i}><p>{check.parent??'Network'} · {check.calculation?.status??check.status??'unavailable'}</p>{check.calculation&&<><p>Context <code>{check.context_sha256}</code> · unit <code>{check.unit_sha256}</code></p><ExactInterval label="Parent enclosure" interval={check.calculation.parent_interval}/><ExactInterval label="Weighted-sum enclosure" interval={check.calculation.weighted_sum_interval}/><ExactInterval label="Residual enclosure" interval={check.calculation.residual_interval}/></>}</div>)}</details>}
   </section>)}
  </section>)}
 </section>;
}

type OriginalContexts=NonNullable<SourceAccountingPacket['source']>['contexts'];
function ReportedPeriods({contexts}:{contexts?:OriginalContexts}){
 const periods=Object.entries(contexts??{}).flatMap(([id,context])=>context.reported_period?
  [{id,source:context.reported_period,calendar:context.period}]:[]);
 if(!periods.length)return null;
 return <details><summary>Original midnight reporting periods</summary>
  <ul>{periods.map(({id,source,calendar})=><li key={id}>
   <code>{id}</code> · {source.start===null?source.end:`${source.start} to ${source.end}`} · calendar {calendar.start===null?calendar.end:`${calendar.start} to ${calendar.end}`}
  </li>)}</ul>
 </details>;
}

function ReportLinkbases({graph}:{graph:SourceAccountingPacket['dts']}){
 const references=graph?.inline_linkbase_references??graph?.instance_linkbase_references;
 if(!references?.length)return null;
 const originals=new Map(graph?.documents.map(document=>[document.uri,document.sha256]));
 return <details><summary>Report-authored linkbase references</summary>
  <ol>{references.map((reference,i)=><li key={i}>
   <p>{reference.role??'Linkbase with no declared role restriction'} · {reference.uri}</p>
   <p>Original href {reference.href} · source node {reference.source_ordinal} · taxonomy receipt <code>{originals.get(reference.uri)}</code></p>
  </li>)}</ol>
 </details>;
}

function AccountingRow({row,label}:{row:Row;label?:StatementLabel}){return <tr><th scope="row">
 {label?.text&&<div>{label.text}</div>}
 <code>{row.concept}</code>
 {label&&<details><summary>Original taxonomy label · {label.status}</summary>
 <p>{label.role??'No unique preferred label role'}</p>{label.sources.map((source,index)=><p key={index}>
 {source.language} · {source.source_uri} · <code>{source.source_sha256}</code> · resource {source.resource_node_ordinal}</p>)}
 </details>}</th><td><p>{row.status} · {row.value??'Value unavailable'}</p>{row.reason&&<p>{row.reason}</p>}<p>Source equivalence: {row.equivalence_status}</p><p>Source essence concept: {row.essence_concept??'unavailable'}</p></td><td>
 {row.unit?<p>{row.unit.numerator.join(' × ')}{row.unit.denominator.length?' / '+row.unit.denominator.join(' × '):''}</p>:<p>Projected unit unavailable</p>}
 <details><summary>Original declaration and relationship classification</summary><p>{row.classification.basis}</p><p>Declared type {row.classification.declared_type} · period type {row.classification.period_type} · balance {row.classification.balance??'unspecified'}</p><p>Accounting metric unavailable; no GAAP alias inferred.</p>{row.classification.declaration_documents.map(d=><p key={d.uri}>{d.uri} · <code>{d.sha256}</code></p>)}{row.accounting_relationships.map((r,i)=><div key={i}><p>{r.kind==='general-special'?'Taxonomy specialization':r.kind} · {r.role} · {r.from} → {r.to}</p>{r.kind==='general-special'&&<p>The general and specialized concepts retain their own reported facts.</p>}{r.provenance.map((arc,j)=><p key={j}>Original relationship source {arc.source_uri} · <code>{arc.source_sha256}</code></p>)}{r.checks.map((c,j)=><div key={j}><p>Source relationship check: {c.status}</p>{c.source_fact_ids.map(id=><p key={id}>Comparison source fact <code>{id}</code></p>)}{c.essence_facts?.map(f=><p key={f.source_fact_id}>Essence reported value {f.reported_value??'unavailable'} · lexical {f.lexical_value} · source fact <code>{f.source_fact_id}</code></p>)}{c.alias_facts?.map(f=><p key={f.source_fact_id}>Alias reported value {f.reported_value??'unavailable'} · lexical {f.lexical_value} · source fact <code>{f.source_fact_id}</code></p>)}</div>)}</div>)}</details>
 <details><summary>{row.facts.length} original reported fact reference(s)</summary>{row.facts.length===0&&<p>No reported source fact. Missing values remain unavailable.</p>}{row.facts.map(f=><p key={f.source_fact_id}><code>{f.source_fact_id}</code> · context {f.context_ref} · unit {f.unit_ref??'unavailable'} · lexical <span>{f.lexical_value||'(empty)'}</span> · nil {f.nil?'true':'false'} · decimals {f.decimals??'unspecified'} · precision {f.precision??'unspecified'} · context SHA <code>{f.context_sha256}</code> · unit SHA <code>{f.unit_sha256??'unavailable'}</code></p>)}{row.numeric_facts.map(f=><p key={f.source_fact_id}>Source numeric value {f.value??'unavailable'} · fact <code>{f.source_fact_id}</code> · original lexical {f.original_lexical_value}</p>)}</details>
 </td></tr>}

type Enclosure={lower:{numerator:string;denominator:string};upper:{numerator:string;denominator:string};lower_closed:boolean;upper_closed:boolean};
function ExactInterval({label,interval}:{label:string;interval:Enclosure|null}){return interval?<p>{label}: {interval.lower_closed?'[':'('}{interval.lower.numerator}/{interval.lower.denominator}, {interval.upper.numerator}/{interval.upper.denominator}{interval.upper_closed?']':')'} · exact rational endpoints</p>:<p>{label}: unavailable</p>}

export function InlineAuditView({packet}:{packet:InlineAuditPacket}){
 const r=packet.receipt;
 return <section aria-label="Admitted original-inline audit evidence"><h5>Original-inline audit evidence · {packet.status}</h5><Confidence/><Cutoff packet={packet}/><p role="status">{packet.reason??'Supplied original-source reconstruction receipt admitted'}</p>
 {packet.lineage&&<details><summary>Supplied filing lineage · {packet.lineage.status}</summary>{packet.lineage.sources.map(s=><p key={s.source.accession}>{s.source.form} · accession {s.source.accession} · accepted {s.source.accepted_at??'unavailable'} · filing source identity <code>{s.source.source_sha256}</code></p>)}<p>Sources remain separate; no complete-history or additive amendment claim.</p></details>}
 {r?.namespace_import_locations&&<details><summary>Explicit schema import locations</summary>
  <dl>{Object.entries(r.namespace_import_locations).map(([namespace,uri])=>
   <div key={namespace}><dt>{namespace}</dt><dd>{uri}</dd></div>)}</dl>
 </details>}
 {r&&<><p>{r.status} · origin {r.origin}</p><p>Transformation profile: {r.transformation_profile??'Legacy default (no selected profile)'} · embedded profile: {r.embedded_profile??'Legacy default (no selected profile)'}</p>{r.inline_target&&<p>Inline target {r.inline_target.name||'Default'}</p>}
 {r.fraction_scope&&<p>Original fraction facts retained: {r.fraction_scope.count} · OIM {r.fraction_scope.oim_error} · receipt {r.fraction_scope.sha256}</p>}
 <details><summary>Original set, parse, DTS and receipt identities</summary><p>Document-set SHA-256: <code>{r.document_set_sha256}</code></p><p>Original parsed SHA-256: <code>{r.parsed_sha256}</code></p><p>Admitted parsed SHA-256: <code>{packet.admitted_parsed_sha256??'unavailable'}</code></p><p>Original DTS SHA-256: <code>{r.dts_sha256}</code></p><p>Audit receipt SHA-256: <code>{r.sha256}</code></p><p>Accepted acquisition-manifest SHA-256: <code>{r.acquisition_manifest_sha256??'unavailable'}</code></p><p>{r.acquisition_manifest_sha256?'Authored acquisition order is bound to the separately retained accepted manifest identity.':'No accepted acquisition-order claim supplied. Supplied input order alone is not accepted acquisition intent.'}</p></details>
 <details><summary>Original document ordering</summary><p>Supplied audit input order is recorded separately from canonical parsed order.</p><ol aria-label="Supplied original document order">{r.supplied_document_order.map(u=><li key={u}>{u}</li>)}</ol><p>Canonical parsed URI order; original facts and continuation segments retain their source references.</p><ol aria-label="Canonical parsed document order">{r.parsed_document_order.map(u=><li key={u}>{u}</li>)}</ol></details>
 <div role="region" aria-label="Inline original receipt table" tabIndex={0} style={{overflowX:'auto'}}><table><caption>Every original document receipt; hashes establish supplied-byte identity, not issuer authentication</caption><thead><tr><th scope="col">Original URI and hash</th><th scope="col">Accepted and received</th><th scope="col">Processing-reference digest</th></tr></thead><tbody>{r.inline_documents.map(d=><tr key={d.uri}><th scope="row">{d.uri}<p><code>{d.source_sha256}</code></p></th><td><p>Accepted {d.accepted_at??'unavailable'}</p><p>Received {d.received_at??'unavailable'}</p></td><td><code>{d.permission_reference_sha256??'No processing reference (authored source)'}</code></td></tr>)}</tbody></table></div>
 {r.footnotes&&<p>{r.footnotes.notes} original linked inline footnotes · {r.footnotes.relationships} fact relationships · <code>{r.footnotes.sha256}</code></p>}
 {r.numeric_nesting&&<p>{r.numeric_nesting.relationships} original inline numeric nesting relationships · <code>{r.numeric_nesting.sha256}</code></p>}
 <details><summary>Taxonomy originals and source references</summary>{r.taxonomy_documents.map(d=><p key={d.uri}>{d.uri} · <code>{d.sha256}</code></p>)}<p>{r.source_fact_ids.length} original fact reference(s); no facts synthesized.</p>{r.source_fact_ids.map(id=><p key={id}>Fact <code>{id}</code></p>)}{Object.entries(r.source_context_sha256s).map(([id,sha])=><p key={id}>Context {id} · <code>{sha}</code></p>)}{Object.entries(r.source_unit_sha256s).map(([id,sha])=><p key={id}>Unit {id} · <code>{sha}</code></p>)}</details>
 {r.limitations.map(limit=><p key={limit}>{limit}</p>)}</>}
 </section>;
}
