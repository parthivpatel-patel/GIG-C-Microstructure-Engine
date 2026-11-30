import {xbrlUnitMeasures} from './xbrlUnits.ts';
/** Private original-source exports. Integrity and semantic checks are not issuer authentication. */
import {verifyXbrlDigest,verifyXbrlValueDigest} from './xbrlStatements.ts';
import {acceptanceNanoseconds} from './acceptanceContract.ts';
import {verifyAccountingSourceChecks,accountingNumericValue} from './sourceAccountingChecks.ts';
import {MAX_OFFLINE_BYTES} from './offlineJson.ts';
import {inlineTraceValue,scalarTransformationProfile} from './inlineTransforms.ts';
import type {InlineTraceValue} from './inlineTransforms.ts';
export const MAX_SOURCE_ACCOUNTING_BYTES=1024*1024;
export const MAX_SOURCE_ACCOUNTING_NODES=160000;
export type Rational={numerator:string;denominator:string};
export type Bounds={lower:Rational;upper:Rational;lower_closed:boolean;upper_closed:boolean};
type Unit={numerator:string[];denominator:string[];semantic_sha256:string};
type Period={kind:string;start:string|null;end:string|null};
type Context={reported_period?:{start:string|null;end:string};issuer_cik:string;period:Period;dimensions:unknown[];opaque_segment:unknown[];identifier_lexical:string;semantic_sha256:string};
export type SourceFact={source_fact_id:string;concept:string;context_ref:string;context_sha256:string;unit_ref:string|null;unit_sha256:string|null;lexical_value:string;value:string|null;nil:boolean;decimals:string|null;precision:string|null;admission:string;[key:string]:unknown};
type SourceFiling={source_url?:string|null;accession:string;issuer_cik:string;form:string;filed:string;accepted_at:string|null;received_at:string|null;amends_accession:string|null;source_sha256:string;origin:string};
type Lineage={issuer_cik:string;collection_sha256:string;as_of:string;cutoff_ns:string;selected_accession:string;status:string;complete_history:false;sources:{source:SourceFiling;parsed_sha256:string}[];links:unknown[];sha256:string};
type Provenance={source_uri:string;source_sha256:string;[key:string]:unknown};
type CheckMember={source_fact_id:string;reported_value:string|null;lexical_value:string;[key:string]:unknown};
type RelationCheck={status:string;context_sha256?:string;source_fact_ids:string[];standards_value_equality_established?:boolean;essence_facts?:CheckMember[];alias_facts?:CheckMember[];[key:string]:unknown};
type AccountingRelation={kind:string;role:string;from:string;to:string;declaration_constraints:unknown;checks:RelationCheck[];provenance:Provenance[]};
export type AccountingRow={concept:string;status:string;reason:string|null;value:string|null;unit:Unit|null;facts:SourceFact[];numeric_facts:{source_fact_id:string;value:string|null;original_lexical_value:string;context_sha256:string;unit_sha256:string|null}[];classification:{basis:string;concept:string;declared_type:string|null;period_type:string|null;balance:string|null;accounting_metric:null;declaration_documents:{uri:string;sha256:string}[]};essence_concept:string|null;equivalence_status:string;accounting_relationships:AccountingRelation[]};
type MathCheck={status:string;reason:string|null;parent_interval:Bounds|null;weighted_sum_interval:Bounds|null;residual_interval:Bounds|null;source_fact_ids:string[];terms:{concept:string;weight:Rational;source_fact_ids:string[];weighted_interval:Bounds}[];[key:string]:unknown};
type Calculation={weight_profile?:string;parent?:string;context_sha256?:string;identifier_lexical?:string;unit_sha256?:string;calculation?:MathCheck;relationship_provenance?:Provenance[][];status?:string;issues?:string[]};
export type StatementLabel={status:string;role:string|null;text:string|null;
 sources:{text:string;language:string;role:string;source_uri:string;source_sha256:string;arc_node_ordinal:number;resource_node_ordinal:number}[]};
export const ORIGINAL_CALCULATION_FACTS='ORIGINAL_CALCULATION_ROLE_PARTICIPANTS';
type Section={calculation_fact_scope?:typeof ORIGINAL_CALCULATION_FACTS;period_selection?:{start:string|null;end:string};label_language?:string;labels?:Record<string,StatementLabel>;calculation_role?:string;calculation_role_status?:'SOURCE_ROLE_PRESENT'|'SOURCE_ROLE_NOT_IN_SELECTED_FILING';context_scope?:'UNDIMENSIONED_REPORT_ENTITY';excluded_context_fact_count?:number;presentation_role:string|null;accounting_role:string|null;status:string;reason:string|null;periods:{start:string|null;end:string;rows:AccountingRow[];calculations:Calculation[]}[];relationships:Arc[]};
type Arc={from:string;to:string;preferred_label?:string|null;weight?:Rational;provenance:Provenance[];[key:string]:unknown};
type AccountingNetwork={kind:string;role:string;arcrole:string;arcs:(Arc&{checks:RelationCheck[];declaration_constraints:unknown})[];[key:string]:unknown};
type Audit={namespace_import_locations?:Record<string,string>;embedded_profile:string|null;schema:string;status:string;profile:string;parsed_sha256:string;dts_sha256:string;source_sha256:string;source_fact_ids:string[];source_context_sha256s:Record<string,string>;source_unit_sha256s:Record<string,string>;provider_requested:false;independent_source_authentication:false;documents:{uri:string;sha256:string}[];sha256:string};
type Accounting={schema:string;instrument:{symbol:string;cik:string|null};as_of:string;cutoff_ns:string;form_family:string;collection_sha256:string;status:string;reason:string|null;source_filing:SourceFiling|null;admitted_parsed_sha256:string|null;original_parsed_sha256:string|null;dts_sha256:string|null;lineage:Lineage|null;accounting_report:null|{schema:string;profile:string;source_filing:SourceFiling;parsed_sha256:string;dts_sha256:string;source_audit:Audit|InlineReceipt;excluded_source_content?:{source_uri:string;source_sha256:string;kind:string;count:number}[];complete_definition_scope:true;networks:AccountingNetwork[];gaap_aliases_inferred:false;facts_inferred:false;provider_requested:false;selected_reported_value:null;sha256:string};statements:Record<string,Section>;complete_statements:false;complete_history:false;policy:string;read_only:true;provider_requested:false;sha256:string};
type InlineSegment={document_uri:string;document_sha256:string;node_ordinal:number;id:string|null};
type InlineFractionScope={status:'RETAINED_EXACT_SOURCE_FRACTIONS';count:number;sha256:string;oim_error:'xbrlxe:unsupportedFraction'};
type InlineTarget={name:string;root_id:string|null;references:InlineSegment[]};
export type InlineFootnote={id:string;language:string;title:string|null;text:string;role:string;segments:InlineSegment[]};
type InlineFootnotes={schema:string;arcrole:string;link_role:string;notes:InlineFootnote[];
 relationships:{source_fact_id:string;footnote_id:string;order:string|null;source:InlineSegment}[];sha256:string};
type InlineFootnoteSummary={sha256:string;notes:number;relationships:number};
type InlineNestingSummary={sha256:string;relationships:number};
type InlineNesting={schema:string;edges:{parent:number;child:number}[]};
type LinkbaseRef={href:string;role:string|null;source_ordinal:number};
type InlineLinkbaseRef=LinkbaseRef&{uri:string;document_uri:string;document_sha256:string};
type Parsed={linkbase_references?:LinkbaseRef[];schema:string;document_set?:{target?:InlineTarget;footnotes?:InlineFootnotes;numeric_nesting?:InlineNesting;linkbase_references?:InlineLinkbaseRef[];schema:string;sha256:string;profile:string;transformation_profile?:string;
 documents:{uri:string;source:SourceFiling&{permission_reference_sha256:string|null}}[];
 facts:(InlineTraceValue&{expanded_concept:string;segments:InlineSegment[]})[]};source:SourceFiling;origin:string;contexts:Record<string,Context>;units:Record<string,Unit>;facts:SourceFact[];unsupported_nodes:unknown[];canonical_sha256:string;[key:string]:unknown};
type Declaration={type:string|null;period_type:string|null;balance:string|null;abstract:boolean;nillable:boolean;substitution_group:string|null};
type DtsEdge={kind:string;from:string;to:string;fragment?:string;role_uri?:string};
type Graph={inline_target?:InlineTarget;discovery_edges?:DtsEdge[];inline_linkbase_references?:InlineLinkbaseRef[];instance_uri?:string;instance_linkbase_references?:(LinkbaseRef&{uri:string})[];namespace_import_locations?:Record<string,string>;schema:string;origin:string;instance_sha256?:string;document_set_sha256?:string;original_inline_documents?:{uri:string;source_sha256:string}[];permission_reference_sha256s?:(string|null)[];canonical_sha256:string;structural_closure:boolean;unresolved:unknown[];documents:{uri:string;sha256:string;kind:string}[];concepts:Record<string,{declaration:Declaration;source_documents:string[]}>;type_declarations?:Record<string,{declaration:{base:string|null;unsupported:unknown[];facets:{kind:string;value:string}[]}}>;definition:{role:string;source_uri:string;arcs:{from:string;to:string;source_uri:string;kind?:string}[]}[];effective_relationships:{sha256:string;profile:string;networks:{kind:string;role:string;usable:boolean;arcs:Arc[];roots:string[];issues:string[]}[]};[key:string]:unknown};
type Confidence={basis:'SUPPLIED_ORIGINAL_AUDIT_RECEIPT';independent_issuer_authentication:false;browser_original_xml_validation:false};
type Header={instrument:{symbol:string;cik:string|null};as_of:string;cutoff_ns:string;collection_sha256:string;status:string;reason:string|null;source_confidence:Confidence;read_only:true;provider_requested:false;sha256:string};
export type SourceAccountingPacket=Header&{schema:'gig.backend.company_source_accounting.v1';accounting:Accounting;source:Parsed|null;dts:Graph|null};
export type InlineReceipt={fraction_scope?:InlineFractionScope;inline_target?:InlineTarget;footnotes?:InlineFootnoteSummary;numeric_nesting?:InlineNestingSummary;namespace_import_locations?:Record<string,string>;schema:string;profile:string;status:string;origin:string;parsed_sha256:string;dts_sha256:string;document_set_sha256:string;transformation_profile:string|null;embedded_profile:string|null;acquisition_manifest_sha256:string|null;supplied_document_order:string[];parsed_document_order:string[];inline_documents:{uri:string;source_sha256:string;received_at:string|null;accepted_at:string|null;permission_reference_sha256:string|null}[];source_fact_ids:string[];source_context_sha256s:Record<string,string>;source_unit_sha256s:Record<string,string>;taxonomy_documents:{uri:string;sha256:string}[];provider_requested:false;independent_source_authentication:false;limitations:string[];sha256:string};
export type InlineAuditPacket=Header&{schema:'gig.backend.company_inline_source_audit.v1';form_family:string;lineage:Lineage|null;admitted_parsed_sha256:string|null;parsed_sha256:string|null;dts_sha256:string|null;receipt:InlineReceipt|null};
function bad():never{throw Error('Invalid original-source financial intelligence export')}
const hash=(v:unknown):v is string=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v);
const date=(v:unknown):v is string=>typeof v==='string'&&/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(v)&&Number(v.slice(0,4))>0&&Number.isFinite(Date.parse(v))&&new Date(v).toISOString().startsWith(v);

function projectedCalendarEndpoint(lexical:unknown,end:boolean){
 if(date(lexical))return lexical;
 if(typeof lexical!=='string')return bad();
 const match=/^([0-9]{4}-[0-9]{2}-[0-9]{2})T00:00:00(?:\.0{1,18})?$/.exec(lexical);
 if(!match||!date(match[1]))return bad();
 if(!end)return match[1];
 const day=new Date(Date.parse(match[1])-86400000).toISOString().slice(0,10);
 if(!date(day))return bad();
 return day;
}
function admitReportedPeriod(context:Context){
 const raw=context.reported_period,period=context.period;
 if(raw===undefined)return;
 if(!raw||Object.keys(raw).sort().join(',')!=='end,start'||
    ![raw.start,raw.end].some(token=>typeof token==='string'&&token.includes('T'))||
    !['instant','duration'].includes(period.kind)||
    (period.kind==='instant'?raw.start!==null:projectedCalendarEndpoint(raw.start,false)!==period.start)||
    projectedCalendarEndpoint(raw.end,true)!==period.end)bad();
}
const qname=(v:unknown):v is string=>typeof v==='string'&&/^\{[^{}]{1,512}\}[A-Za-z_][A-Za-z0-9_.-]{0,127}$/.test(v);
function canonical(x:unknown):string{if(x===null||typeof x!=='object')return JSON.stringify(x);if(Array.isArray(x))return '['+x.map(canonical).join(',')+']';return '{'+Object.keys(x).sort().map(k=>JSON.stringify(k)+':'+canonical((x as Record<string,unknown>)[k])).join(',')+'}'}
const equal=(a:unknown,b:unknown)=>{if(canonical(a)!==canonical(b))bad()};
async function identity(x:object,key='sha256'){const r=x as Record<string,unknown>;if(!hash(r[key]))bad();const body={...r};delete body[key];await verifyXbrlDigest({...body,sha256:r[key]})}
function bounded(raw:unknown,maxBytes:number,maxNodes:number){
 const pending:[unknown,number][]=[[raw,0]];
 let nodes=0;
 while(pending.length){
  const [v,depth]=pending.pop()!;
  if(++nodes>maxNodes||depth>32)bad();
  if(typeof v==='string'&&v.length>16384)bad();
  if(typeof v==='number'&&(!Number.isSafeInteger(v)||Object.is(v,-0)))bad();
  if(v&&typeof v==='object'){
   if(!Array.isArray(v)&&Object.getPrototypeOf(v)!==Object.prototype)bad();
   const children=Object.values(v);
   if(nodes+pending.length+children.length>maxNodes)bad();
   for(const child of children)pending.push([child,depth+1]);
  }else if(v!==null&&!['string','number','boolean'].includes(typeof v))bad();
 }
 if(new TextEncoder().encode(canonical(raw)).length>maxBytes)bad();
}
async function header(raw:unknown,symbol:string,cik:string|null,accounting=false){
 bounded(raw,accounting?MAX_SOURCE_ACCOUNTING_BYTES:MAX_OFFLINE_BYTES,accounting?MAX_SOURCE_ACCOUNTING_NODES:40000);
 const p=raw as Header;if(!p||p.instrument?.symbol!==symbol||!cik||p.instrument.cik!==cik||!hash(p.collection_sha256)||!['AVAILABLE','PARTIAL','UNAVAILABLE'].includes(p.status)||p.read_only!==true||p.provider_requested!==false||p.reason!==null&&typeof p.reason!=='string'||p.status==='AVAILABLE'&&p.reason!==null||acceptanceNanoseconds(p.as_of).toString()!==p.cutoff_ns)bad();equal(p.source_confidence,{basis:'SUPPLIED_ORIGINAL_AUDIT_RECEIPT',independent_issuer_authentication:false,browser_original_xml_validation:false});await identity(p)}
async function lineage(l:Lineage|null,p:Header,source:SourceFiling|null,admitted:string|null){
 if(!l){if(source)bad();return}await identity(l);if(l.issuer_cik!==p.instrument.cik||l.collection_sha256!==p.collection_sha256||l.as_of!==p.as_of||l.cutoff_ns!==p.cutoff_ns||l.complete_history!==false||!Array.isArray(l.sources)||l.sources.length>32||!['SUPPLIED_CHAIN_RESOLVED','UNRESOLVED'].includes(l.status)||!Array.isArray(l.links))bad();
 const seen=new Set<string>();for(let i=0;i<l.sources.length;i++){const s=l.sources[i],f=s.source,next=l.sources[i+1]?.source;if(!hash(s.parsed_sha256)||!hash(f.source_sha256)||f.issuer_cik!==p.instrument.cik||!date(f.filed)||f.filed>new Date(Number(BigInt(p.cutoff_ns)/1000000n)).toISOString().slice(0,10)||!['10-K','10-K/A','10-Q','10-Q/A'].includes(f.form)||!['HISTORICAL_SYNTHETIC','OBSERVED_OFFICIAL_RESPONSE'].includes(f.origin)||!/^\d{10}-\d{2}-\d{6}$/.test(f.accession)||!f.accepted_at||acceptanceNanoseconds(f.accepted_at)>BigInt(p.cutoff_ns)||seen.has(f.accession))bad();seen.add(f.accession);if(f.received_at!==null)acceptanceNanoseconds(f.received_at);if(next&&(!f.form.endsWith('/A')||f.amends_accession!==next.accession||acceptanceNanoseconds(next.accepted_at!)>acceptanceNanoseconds(f.accepted_at)||next.form.replace(/\/A$/,'')!==f.form.replace(/\/A$/,'')))bad();if(!next&&l.status==='SUPPLIED_CHAIN_RESOLVED'&&(f.form.endsWith('/A')||f.amends_accession!==null))bad()}
 equal(l.links,l.sources.filter(v=>v.source.form.endsWith('/A')&&v.source.amends_accession!==null).map(v=>({from_accession:v.source.accession,to_accession:v.source.amends_accession,basis:'EXPLICIT_SOURCE_MANIFEST'})));if(l.sources.length&&l.selected_accession!==l.sources[0].source.accession)bad();
 if(source){if(l.selected_accession!==source.accession||p.status!=='UNAVAILABLE'&&l.status!=='SUPPLIED_CHAIN_RESOLVED'||!l.sources.length)bad();equal(l.sources[0].source,source);if(admitted!==null&&l.sources[0].parsed_sha256!==admitted)bad()}
}
type Q=[bigint,bigint];
function rational(n:bigint,d=1n):Q{if(d<=0n)bad();let x=n<0n?-n:n,y=d;while(y){const t=x%y;x=y;y=t}return x?[n/x,d/x]:[0n,1n]}
const cmp=(a:Q,b:Q)=>a[0]*b[1]-b[0]*a[1];const plus=(a:Q,b:Q)=>rational(a[0]*b[1]+b[0]*a[1],a[1]*b[1]);
function number(v:string):Q{if(typeof v!=='string'||v.length>80||! /^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)$/.test(v))bad();const negative=v.startsWith('-'),[whole,part='']=v.replace(/^[+-]/,'').split('.');return rational(BigInt((whole||'0')+part)*(negative?-1n:1n),10n**BigInt(part.length))}
function read(r:Rational):Q{if(!r||! /^-?[0-9]{1,512}$/.test(r.numerator)||! /^[0-9]{1,256}$/.test(r.denominator))bad();return rational(BigInt(r.numerator),BigInt(r.denominator))}
type B=[Q,Q];const serial=(b:B):Bounds=>({lower:{numerator:String(b[0][0]),denominator:String(b[0][1])},upper:{numerator:String(b[1][0]),denominator:String(b[1][1])},lower_closed:true,upper_closed:true});
function point(fs:SourceFact[],values:Map<string,string|null>):B|null{if(!fs.length)return null;let result:B|null=null;for(const f of fs){const v=values.get(f.source_fact_id);if(v==null||f.precision!==null||f.decimals===null)return null;const n=number(v);let b:B;if(f.decimals==='INF')b=[n,n];else{if(!/^-?(?:0|[1-9][0-9]{0,2})$/.test(f.decimals))bad();const d=Number(f.decimals);if(Math.abs(d)>128)return null;const grid:Q=d>=0?rational(1n,10n**BigInt(d)):rational(10n**BigInt(-d));if((n[0]*grid[1])%(n[1]*grid[0])!==0n)return null;const half=rational(grid[0],grid[1]*2n);b=[plus(n,[-half[0],half[1]]),plus(n,half)]}if(result){const lo:Q=cmp(result[0],b[0])>0n?result[0]:b[0],hi:Q=cmp(result[1],b[1])<0n?result[1]:b[1];if(cmp(lo,hi)>0n)return null;result=[lo,hi]}else result=b}return result}
function verifyEmbeddedAccounting(audit:Pick<Audit,'embedded_profile'>, graph:Graph) {
 const profile = audit.embedded_profile;
 if (profile === null) {
  if ('embedded_linkbase_profile' in graph || 'embedded_linkbases' in graph) bad();
  return;
 }
 const containers = graph.embedded_linkbases;
 if (profile !== 'SCHEMA_APPINFO_LINKBASE_V1' || graph.embedded_linkbase_profile !== profile ||
     !Array.isArray(containers) || containers.length > 32) bad();
 const schemas = new Map(graph.documents.filter(doc => doc.kind === 'schema').map(doc => [doc.uri, doc.sha256]));
 const seen = new Set<string>();
 for (const container of containers) {
  if (!container || typeof container !== 'object' ||
      Object.keys(container).sort().join(',') !== 'root_node_ordinal,source_sha256,uri' ||
      !hash(container.source_sha256) || schemas.get(container.uri) !== container.source_sha256 ||
      !Number.isSafeInteger(container.root_node_ordinal) || container.root_node_ordinal < 1 ||
      container.root_node_ordinal > 30000) bad();
  const key = canonical([container.uri, container.root_node_ordinal]);
  if (seen.has(key)) bad();
  seen.add(key);
 }
}

function importLocations(value:Record<string,string>|undefined,uris:Set<string>){
 if(value===undefined)return;
 if(!value||typeof value!=='object'||Array.isArray(value))bad();
 const entries=Object.entries(value);
 if(!entries.length||entries.length>16||new Set(entries.map(([,uri])=>uri)).size!==entries.length||
    entries.some(([namespace,uri])=>namespace.length>512||! /^[A-Za-z][A-Za-z0-9+.-]*:[^\s]+$/.test(namespace)||
     typeof uri!=='string'||!uris.has(uri)))bad();
}
const sourceNcName=/^[A-Za-z_][A-Za-z0-9_.-]{0,127}$/;
const linkbaseRole = /^http:\/\/www\.xbrl\.org\/2003\/role\/(?:calculation|definition|label|presentation|reference)LinkbaseRef$/;
function linkbaseDestination(ref:LinkbaseRef, base:string){
 if(!ref||typeof ref.href!=='string'||ref.href.length>512||
    !/^[A-Za-z0-9._~!$&'()*+,;=:/@-]+$/.test(ref.href)||ref.href.startsWith('//')||
    ref.href.split('/',1)[0].includes(':')&&!/^https?:\/\/[A-Za-z0-9.-]+\//.test(ref.href)||
    ref.role!==null&&(typeof ref.role!=='string'||!linkbaseRole.test(ref.role))||
    !Number.isInteger(ref.source_ordinal)||ref.source_ordinal<2||ref.source_ordinal>30000)return bad();
 try{return new URL(ref.href,base).href;}catch{return bad();}
}
function admitDirectLinkbaseReferences(source:Parsed, graph:Graph) {
 const plain=source.linkbase_references, inline=source.document_set?.linkbase_references;
 const plainBound=graph.instance_linkbase_references, inlineBound=graph.inline_linkbase_references;
 if(plain===undefined&&inline===undefined&&plainBound===undefined&&inlineBound===undefined&&graph.instance_uri===undefined)return;
 const isInline=source.schema==='gig.sec.xbrl.inline_set.v1', instance=graph.instance_uri;
 if(isInline?(plain!==undefined||plainBound!==undefined||instance!==undefined):
    (inline!==undefined||inlineBound!==undefined||typeof instance!=='string'||instance.length>512||
     !/^https:\/\/[A-Za-z0-9.-]+(?:\/[^?#\\]*)?$/.test(instance)||
     source.source.source_url!=null&&source.source.source_url!==instance))return bad();
 const refs=isInline?inline:plain, bound=isInline?inlineBound:plainBound;
 if(!Array.isArray(refs)||refs.length<1||refs.length>16||!Array.isArray(bound)||bound.length!==refs.length)return bad();
 const roles=new Map<string,string>();
 const taxonomy=new Map(graph.documents.map(doc=>[doc.uri,doc.kind]));
 const documents=new Map((source.document_set?.documents??[]).map(row=>[row.uri,row.source.source_sha256]));
 const expected=new Map<string,number>();
 if(!Array.isArray(graph.discovery_edges)||graph.discovery_edges.length>4096)return bad();
 let priorDocument='', ordinal=1;
 for(let i=0;i<refs.length;i++){
  const ref=refs[i], receipt=bound[i];
  if(!ref||!receipt)return bad();
  let document=instance as string;
  if(isInline){
   const original=ref as InlineLinkbaseRef, recorded=receipt as InlineLinkbaseRef;
   document=original.document_uri;
   if(!hash(original.document_sha256)||documents.get(document)!==original.document_sha256||
      recorded.document_uri!==document||recorded.document_sha256!==original.document_sha256||
      original.uri!==recorded.uri||document<priorDocument)return bad();
  }
  const uri=linkbaseDestination(ref,document);
  if(document===priorDocument&&ref.source_ordinal<=ordinal||
     receipt.uri!==uri||receipt.href!==ref.href||receipt.role!==ref.role||receipt.source_ordinal!==ref.source_ordinal||
     taxonomy.get(uri)!=='linkbase')return bad();
  const edge=canonical([document,uri]);
  expected.set(edge,(expected.get(edge)??0)+1);
  if(ref.role!==null&&roles.has(uri)&&roles.get(uri)!==ref.role)return bad();
  if(ref.role!==null)roles.set(uri,ref.role);
  priorDocument=document;
  ordinal=ref.source_ordinal;
 }
 for(const edge of graph.discovery_edges){
  if(!edge||typeof edge.from!=='string'||typeof edge.to!=='string')return bad();
  if(edge.kind==='linkbase'&&(edge.from===instance||documents.has(edge.from))){
   const key=canonical([edge.from,edge.to]), count=expected.get(key)??0;
   if(!count)return bad();
   if(count===1)expected.delete(key);else expected.set(key,count-1);
  }
  if(edge.kind==='linkbase_concept'||edge.kind==='linkbase_role'||edge.kind==='linkbase_arcrole'){
   if(!taxonomy.has(edge.from)||taxonomy.get(edge.to)!=='schema'||
      typeof edge.fragment!=='string'||!sourceNcName.test(edge.fragment)||
      (edge.kind==='linkbase_concept'?edge.role_uri!==undefined:
       typeof edge.role_uri!=='string'||edge.role_uri.length>512||
       !/^[A-Za-z][A-Za-z0-9+.-]*:[^\s]+$/.test(edge.role_uri)))return bad();
  }
 }
 if(expected.size)return bad();

}
async function originals(s:Parsed,g:Graph,cik:string){await identity(s,'canonical_sha256');await identity(g,'canonical_sha256');const inline=s.schema==='gig.sec.xbrl.inline_set.v1';if((inline?g.schema!=='gig.sec.xbrl.dts_set.v1'||g.document_set_sha256!==s.source.source_sha256:s.schema!=='gig.sec.xbrl.instance.v1'||g.schema!=='gig.sec.xbrl.dts.v1'||g.instance_sha256!==s.source.source_sha256)||s.source.issuer_cik!==cik||g.structural_closure!==true||g.unresolved.length||s.unsupported_nodes.length||s.origin!==s.source.origin||g.origin!==s.origin||!Array.isArray(s.facts)||s.facts.length>4096||Object.keys(s.contexts).length>512||Object.keys(s.units).length>128||!g.documents.length||g.documents.length>16||!hash(s.source.source_sha256))bad();const receipts=new Map<string,string>();for(const d of g.documents){if(typeof d.uri!=='string'||d.uri.length>512||!/^https:\/\//.test(d.uri)||!hash(d.sha256)||receipts.has(d.uri))bad();receipts.set(d.uri,d.sha256)}admitDirectLinkbaseReferences(s,g);for(const [name,entry]of Object.entries(g.concepts)){const d=entry.declaration;if(!qname(name)||!d||typeof d.abstract!=='boolean'||typeof d.nillable!=='boolean'||d.type!==null&&!qname(d.type)||d.period_type!==null&&!['instant','duration'].includes(d.period_type)||d.balance!==null&&!['debit','credit'].includes(d.balance)||!Array.isArray(entry.source_documents)||!entry.source_documents.length||entry.source_documents.some(uri=>!receipts.has(uri)))bad()}await identity(g.effective_relationships);if(!Array.isArray(g.effective_relationships.networks)||g.effective_relationships.networks.length>64)bad();for(const n of g.effective_relationships.networks){if(!['presentation','calculation'].includes(n.kind)||typeof n.role!=='string'||typeof n.usable!=='boolean'||!Array.isArray(n.arcs)||n.arcs.length>4096||!Array.isArray(n.roots)||!Array.isArray(n.issues)||n.issues.some(v=>typeof v!=='string'))bad();for(const arc of n.arcs)if(!g.concepts[arc.from]||!g.concepts[arc.to]||!Array.isArray(arc.provenance)||!arc.provenance.length||arc.provenance.some(v=>receipts.get(v.source_uri)!==v.source_sha256))bad()}const seen=new Set<string>();
 for(const c of Object.values(s.contexts)){if(c.issuer_cik!==cik||! /^[0-9]{1,10}$/.test(c.identifier_lexical)||c.identifier_lexical.padStart(10,'0')!==cik||!Array.isArray(c.dimensions)||!Array.isArray(c.opaque_segment))bad();const per=c.period;admitReportedPeriod(c);if(!(per.kind==='forever'&&per.start===null&&per.end===null||per.kind==='instant'&&per.start===null&&date(per.end)||per.kind==='duration'&&date(per.start)&&date(per.end)&&per.start<=per.end))bad();await identity({issuer_cik:cik,period:per,dimensions:c.dimensions,opaque_segment:c.opaque_segment,sha256:c.semantic_sha256})}
 for(const u of Object.values(s.units)){if(!xbrlUnitMeasures(u.numerator,u.denominator))bad();await identity({numerator:u.numerator,denominator:u.denominator,sha256:u.semantic_sha256})}
 for(const f of s.facts){if(!hash(f.source_fact_id)||seen.has(f.source_fact_id)||!qname(f.concept)||!s.contexts[f.context_ref]||s.contexts[f.context_ref].semantic_sha256!==f.context_sha256||f.unit_ref!==null&&s.units[f.unit_ref]?.semantic_sha256!==f.unit_sha256)bad();seen.add(f.source_fact_id);const core={...f};delete(core as Partial<SourceFact>).source_fact_id;if(!inline&&core.admission==='CONFLICTED_EXACT_VALUES')core.admission='ADMITTED_PROFILE';await identity({[inline?'document_set_sha256':'source_sha256']:s.source.source_sha256,...(inline&&s.document_set?.target?{target_name:s.document_set.target.name}:{}),fact:core,sha256:f.source_fact_id})}
}

function admitInlineFootnoteSummary(summary:InlineFootnoteSummary|undefined){
 if(summary!==undefined&&(!summary||Object.keys(summary).sort().join(',')!=='notes,relationships,sha256'||
    !hash(summary.sha256)||!Number.isInteger(summary.notes)||summary.notes<1||summary.notes>64||
    !Number.isInteger(summary.relationships)||summary.relationships<summary.notes||summary.relationships>256))bad();
}
async function verifyInlineFootnotes(source:Parsed,audit:InlineReceipt,documents:Map<string,string>,
 sourceNodes:Set<string>,sourceIds:Set<string>){
 const footnotes=source.document_set?.footnotes;
 admitInlineFootnoteSummary(audit.footnotes);
 if(footnotes===undefined){if(audit.footnotes!==undefined)bad();return}
 if(!footnotes||footnotes.schema!=='gig.sec.inline_text_footnotes.v1'||
    footnotes.arcrole!=='http://www.xbrl.org/2003/arcrole/fact-footnote'||
    footnotes.link_role!=='http://www.xbrl.org/2003/role/link'||
    !Array.isArray(footnotes.notes)||!footnotes.notes.length||footnotes.notes.length>64||
    !Array.isArray(footnotes.relationships)||!footnotes.relationships.length||footnotes.relationships.length>256)bad();
 await identity(footnotes);
 equal(audit.footnotes,{sha256:footnotes.sha256,notes:footnotes.notes.length,relationships:footnotes.relationships.length});
 const exists=(part:InlineSegment)=>part&&hash(part.document_sha256)&&
  documents.get(part.document_uri)===part.document_sha256&&Number.isInteger(part.node_ordinal)&&
  part.node_ordinal>=0&&part.node_ordinal<30000;
 const notes=new Set<string>();
 for(const note of footnotes.notes){
  if(!note||typeof note.id!=='string'||!sourceNcName.test(note.id)||notes.has(note.id)||
     typeof note.language!=='string'||!/^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,4}$/.test(note.language)||
     note.title!==null&&(typeof note.title!=='string'||[...note.title].length>512)||
     typeof note.text!=='string'||!/\S/u.test(note.text)||[...note.text].length>16384||
     note.role!=='http://www.xbrl.org/2003/role/footnote'||
     !Array.isArray(note.segments)||!note.segments.length||note.segments.length>33||
     note.segments[0]?.id!==note.id)bad();
  notes.add(note.id);
  for(const part of note.segments){
   if(!exists(part)||typeof part.id!=='string'||!/^[A-Za-z_][A-Za-z0-9_.:-]{0,127}$/.test(part.id)||sourceIds.has(part.id))bad();
   const key=canonical([part.document_uri,part.node_ordinal]);
   if(sourceNodes.has(key))bad();
   sourceIds.add(part.id);sourceNodes.add(key);
  }
 }
 const facts=new Map(source.facts.map((fact,i)=>[fact.source_fact_id,source.document_set?.facts[i].segments[0].id]));
 const linked=new Set<string>(),pairs=new Set<string>();
 for(const relationship of footnotes.relationships){
  if(!relationship||!hash(relationship.source_fact_id)||!sourceNcName.test(facts.get(relationship.source_fact_id)??'')||
     !notes.has(relationship.footnote_id)||!exists(relationship.source)||relationship.source.id!==null||
     sourceNodes.has(canonical([relationship.source.document_uri,relationship.source.node_ordinal]))||
     relationship.order!==null&&(typeof relationship.order!=='string'||
      !/^[+-]?(?:[0-9]{1,24}(?:\.[0-9]{0,12})?|\.[0-9]{1,12})$/.test(relationship.order)))bad();
  const key=canonical([relationship.source_fact_id,relationship.footnote_id]);
  if(pairs.has(key))bad();
  pairs.add(key);linked.add(relationship.footnote_id);
 }
 if(linked.size!==notes.size)bad();
}

function admitInlineNestingSummary(summary:InlineNestingSummary|undefined,factCount:number){
 if(summary!==undefined&&(!summary||Object.keys(summary).sort().join(',')!=='relationships,sha256'||
    !hash(summary.sha256)||!Number.isSafeInteger(summary.relationships)||summary.relationships<1||summary.relationships>=factCount))bad();
}

async function verifyInlineNesting(source:Parsed,set:NonNullable<Parsed['document_set']>,audit:InlineReceipt){
 const nesting=set.numeric_nesting,summary=audit.numeric_nesting;
 admitInlineNestingSummary(summary,source.facts.length);
 if(nesting===undefined){if(summary!==undefined)bad();return}
 if(!summary||!nesting||Object.keys(nesting).sort().join(',')!=='edges,schema'||
    nesting.schema!=='gig.sec.inline_nonfraction_nesting.v1'||!Array.isArray(nesting.edges)||
    nesting.edges.length!==summary.relationships)bad();
 await verifyXbrlValueDigest(nesting,summary.sha256);
 let previous=-1;
 for(const edge of nesting.edges){
  if(!edge||Object.keys(edge).sort().join(',')!=='child,parent'||!Number.isSafeInteger(edge.parent)||
     edge.parent<=previous||edge.child!==edge.parent+1||edge.child>=set.facts.length)bad();
  const outer=set.facts[edge.parent],inner=set.facts[edge.child];
  const parent=source.facts[edge.parent],child=source.facts[edge.child];
  if(outer.segments.length!==1||inner.segments.length!==1||outer.segments[0].document_uri!==inner.segments[0].document_uri||
     outer.segments[0].node_ordinal+1!==inner.segments[0].node_ordinal||outer.kind!=='nonFraction'||inner.kind!=='nonFraction'||
     parent.nil||child.nil||parent.unit_ref===null||parent.unit_ref!==child.unit_ref||
     (parent.precision===null)===(parent.decimals===null)||(child.precision===null)===(child.decimals===null)||
     outer.format!==inner.format||Number(outer.scale)!==Number(inner.scale)||outer.extracted_text!==inner.extracted_text||
     !outer.extracted_text||(outer.format===null?!/^\+?[0-9]+(?:\.[0-9]+)?$/.test(outer.extracted_text.replace(/^[ \t\r\n]+|[ \t\r\n]+$/g,'')):
      !scalarTransformationProfile(set.transformation_profile))||
     inlineTraceValue(outer,false,true)!==parent.lexical_value||inlineTraceValue(inner,false,true)!==child.lexical_value)bad();
  previous=edge.parent;
 }
}

function verifyInlineTarget(target:InlineTarget|undefined,documents:Map<string,string>){
 if(target===undefined)return;
 const name=/^[A-Za-z_][A-Za-z0-9_.-]{0,127}$/;
 if(!target||Object.keys(target).sort().join(',')!=='name,references,root_id'||
    typeof target.name!=='string'||target.name!==''&&!name.test(target.name)||
    target.root_id!==null&&(typeof target.root_id!=='string'||!name.test(target.root_id))||
    !Array.isArray(target.references)||!target.references.length||target.references.length>48)bad();
 const seen=new Set<string>();let rootId:string|null=null;
 for(const row of target.references){
  if(!row||Object.keys(row).sort().join(',')!=='document_sha256,document_uri,id,node_ordinal'||
     !hash(row.document_sha256)||documents.get(row.document_uri)!==row.document_sha256||
     !Number.isSafeInteger(row.node_ordinal)||row.node_ordinal<=0||row.node_ordinal>=30000||
     row.id!==null&&(typeof row.id!=='string'||!name.test(row.id)||rootId!==null))bad();
  const location=canonical([row.document_uri,row.node_ordinal]);
  if(seen.has(location))bad();seen.add(location);
  if(row.id!==null)rootId=row.id;
 }
 if(rootId!==target.root_id)bad();
}

async function verifyInlineAccounting(s:Parsed,g:Graph,audit:InlineReceipt,cutoff:bigint){
 const set=s.document_set;
 if(!set||set.schema!=='gig.sec.xbrl.document_set.v1'||set.profile!==(set.target===undefined?'DEFAULT_TARGET_IX11_SET_V1':'EXPLICIT_TARGET_IX11_SET_V1')||
    set.sha256!==s.source.source_sha256||audit.document_set_sha256!==set.sha256||audit.origin!==s.source.origin||
    audit.transformation_profile!==null&&audit.transformation_profile!=='REGISTRY_2015_NUMERIC_V2'&&!scalarTransformationProfile(audit.transformation_profile)||
    (set.transformation_profile??null)!==audit.transformation_profile||
    audit.acquisition_manifest_sha256!==null&&!hash(audit.acquisition_manifest_sha256)||
    !Array.isArray(set.documents)||!set.documents.length||set.documents.length>8||
    !Array.isArray(set.facts)||set.facts.length!==s.facts.length)bad();
 // A set identity hashes the ordered array itself, unlike an artifact envelope.
 await verifyXbrlValueDigest(set.documents,set.sha256);
 const uris=set.documents.map(d=>d.uri);
 if(new Set(uris).size!==uris.length||uris.some(u=>typeof u!=='string'||u.length>512||!u.startsWith('https://')))bad();
 equal(uris,[...uris].sort());
 equal(audit.parsed_document_order,uris);
 if(!Array.isArray(audit.supplied_document_order))bad();
 equal([...audit.supplied_document_order].sort(),uris);
 const documents=new Map<string,string>();
 for(const {uri,source}of set.documents){
  if(!hash(source.source_sha256)||source.issuer_cik!==s.source.issuer_cik||source.accession!==s.source.accession||
     source.form!==s.source.form||source.filed!==s.source.filed||source.amends_accession!==s.source.amends_accession||
     source.origin!==s.source.origin||!source.accepted_at||!s.source.accepted_at||
     acceptanceNanoseconds(source.accepted_at)!==acceptanceNanoseconds(s.source.accepted_at)||acceptanceNanoseconds(source.accepted_at)>cutoff||
     source.permission_reference_sha256!==null&&!hash(source.permission_reference_sha256))bad();
  if(source.received_at!==null)acceptanceNanoseconds(source.received_at);
  documents.set(uri,source.source_sha256);
 }
 verifyInlineTarget(set.target,documents);
 equal(set.target??null,g.inline_target??null);equal(set.target??null,audit.inline_target??null);
 equal(audit.inline_documents,set.documents.map(({uri,source})=>({uri,source_sha256:source.source_sha256,received_at:source.received_at,accepted_at:source.accepted_at,permission_reference_sha256:source.permission_reference_sha256})));
 equal(g.original_inline_documents,[...documents].map(([uri,source_sha256])=>({uri,source_sha256})));
 equal(g.permission_reference_sha256s,set.documents.map(d=>d.source.permission_reference_sha256));
 equal(audit.taxonomy_documents,g.documents.map(d=>({uri:d.uri,sha256:d.sha256})).sort((x,y)=>x.uri<y.uri?-1:x.uri>y.uri?1:0));
 const sourceNodes=new Set<string>(),sourceIds=new Set<string>();
 for(const [i,trace]of set.facts.entries()){
  const f=s.facts[i];
  if(trace.expanded_concept!==f.concept||trace.transformed_lexical!==f.lexical_value||!Array.isArray(trace.segments)||
     !trace.segments.length||trace.segments.length>33)bad();
  equal(trace.segments,f.inline_source_segments);
  if(scalarTransformationProfile(set.transformation_profile)){
   if((f.nil||trace.kind==='nonFraction')&&trace.segments.length!==1||
      inlineTraceValue(trace,f.nil,f.unit_ref!==null,set.transformation_profile)!==f.lexical_value)bad();
  }
  if(scalarTransformationProfile(set.transformation_profile)||set.footnotes!==undefined||set.numeric_nesting!==undefined){
   for(const [j,part]of trace.segments.entries()){
    if(!part||(j>0&&part.id===null)||part.id!==null&&(!/^[A-Za-z_][A-Za-z0-9_.:-]{0,127}$/.test(part.id)||sourceIds.has(part.id)))bad();
    const key=canonical([part.document_uri,part.node_ordinal]);
    if(sourceNodes.has(key))bad();
    sourceNodes.add(key);
    if(part.id!==null)sourceIds.add(part.id);
   }
  }

  for(const part of trace.segments)if(!part||!hash(part.document_sha256)||documents.get(part.document_uri)!==part.document_sha256||
    !Number.isSafeInteger(part.node_ordinal)||part.node_ordinal<0||part.node_ordinal>=30000||
    (part.id!==null&&typeof part.id!=='string'))bad();
 }
 await verifyInlineFootnotes(s,audit,documents,sourceNodes,sourceIds);
 await verifyInlineNesting(s,set,audit);
}

export async function verifySourceAccounting(raw:unknown,symbol:string,cik:string|null):Promise<SourceAccountingPacket>{
 await header(raw,symbol,cik,true);const p=raw as SourceAccountingPacket;if(p.schema!=='gig.backend.company_source_accounting.v1')bad();const a=p.accounting;await identity(a);if(a.schema!=='gig.backend.company_accounting_statements.v1'||a.instrument.symbol!==symbol||a.instrument.cik!==cik||a.as_of!==p.as_of||a.cutoff_ns!==p.cutoff_ns||a.collection_sha256!==p.collection_sha256||a.status!==p.status||a.reason!==p.reason||a.read_only!==true||a.provider_requested!==false||a.complete_statements!==false||a.complete_history!==false||!['10-K','10-Q'].includes(a.form_family))bad();
 if(!a.accounting_report){if(p.status!=='UNAVAILABLE'||p.source!==null||p.dts!==null||Object.keys(a.statements).length)bad();if(a.lineage)await lineage(a.lineage,p,a.source_filing,a.admitted_parsed_sha256);return p}
 if(!p.source||!p.dts||!a.source_filing||!cik)bad();const s=p.source,g=p.dts,r=a.accounting_report;const inline=s.schema==='gig.sec.xbrl.inline_set.v1', specialization=r.schema==='gig.sec.xbrl.accounting_relationships.v4', scoped=r.schema==='gig.sec.xbrl.accounting_relationships.v3';await originals(s,g,cik);await lineage(a.lineage,p,a.source_filing,a.admitted_parsed_sha256);equal(s.source,a.source_filing);if(s.source.form.replace(/\/A$/,'')!==a.form_family)bad();verifyAccountingSourceChecks(p);if(a.original_parsed_sha256!==s.canonical_sha256||a.dts_sha256!==g.canonical_sha256||r.parsed_sha256!==s.canonical_sha256||r.dts_sha256!==g.canonical_sha256||(!scoped&&!specialization&&r.schema!==(inline?'gig.sec.xbrl.accounting_relationships.v2':'gig.sec.xbrl.accounting_relationships.v1'))||r.profile!==(specialization?'SOURCE_SPECIALIZATION_ACCOUNTING_RELATIONSHIPS_V4':scoped?'SOURCE_SCOPED_ACCOUNTING_RELATIONSHIPS_V3':inline?'SOURCE_INLINE_ACCOUNTING_RELATIONSHIPS_V2':'SOURCE_ACCOUNTING_RELATIONSHIPS_V1')||r.complete_definition_scope!==true||r.gaap_aliases_inferred!==false||r.facts_inferred!==false||r.provider_requested!==false||r.selected_reported_value!==null)bad();await identity(r);equal(r.source_filing,s.source);
 const audit=r.source_audit;await identity(audit);verifyEmbeddedAccounting(audit,g);
 importLocations(audit.namespace_import_locations,new Set(g.documents.map(doc=>doc.uri)));
 equal(audit.namespace_import_locations??null,g.namespace_import_locations??null);
 if(audit.status!=='VERIFIED_ORIGINAL_SOURCE_RECONSTRUCTION'||audit.parsed_sha256!==s.canonical_sha256||
    audit.dts_sha256!==g.canonical_sha256||audit.provider_requested!==false||audit.independent_source_authentication!==false)bad();
 if(inline){
  if(audit.schema!=='gig.sec.xbrl.inline_dts_source_audit.v1'||audit.profile!=='ORIGINAL_INLINE_SET_DTS_SOURCE_AUDIT_V1')bad();
  await verifyInlineAccounting(s,g,audit as InlineReceipt,BigInt(p.cutoff_ns));
 }else{
  const plain=audit as Audit;
  if(plain.schema!=='gig.sec.xbrl.dts_source_audit.v1'||plain.profile!=='ORIGINAL_PLAIN_DTS_SOURCE_AUDIT_V1'||plain.source_sha256!==s.source.source_sha256)bad();
  equal(plain.documents,g.documents.map(d=>({uri:d.uri,sha256:d.sha256})).sort((x,y)=>x.uri.localeCompare(y.uri)));
 }
 equal(audit.source_fact_ids,s.facts.map(f=>f.source_fact_id));
 equal(audit.source_context_sha256s,Object.fromEntries(Object.entries(s.contexts).map(([k,c])=>[k,c.semantic_sha256])));
 equal(audit.source_unit_sha256s,Object.fromEntries(Object.entries(s.units).map(([k,u])=>[k,u.semantic_sha256])));
 const exclusions=r.excluded_source_content;
 if((scoped||specialization)&&(!Array.isArray(r.networks)||
    specialization!==r.networks.some(n=>n.kind==='general-special')))bad();
 if(scoped||specialization){
  if((scoped||exclusions!==undefined)&&(!Array.isArray(exclusions)||!exclusions.length||exclusions.length>128))bad();
  const docs=new Map(g.documents.map(d=>[d.uri,d.sha256]));
  const dimensional=new Map<string,number>();
  for(const network of g.definition??[])for(const arc of network.arcs)if(['all','notAll','hypercube-dimension','dimension-domain','domain-member','dimension-default'].includes(arc.kind??''))dimensional.set(arc.source_uri,(dimensional.get(arc.source_uri)??0)+1);
  const seen=new Set<string>();
  for(const excluded of exclusions??[]){
   const key=canonical([excluded.source_uri,excluded.kind]);
   if(seen.has(key)||!hash(excluded.source_sha256)||docs.get(excluded.source_uri)!==excluded.source_sha256||
      !Number.isSafeInteger(excluded.count)||excluded.count<1||excluded.count>4096||
      !['labelLink','referenceLink','roleRef','arcroleRef','dimensional-definition-arc'].includes(excluded.kind))bad();
   seen.add(key);
   if(excluded.kind==='dimensional-definition-arc'){
    if(dimensional.get(excluded.source_uri)!==excluded.count)bad();
    dimensional.delete(excluded.source_uri);
   }
  }
  if(dimensional.size)bad();
 }else if(r.excluded_source_content!==undefined)bad();
 const docs=new Map(g.documents.map(d=>[d.uri,d.sha256]));const all=new Map(s.facts.map(f=>[f.source_fact_id,f]));for(const n of r.networks){if(!['essence-alias','requires-element',...(specialization?['general-special']:[])].includes(n.kind)||!Array.isArray(n.arcs)||n.arcs.length>4096||!g.definition.some(d=>d.role===n.role))bad();for(const arc of n.arcs){if(!g.concepts[arc.from]||!g.concepts[arc.to]||!arc.provenance.length||arc.provenance.some(v=>docs.get(v.source_uri)!==v.source_sha256||!g.definition.some(d=>d.role===n.role&&d.source_uri===v.source_uri&&d.arcs.some(a=>a.from===arc.from&&a.to===arc.to&&a.source_uri===v.source_uri&&(n.kind!=='general-special'||a.kind===n.kind)))))bad();for(const check of arc.checks){if(!Array.isArray(check.source_fact_ids)||check.source_fact_ids.some(id=>!all.has(id)))bad();for(const member of[...(check.essence_facts||[]),...(check.alias_facts||[])]){const f=all.get(member.source_fact_id);if(!f||f.lexical_value!==member.lexical_value)bad()}}}}
 const contextByHash=new Map(Object.values(s.contexts).map(context=>[context.semantic_sha256,context]));
 equal(Object.keys(a.statements).sort(),['balance_sheet','cash_flow_statement','income_statement']);let available=0;for(const section of Object.values(a.statements)){
  if(!Array.isArray(section.periods)||section.periods.length>12||section.presentation_role!==null&&(typeof section.presentation_role!=='string'||!section.presentation_role.length)||section.accounting_role!==null&&(typeof section.accounting_role!=='string'||!section.accounting_role.length))bad();
  const nets=g.effective_relationships.networks.filter(n=>n.kind==='presentation'&&n.role===section.presentation_role),net=nets.length===1?nets[0]:undefined;
  let unavailable:string|null=section.presentation_role===null?'PRESENTATION_ROLE_NOT_DESIGNATED':!net?'PRESENTATION_ROLE_NOT_IN_SELECTED_FILING':!net.usable?'PRESENTATION_NETWORK_UNSUPPORTED':section.accounting_role!==null&&!r.networks.some(n=>n.role===section.accounting_role)?'ACCOUNTING_ROLE_NOT_IN_SELECTED_FILING':!net.arcs.length?'EMPTY_PRESENTATION_NETWORK':null;
  const order:string[]=[],concepts=new Set(net?.arcs.flatMap(arc=>[arc.from,arc.to]));
  if(!unavailable&&net){const pending=[...net.roots].reverse(),seen=new Set<string>();while(pending.length){const c=pending.pop()!;if(seen.has(c))continue;seen.add(c);order.push(c);pending.push(...net.arcs.filter(arc=>arc.from===c).map(arc=>arc.to).reverse())}if(seen.size!==concepts.size||[...seen].some(c=>!concepts.has(c)))bad()}
  verifyStatementLabels(section,unavailable?[]:order,net?.arcs??[],docs);
  const calculationRole=section.calculation_role??section.presentation_role;
  if(section.calculation_role!==undefined){
   if(typeof section.calculation_role!=='string'||!section.calculation_role.length||section.calculation_role.length>512)bad();
   const matches=g.effective_relationships.networks.filter(n=>n.kind==='calculation'&&n.role===calculationRole);
   if(matches.length>1||section.calculation_role_status!==(matches.length?'SOURCE_ROLE_PRESENT':'SOURCE_ROLE_NOT_IN_SELECTED_FILING'))bad();
  }else if(section.calculation_role_status!==undefined)bad();
  if(section.calculation_fact_scope!==undefined&&
     (section.calculation_fact_scope!==ORIGINAL_CALCULATION_FACTS||section.calculation_role===undefined))bad();
  const scoped=section.context_scope==='UNDIMENSIONED_REPORT_ENTITY';
  if(section.context_scope!==undefined&&!scoped)bad();
  const inScope=(context:Context)=>!scoped||(context.issuer_cik===p.instrument.cik&&!context.dimensions.length&&!context.opaque_segment.length);
  const selected=section.period_selection;
  if(selected!==undefined&&(!selected||typeof selected!=='object'||Array.isArray(selected)||
     Object.keys(selected).sort().join(',')!=='end,start'||!date(selected.end)||
     selected.start!==null&&(!date(selected.start)||selected.start>selected.end)))bad();
  const relevant=unavailable?[]:s.facts.filter(f=>{
   const {start,end}=s.contexts[f.context_ref].period;
   return concepts.has(f.concept)&&end!==null&&(!selected||start===selected.start&&end===selected.end);
  });
  const admitted=relevant.filter(f=>inScope(s.contexts[f.context_ref]));
  if(scoped?section.excluded_context_fact_count!==relevant.length-admitted.length:section.excluded_context_fact_count!==undefined)bad();
  const groups=new Map<string,{period:[string|null,string];facts:Map<string,SourceFact[]>}>();
  for(const fact of admitted){
   const {start,end}=s.contexts[fact.context_ref].period;
   if(end===null)bad();
   const key=canonical([start,end]);
   const group=groups.get(key)??{period:[start,end] as [string|null,string],facts:new Map<string,SourceFact[]>()};
   if(!groups.has(key))groups.set(key,group);
   const reports=group.facts.get(fact.concept)??[];
   reports.push(fact);
   group.facts.set(fact.concept,reports);
  }
  const expectedPeriods=[...groups.values()].map(group=>group.period)
   .sort((a,b)=>(b[1]+'|'+(b[0]||'')).localeCompare(a[1]+'|'+(a[0]||'')));
  equal(section.periods.map(per=>[per.start,per.end]),expectedPeriods);equal(section.relationships,unavailable?[]:net!.arcs);if(!unavailable&&!expectedPeriods.length)unavailable=selected?'EXACT_PERIOD_NOT_REPORTED':'NO_SOURCE_PERIODS';
  if(section.status!==(unavailable?'UNAVAILABLE':'AVAILABLE')||section.reason!==unavailable)bad();if(!unavailable)available++;
  for(const per of section.periods){if(!date(per.end)||per.start!==null&&(!date(per.start)||per.start>per.end)||!Array.isArray(per.rows)||per.rows.length>128||!Array.isArray(per.calculations)||per.calculations.length>128)bad();equal(per.rows.map(row=>row.concept),order);const values=new Map<string,string|null>();
   for(const row of per.rows){const decl=g.concepts[row.concept];if(!decl||row.reason!==null&&typeof row.reason!=='string'||row.classification.accounting_metric!==null||row.classification.concept!==row.concept||row.classification.declared_type!==decl.declaration.type||row.classification.period_type!==decl.declaration.period_type||row.classification.balance!==decl.declaration.balance)bad();equal(row.classification.declaration_documents,decl.source_documents.map(uri=>({uri,sha256:docs.get(uri)})));const facts=groups.get(canonical([per.start,per.end]))?.facts.get(row.concept)??[];equal(row.facts,facts);if(facts.length>8)bad();const numericFacts=facts.flatMap(f=>{try{return [{source_fact_id:f.source_fact_id,value:accountingNumericValue(f,s,g),original_lexical_value:f.lexical_value,context_sha256:f.context_sha256,unit_sha256:f.unit_sha256}]}catch{return []}});equal(row.numeric_facts,numericFacts);const nums=new Map<string,string|null>();for(const nf of numericFacts){nums.set(nf.source_fact_id,nf.value);values.set(nf.source_fact_id,nf.value)}
    const sourceArcs=r.networks.filter(n=>n.role===section.accounting_role).flatMap(n=>n.arcs.filter(arc=>n.kind==='essence-alias'?arc.to===row.concept:
      n.kind==='general-special'?arc.from===row.concept||arc.to===row.concept:arc.from===row.concept).map(arc=>({kind:n.kind,role:n.role,arc})));equal(row.accounting_relationships.map(v=>({kind:v.kind,role:v.role,from:v.from,to:v.to,declaration_constraints:v.declaration_constraints,provenance:v.provenance})),sourceArcs.map(({kind,role,arc})=>({kind,role,from:arc.from,to:arc.to,declaration_constraints:arc.declaration_constraints,provenance:arc.provenance})));for(let i=0;i<sourceArcs.length;i++){const expected=sourceArcs[i].arc.checks.filter(check=>{const ctx=check.context_sha256===undefined?undefined:contextByHash.get(check.context_sha256);return !ctx||ctx.period.start===per.start&&ctx.period.end===per.end&&inScope(ctx)});equal(row.accounting_relationships[i].checks,expected)}
    const essences=new Set(sourceArcs.filter(v=>v.kind==='essence-alias').map(v=>v.arc.from));const checks=row.accounting_relationships.filter(v=>v.kind==='essence-alias').flatMap(v=>v.checks);const states=checks.map(c=>c.status);const eqStatus=essences.size>1?'AMBIGUOUS_SOURCE_RELATIONSHIPS':!essences.size?'NO_SOURCE_EQUIVALENCE':states.includes('CONFLICTING_REPORTED_VALUES')?'CONFLICTING_REPORTED_VALUES':states.includes('UNSUPPORTED_ASPECTS')?'UNSUPPORTED_ASPECTS':!states.length||states.includes('MISSING_COUNTERPART')?'MISSING_COUNTERPART':checks.every(c=>c.standards_value_equality_established===true)?'SOURCE_EQUIVALENCE_VERIFIED':'SOURCE_RELATIONSHIP_REPORTED_EQUAL';if(row.equivalence_status!==eqStatus||row.essence_concept!==(essences.size===1?[...essences][0]:null))bad();
    const distinct=new Set([...nums.values()].filter((v):v is string=>v!==null).map(v=>{const n=number(v);return n.join('/')})),units=new Set(facts.map(f=>f.unit_sha256)),nil=[...nums.values()].includes(null),identifiers=new Set(facts.map(f=>s.contexts[f.context_ref].identifier_lexical));
    const unsupported=nums.size!==facts.length||decl.declaration.abstract;
    let expected=unsupported?'UNSUPPORTED':distinct.size>1||units.size>1||distinct.size&&nil?'CONFLICTING':identifiers.size>1?'UNSUPPORTED':distinct.size?'SUPPORTED':'MISSING';if(essences.size>1)expected='UNSUPPORTED';if(eqStatus==='CONFLICTING_REPORTED_VALUES')expected='CONFLICTING';const reason=essences.size>1?'MULTIPLE_SOURCE_ESSENCE_CANDIDATES':eqStatus==='CONFLICTING_REPORTED_VALUES'?'SOURCE_ESSENCE_ALIAS_VALUE_CONFLICT':expected==='UNSUPPORTED'?unsupported?'DECLARATION_OR_CONTEXT_OUTSIDE_NUMERIC_PROFILE':'AMBIGUOUS_REPORTED_ENTITY_IDENTIFIERS':expected==='CONFLICTING'?'CONTRADICTORY_REPORTED_VALUES_OR_UNITS':expected==='SUPPORTED'?null:facts.length?'NIL_REPORTED':'NO_REPORTED_FACT';if(row.status!==expected||row.reason!==reason||row.classification.basis!==(essences.size===1?'ORIGINAL_ESSENCE_ALIAS_RELATIONSHIP_AND_DECLARATION':'ORIGINAL_SOURCE_DECLARATION'))bad();if(expected==='SUPPORTED'){const v=[...nums.values()].find(v=>v!==null);if(!v||row.value===null||cmp(number(row.value),number(v))!==0n)bad();equal(row.unit,s.units[facts[0].unit_ref!])}else if(row.value!==null||row.unit!==null)bad();
   }
   verifyCalculationCoverage(per.calculations,per.rows,s,g,calculationRole,values);
   const calculationFacts=new Map(per.rows.map(row=>[row.concept,row.facts]));
   if(section.calculation_fact_scope===ORIGINAL_CALCULATION_FACTS){
    includeHiddenCalculationFacts(calculationFacts,values,per,s,g,calculationRole);
   }
   for(const c of per.calculations)checkCalculation(c,calculationFacts,s,g,calculationRole,values);
  }
 }if(p.status!==(available===3?'AVAILABLE':available?'PARTIAL':'UNAVAILABLE'))bad();return p;
}
const labelLanguage=/^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,4}$/;
function verifyStatementLabels(section:Section,concepts:string[],arcs:Arc[],docs:Map<string,string>){
 const language=section.label_language,labels=section.labels;
 if(language===undefined){if(labels!==undefined)bad();return}
 if(typeof language!=='string'||!labelLanguage.test(language)||!labels||Array.isArray(labels))bad();
 equal(Object.keys(labels).sort(),[...concepts].sort());
 const roles=new Map<string,Set<string>>(),standard='http://www.xbrl.org/2003/role/label';
 for(const arc of arcs){const incoming=roles.get(arc.to)??new Set<string>();incoming.add(arc.preferred_label??standard);roles.set(arc.to,incoming)}
 for(const concept of concepts){
  const received=labels[concept],preferred=roles.get(concept)??new Set([standard]);
  if(!received||!Array.isArray(received.sources)||received.sources.length>16||
     received.role!==(preferred.size===1?[...preferred][0]:null))bad();
  for(const source of received.sources){
   if(!source||source.role!==received.role||typeof source.language!=='string'||source.language.toLowerCase()!==language.toLowerCase()||
      typeof source.text!=='string'||!source.text.trim()||Array.from(source.text).length>512||
      docs.get(source.source_uri)!==source.source_sha256||
      [source.arc_node_ordinal,source.resource_node_ordinal].some(n=>!Number.isSafeInteger(n)||n<1||n>30000))bad();
  }
  const texts=new Set(received.sources.map(source=>source.text));
  const expected=received.role===null?'AMBIGUOUS_PREFERRED_ROLE':texts.size>1?'CONFLICTING_LABELS':texts.size?'AVAILABLE':'LABEL_NOT_REPORTED';
  if(received.status!==expected&&!(received.role!==null&&received.status==='UNSUPPORTED_LABEL_RELATIONSHIP')||
     received.status==='AVAILABLE'&&received.text!==[...texts][0]||
     received.status!=='AVAILABLE'&&received.text!==null)bad();
 }
}

const WEIGHTED_PROFILE='SOURCE_BOUND_DECIMAL_WEIGHT_CALCULATIONS_V2';
function decimalWeightNetwork(net:Graph['effective_relationships']['networks'][number],g:Graph):boolean{
 if(net.usable||net.issues.length!==1||net.issues[0]!=='WEIGHT_OUTSIDE_SIGNED_UNIT_PROFILE')return false;
 return net.arcs.every(arc=>{
  const weight=read(arc.weight!);
  if(!weight[0])return false;
  const parent=g.concepts[arc.from].declaration.balance,child=g.concepts[arc.to].declaration.balance;
  if(parent!==null&&child!==null&&(weight[0]>0n)!==(parent===child))return false;
  return arc.provenance.every(ref=>typeof ref.weight_lexical==='string'&&
   /^[+-]?(?:[0-9]{1,24}(?:[.][0-9]{0,12})?|[.][0-9]{1,12})$/.test(ref.weight_lexical)&&
   cmp(number(ref.weight_lexical),weight)===0n);
 });
}
function verifyCalculationCoverage(checks:Calculation[],rows:AccountingRow[],s:Parsed,g:Graph,role:string|null,values:Map<string,string|null>){
 const networks=g.effective_relationships.networks.filter(n=>n.kind==='calculation'&&n.role===role);if(networks.length>1)bad();const net=networks[0];if(!net){if(checks.length)bad();return}if(!net.usable&&(!decimalWeightNetwork(net,g)||checks[0]?.status==='UNSUPPORTED')){
  equal(checks,[{status:'UNSUPPORTED',issues:net.issues}]);return
 }
 const expected:{parent:string;context_sha256:string;unit_sha256:string;identifier_lexical:string}[]=[];
 for(const parent of [...new Set(net.arcs.map(a=>a.from))].sort()){const concepts=new Set([parent,...net.arcs.filter(a=>a.from===parent).map(a=>a.to)]),aspects=new Map<string,[string,string,string]>();for(const row of rows)if(concepts.has(row.concept))for(const f of row.facts)if(values.has(f.source_fact_id)){const point:[string,string,string]=[f.context_sha256,f.unit_sha256!,s.contexts[f.context_ref].identifier_lexical];aspects.set(canonical(point),point)}for(const [context_sha256,unit_sha256,identifier_lexical]of [...aspects.values()].sort((a,b)=>canonical(a)<canonical(b)?-1:canonical(a)>canonical(b)?1:0))expected.push({parent,context_sha256,unit_sha256,identifier_lexical})}
 equal(checks.map(c=>({parent:c.parent,context_sha256:c.context_sha256,unit_sha256:c.unit_sha256,identifier_lexical:c.identifier_lexical})),expected);
}
function includeHiddenCalculationFacts(facts:Map<string,SourceFact[]>,values:Map<string,string|null>,
 period:{start:string|null;end:string},s:Parsed,g:Graph,role:string|null){
 const net=g.effective_relationships.networks.find(n=>n.kind==='calculation'&&n.role===role);
 if(!net)return;
 const hidden=new Set(net.arcs.flatMap(arc=>[arc.from,arc.to]).filter(concept=>!facts.has(concept)));
 const slots=new Map<string,SourceFact[]>();
 for(const fact of s.facts){
  if(!hidden.has(fact.concept)||fact.unit_ref===null)continue;
  const ctx=s.contexts[fact.context_ref];
  if(ctx.issuer_cik!==s.source.issuer_cik||ctx.dimensions.length||ctx.opaque_segment.length||
     ctx.period.start!==period.start||ctx.period.end!==period.end)continue;
  const key=canonical([fact.concept,fact.context_sha256,fact.unit_sha256,ctx.identifier_lexical]);
  const reports=slots.get(key)??[];
  if(reports.length>=8)bad();
  reports.push(fact);
  slots.set(key,reports);
 }
 for(const reports of slots.values()){
  let numeric:(string|null)[];
  try{numeric=reports.map(fact=>accountingNumericValue(fact,s,g))}catch{continue}
  const concept=reports[0].concept;
  const conceptFacts=facts.get(concept)??[];
  conceptFacts.push(...reports);
  facts.set(concept,conceptFacts);
  reports.forEach((fact,index)=>values.set(fact.source_fact_id,numeric[index]));
 }
}

function checkCalculation(c:Calculation,facts:Map<string,SourceFact[]>,s:Parsed,g:Graph,role:string|null,values:Map<string,string|null>){
 const net=g.effective_relationships.networks.find(n=>n.kind==='calculation'&&n.role===role);if(!net)bad();if(!net.usable&&c.status==='UNSUPPORTED'){equal(c.issues,net.issues);return}
 const weighted=decimalWeightNetwork(net,g);
 if(!net.usable&&!weighted||c.weight_profile!==(weighted?WEIGHTED_PROFILE:undefined))bad();
 if(!c.calculation||!c.parent||!c.context_sha256||!c.unit_sha256||!c.identifier_lexical)bad();const arcs=net.arcs.filter(v=>v.from===c.parent);if(!arcs.length||arcs.length>128)bad();equal(c.relationship_provenance,arcs.map(v=>v.provenance));const fs=(concept:string)=>facts.get(concept)?.filter(f=>values.has(f.source_fact_id)&&f.context_sha256===c.context_sha256&&f.unit_sha256===c.unit_sha256&&s.contexts[f.context_ref].identifier_lexical===c.identifier_lexical)||[];const parent=fs(c.parent),terms=arcs.map(arc=>({arc,facts:fs(arc.to)})),proofs=[parent,...terms.map(t=>t.facts)],calc=c.calculation;if(calc.profile!=='EXACT_CALCULATION_INTERVALS_V2'||calc.rounding_mode!=='round-to-nearest'||calc.selected_reported_value!==null)bad();let expected:string;if(proofs.some(f=>!f.length))expected='INCOMPLETE';else if(proofs.some(f=>point(f,values)===null))expected='UNSUPPORTED_ACCURACY';else expected='CALCULATED';equal(calc.source_fact_ids,expected==='INCOMPLETE'?[]:[...new Set(proofs.flatMap(fs=>fs.map(f=>f.source_fact_id)))].sort());if(expected!=='CALCULATED'){if(calc.status!==expected||calc.parent_interval!==null||calc.weighted_sum_interval!==null||calc.residual_interval!==null||calc.terms.length)bad();return}
 const a=point(parent,values)!;let lo:Q=[0n,1n],hi:Q=[0n,1n];if(calc.terms.length!==terms.length)bad();for(let i=0;i<terms.length;i++){const {arc,facts}=terms[i],b=point(facts,values)!,weight=read(arc.weight!);if(!weighted&&(weight[1]!==1n||![1n,-1n].includes(weight[0])))bad();const scale=(point:Q)=>rational(point[0]*weight[0],point[1]*weight[1]);const interval:B=weight[0]>0n?[scale(b[0]),scale(b[1])]:[scale(b[1]),scale(b[0])];const term=calc.terms[i];if(term.concept!==arc.to)bad();equal(term.weight,arc.weight);equal(term.source_fact_ids,facts.map(f=>f.source_fact_id).sort());equal(term.weighted_interval,serial(interval));lo=plus(lo,interval[0]);hi=plus(hi,interval[1])}equal(calc.parent_interval,serial(a));equal(calc.weighted_sum_interval,serial([lo,hi]));equal(calc.residual_interval,serial([plus(a[0],[-hi[0],hi[1]]),plus(a[1],[-lo[0],lo[1]])]));const compatible=cmp(a[0],hi)<=0n&&cmp(lo,a[1])<=0n;if(calc.status!==(compatible?'CALCULATION_COMPATIBLE':'DEFINITELY_INCONSISTENT'))bad();
}

export async function verifyInlineAudit(raw:unknown,symbol:string,cik:string|null):Promise<InlineAuditPacket>{
 await header(raw,symbol,cik);const p=raw as InlineAuditPacket;if(p.schema!=='gig.backend.company_inline_source_audit.v1'||!['10-K','10-Q'].includes(p.form_family))bad();if(!p.receipt){if(p.status!=='UNAVAILABLE'||p.parsed_sha256!==null||p.dts_sha256!==null||p.admitted_parsed_sha256!==null)bad();if(p.lineage)await lineage(p.lineage,p,null,null);return p}
 const r=p.receipt;if(p.status!=='AVAILABLE'||p.reason!==null||r.schema!=='gig.sec.xbrl.inline_dts_source_audit.v1'||r.profile!=='ORIGINAL_INLINE_SET_DTS_SOURCE_AUDIT_V1'||r.status!=='VERIFIED_ORIGINAL_SOURCE_RECONSTRUCTION'||r.provider_requested!==false||r.independent_source_authentication!==false||r.parsed_sha256!==p.parsed_sha256||r.dts_sha256!==p.dts_sha256||!hash(r.document_set_sha256)||!hash(r.parsed_sha256)||!hash(r.dts_sha256)||!Array.isArray(r.inline_documents)||!r.inline_documents.length||r.inline_documents.length>8||!Array.isArray(r.taxonomy_documents)||!r.taxonomy_documents.length||r.taxonomy_documents.length>16||!Array.isArray(r.source_fact_ids)||r.source_fact_ids.length>4096||new Set(r.source_fact_ids).size!==r.source_fact_ids.length||r.source_fact_ids.some(v=>!hash(v))||!Array.isArray(r.limitations)||r.limitations.length>32||r.limitations.some(v=>typeof v!=='string'))bad();await identity(r);
 admitInlineNestingSummary(r.numeric_nesting,r.source_fact_ids.length);
 if(!p.lineage?.sources.length)bad();admitInlineFootnoteSummary(r.footnotes);const source=p.lineage.sources[0].source;await lineage(p.lineage,p,source,p.admitted_parsed_sha256);if(source.source_sha256!==r.document_set_sha256||source.form.replace(/\/A$/,'')!==p.form_family)bad();const uris=r.inline_documents.map(d=>d.uri);if(new Set(uris).size!==uris.length||uris.some(u=>typeof u!=='string'||!/^https:\/\//.test(u)||u.length>512))bad();equal(uris,[...uris].sort());equal(r.parsed_document_order,uris);equal([...r.supplied_document_order].sort(),uris);if(new Set(r.supplied_document_order).size!==uris.length)bad();
 for(const d of r.inline_documents){if((d.accepted_at===null?source.accepted_at!==null:source.accepted_at===null||acceptanceNanoseconds(d.accepted_at)!==acceptanceNanoseconds(source.accepted_at))||!hash(d.source_sha256)||d.permission_reference_sha256!==null&&!hash(d.permission_reference_sha256)||d.accepted_at!==null&&acceptanceNanoseconds(d.accepted_at)>BigInt(p.cutoff_ns))bad();if(d.received_at!==null)acceptanceNanoseconds(d.received_at)}
 const fractions=r.fraction_scope;
 if(fractions!==undefined&&(!fractions||
    Object.keys(fractions).sort().join(',')!=='count,oim_error,sha256,status'||
    fractions.status!=='RETAINED_EXACT_SOURCE_FRACTIONS'||fractions.oim_error!=='xbrlxe:unsupportedFraction'||
    !Number.isSafeInteger(fractions.count)||fractions.count<1||fractions.count+r.source_fact_ids.length>4096||
    !hash(fractions.sha256)))bad();
 verifyInlineTarget(r.inline_target,new Map(r.inline_documents.map(d=>[d.uri,d.source_sha256])));
 if(r.transformation_profile!==null&&r.transformation_profile!=='REGISTRY_2015_NUMERIC_V2'&&!scalarTransformationProfile(r.transformation_profile))bad();if(![null,'SCHEMA_APPINFO_LINKBASE_V1'].includes(r.embedded_profile))bad();if(r.acquisition_manifest_sha256!==null&&!hash(r.acquisition_manifest_sha256))bad();const taxonomyUris=new Set<string>();for(const d of r.taxonomy_documents){if(typeof d.uri!=='string'||d.uri.length>512||!/^https:\/\//.test(d.uri)||!hash(d.sha256)||taxonomyUris.has(d.uri)||uris.includes(d.uri))bad();taxonomyUris.add(d.uri)}importLocations(r.namespace_import_locations,taxonomyUris);for(const mapping of[r.source_context_sha256s,r.source_unit_sha256s])if(!mapping||Object.keys(mapping).length>512||Object.values(mapping).some(v=>!hash(v)))bad();return p;
}
