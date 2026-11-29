"""Explicit bounded default-target inline-XBRL1.1 document sets.

Preserves ordered text,original document identities and continuation lineage.
Only documented numeric and scalar transformation subsets are admitted. This is not
HTML rendering,full inline-XBRL/schema validation or complete financial statements.
"""
import copy,re
from datetime import date
from urllib.parse import urljoin
from .xbrl_instance import X,L,I,XL,MAX_BYTES,MAX_FACTS,Node,tag,parse_xml,qname,identifier,validate_manifest,_interpret_instance,digest,canonical,XBRLError,linkbase_reference
from .inline_xbrl import IX,HTML,transformed
from .xbrl_dts import uri
from . import sec

MAX_DOCUMENTS=8;MAX_SET_BYTES=8*1024*1024;MAX_NODES=60000;MAX_VALUE=16384;MAX_CHAIN=32;MAX_OUTPUT=8*1024*1024
TRANSFORMS='http://www.xbrl.org/inlineXBRL/transformation/2015-02-26'
TRANSFORMATION_PROFILE='REGISTRY_2015_NUMERIC_V2'
SCALAR_TRANSFORMATION_PROFILE='REGISTRY_2015_2022_SCALAR_V3'
TRANSFORMATION_PROFILES=(TRANSFORMATION_PROFILE,SCALAR_TRANSFORMATION_PROFILE)
MODERN_REGISTRIES=tuple('http://www.xbrl.org/inlineXBRL/transformation/'+version
                        for version in ('2020-02-12','2022-02-16'))
MONTHS={}
for number,name in enumerate(('January','February','March','April','May','June',
                              'July','August','September','October','November','December'),1):
 for token in (name,name[:3],name.upper(),name[:3].upper()):
  MONTHS[token]=number
MONTH_NAME='(?:'+'|'.join(MONTHS)+')'
DATE_SEPARATOR=r'[ ./,\- ]+'
DAY=r'([0-9]{1,2})(?:st|nd|rd|th|ST|ND|RD|TH)?'
PARTIAL_DATES={
 'date-month-day':'md','date-day-month':'dm',
 'date-monthname-day-en':'Md','date-day-monthname-en':'dM',
 'date-month-year':'my','date-year-month':'ym',
 'date-monthname-year-en':'My','date-year-monthname-en':'yM',
}

ZERO_DASHES=frozenset('-\u058a\u05be\u2010\u2011\u2012\u2013\u2014\u2015\ufe58\ufe63\uff0d')
PASSIVE={'span','div','p','b','i','strong','em','small','sup','sub','br','table','thead','tbody','tfoot','tr','td','th','ul','ol','li','a'}

def _registry_numeric(text,format_name):
 # Registry3 input datatypes use XML whiteSpace collapse, not Unicode-wide strip.
 value=re.sub('[ \t\r\n]+',' ',text).strip(' ')
 local=format_name.removeprefix('{'+TRANSFORMS+'}')
 if format_name==tag(TRANSFORMS,'zerodash'):
  if value not in ZERO_DASHES:raise XBRLError('inline_set_transform_lexical_subset')
  return '0'
 if format_name==tag(TRANSFORMS,'numdotdecimal'):
  pattern=r'[0-9]{1,3}(?:[, \u00a0]?[0-9]{3})*(?:\.[0-9]+)?'
 elif format_name==tag(TRANSFORMS,'numcommadecimal'):
  pattern=r'[0-9]{1,3}(?:[. \u00a0]?[0-9]{3})*(?:,[0-9]+)?'
 elif format_name==tag(TRANSFORMS,'numdotdecimalin'):
  pattern=r'(?:[0-9]+(?:\.[0-9]+)?|(?:[0-9]{1,2}[, \u00a0])?(?:[0-9]{2}[, \u00a0])*[0-9]{3}(?:\.[0-9]+)?)'
 else:raise XBRLError('inline_set_transform_unsupported')
 if not re.fullmatch(pattern,value):raise XBRLError('inline_set_transform_lexical_subset')
 value=value.replace(' ','').replace('\u00a0','')
 return value.replace('.','').replace(',','.')if local=='numcommadecimal'else value.replace(',','')

# XBRL International, Transformation Registries 3, 4 and 5, sections 3 and 4.
# Bounded date subset: four-digit years where present, ASCII digits and English month names.
def _registry_name(format_name):
 namespace,separator,local=format_name.partition('}')
 if not separator or not namespace.startswith('{'):
  raise XBRLError('inline_set_transform_unsupported')
 return namespace[1:],local


def _nonnumeric(text,format_name,profile):
 if format_name is None:return text
 if profile!=SCALAR_TRANSFORMATION_PROFILE or type(format_name)is not str:
  raise XBRLError('inline_set_nonnumeric_or_nil_transform')
 namespace,local=_registry_name(format_name)
 if namespace==TRANSFORMS:
  fixed={'booleantrue':'true','booleanfalse':'false','nocontent':''}
  month_first='datemonthdayyearen';day_first='datedaymonthyearen'
  numeric_dates={'datemonthdayyear':'mdy','datedaymonthyear':'dmy'}
 elif namespace in MODERN_REGISTRIES:
  fixed={'fixed-true':'true','fixed-false':'false','fixed-empty':''}
  month_first='date-monthname-day-year-en';day_first='date-day-monthname-year-en'
  numeric_dates={'date-month-day-year':'mdy','date-day-month-year':'dmy','date-year-month-day':'ymd'}
 else:
  raise XBRLError('inline_set_transform_unsupported')
 if local in fixed:return fixed[local]
 value=re.sub('[ \t\r\n]+',' ',text).strip(' ')
 if len(value)>128:raise XBRLError('inline_set_transform_lexical_subset')
 year=r'([0-9]{4})';short=r'([0-9]{1,2})'
 if namespace in MODERN_REGISTRIES and local in PARTIAL_DATES:
  order=PARTIAL_DATES[local]
  fields={'y':year,'m':short,'d':DAY if 'M'in order else short,'M':'('+MONTH_NAME+')'}
  match=re.fullmatch(DATE_SEPARATOR.join(fields[part]for part in order),value)
  if match is None:raise XBRLError('inline_set_transform_lexical_subset')
  components=dict(zip(order,match.groups()))
  month=MONTHS[components['M']] if 'M'in components else int(components['m'])
  try:
   if 'y'in components:return date(int(components['y']),month,1).isoformat()[:7]
   # Leap-year validation permits recurring February 29 without assigning a year.
   return '--'+date(2000,month,int(components['d'])).isoformat()[5:]
  except ValueError:raise XBRLError('inline_set_transform_lexical_subset')from None
 day=month=None
 if local in (month_first,day_first):
  fields=('('+MONTH_NAME+')',DAY,year) if local==month_first else (DAY,'('+MONTH_NAME+')',year)
  match=re.fullmatch(DATE_SEPARATOR.join(fields),value)
  if match:
   first,second,y=match.groups()
   month,day=(MONTHS[first],int(second)) if local==month_first else (MONTHS[second],int(first))
 elif local in numeric_dates:
  order=numeric_dates[local]
  match=re.fullmatch(DATE_SEPARATOR.join(year if part=='y'else short for part in order),value)
  if match:
   mapped=dict(zip(order,match.groups()))
   y=mapped['y'];month=int(mapped['m']);day=int(mapped['d'])
 else:
  raise XBRLError('inline_set_transform_unsupported')
 if day is None:raise XBRLError('inline_set_transform_lexical_subset')
 try:return date(int(y),month,day).isoformat()
 except ValueError:raise XBRLError('inline_set_transform_lexical_subset')from None


def _scalar_numeric(text,format_name):
 namespace,local=_registry_name(format_name)
 if namespace==TRANSFORMS:return _registry_numeric(text,format_name)
 if namespace not in MODERN_REGISTRIES:raise XBRLError('inline_set_transform_unsupported')
 if local=='fixed-zero':return '0'
 if local not in ('num-dot-decimal','num-comma-decimal'):raise XBRLError('inline_set_transform_unsupported')
 value=re.sub('[ \t\r\n]+',' ',text).strip(' ')
 point=',' if local=='num-comma-decimal' else '.'
 grouping='.' if point==',' else ','
 integer,separator,fraction=value.partition(point)
 whole=integer.replace(grouping,'').replace(' ','').replace('\u00a0','')
 decimal=fraction.replace(' ','').replace('\u00a0','')
 if not re.fullmatch('[0-9]*',whole) or separator and not re.fullmatch('[0-9]+',decimal) or not (whole or decimal):
  raise XBRLError('inline_set_transform_lexical_subset')
 return (whole or '0')+('.'+decimal if separator else '')


def _numeric(text,format_name,scale,sign,transformation_profile=None):
 if len(text)>MAX_VALUE:raise XBRLError('inline_set_value_budget')
 if format_name is not None and transformation_profile in TRANSFORMATION_PROFILES:
  value=_scalar_numeric(text,format_name) if transformation_profile==SCALAR_TRANSFORMATION_PROFILE else _registry_numeric(text,format_name)
  return transformed(value,scale,sign,max_scale=18)
 value=text.strip(' \t\r\n')
 if format_name is not None:
  if format_name==tag(TRANSFORMS,'numdotdecimal'):
   if not re.fullmatch(r'(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?',value):raise XBRLError('inline_set_transform_lexical_subset')
   value=value.replace(',','')
  elif format_name==tag(TRANSFORMS,'numcommadecimal'):
   if not re.fullmatch(r'(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)(?:,[0-9]+)?',value):raise XBRLError('inline_set_transform_lexical_subset')
   value=value.replace('.','').replace(',','.')
  else:raise XBRLError('inline_set_transform_unsupported')
 if not re.fullmatch(r'[+-]?[0-9]+(?:\.[0-9]+)?',value):raise XBRLError('inline_set_plain_numeric_subset')
 return transformed(value,scale,sign,max_scale=18)

def _text(node,*,nonnumeric):
 parts=[];size=0;pending=list(reversed(node.content or node.parts))
 while pending:
  part=pending.pop()
  if isinstance(part,str):
   size+=len(part)
   if size>MAX_VALUE:raise XBRLError('inline_set_value_budget')
   parts.append(part);continue
  if part.name==tag(IX,'exclude'):
   if not nonnumeric:raise XBRLError('inline_set_numeric_exclude_unsupported')
   continue
  if not part.name.startswith('{'+HTML+'}')or part.name.split('}',1)[1]not in PASSIVE:raise XBRLError('inline_set_value_markup_unsupported')
  pending.extend(reversed(part.content or part.parts))
 return ''.join(parts)

def parse_document_set(documents,concepts,*,allow_observed=False,transformation_profile=None):
 if transformation_profile is not None and transformation_profile not in TRANSFORMATION_PROFILES:raise XBRLError('inline_set_transformation_profile_unsupported')
 if type(documents)is not list or not 1<=len(documents)<=MAX_DOCUMENTS:raise XBRLError('inline_set_document_budget')
 supplied={};total=0
 # Gate every supplied original before parsing any XML in the set.
 for entry in documents:
  if type(entry)is not dict or set(entry)!={'uri','raw','manifest'}or type(entry['raw'])is not bytes or not 1<=len(entry['raw'])<=MAX_BYTES:raise XBRLError('inline_set_document_contract')
  key=uri(entry['uri']);total+=len(entry['raw'])
  if total>MAX_SET_BYTES:raise XBRLError('inline_set_byte_budget')
  if key in supplied:raise XBRLError('inline_set_duplicate_document')
  source=validate_manifest(entry['raw'],entry['manifest'],allow_observed)
  if source['origin']=='OBSERVED_OFFICIAL_RESPONSE'and source['source_url']!=key:raise XBRLError('inline_set_source_uri')
  supplied[key]={'raw':entry['raw'],'source':source}
 ordered=sorted(supplied);sources=[{'uri':key,'source':supplied[key]['source']}for key in ordered]
 def identity(s):return(s['issuer_cik'],s['accession'],s['form'],s['filed'],None if s['accepted_at']is None else sec.acceptance_ns(s['accepted_at']),s['amends_accession'],s['origin'])
 first=sources[0]['source']
 if any(identity(row['source'])!=identity(first)for row in sources):raise XBRLError('inline_set_filing_scope')
 set_sha=digest(sources);nodes=[];ids={};continuations={};fact_nodes=[];resources=[];refs=[];linkbase_refs=[];reference_blocks=[];locations={}
 for key in ordered:
  root=parse_xml(supplied[key]['raw'])
  if root.name!=tag(HTML,'html'):raise XBRLError('inline_set_xhtml_profile')
  pending=[(root,False,None)];ordinal=0
  while pending:
   node,in_value,parent=pending.pop();location={'document_uri':key,'document_sha256':supplied[key]['source']['source_sha256'],'node_ordinal':ordinal,'id':node.attrs.get('id')};ordinal+=1;nodes.append((node,location))
   locations[id(node)]=location
   if len(nodes)>MAX_NODES:raise XBRLError('inline_set_node_budget')
   if '{http://www.w3.org/XML/1998/namespace}base'in node.attrs:raise XBRLError('inline_set_xml_base_unsupported')
   if node.name.startswith('{http://www.xbrl.org/2008/inlineXBRL}'):raise XBRLError('inline_set_version_unsupported')
   if 'id'in node.attrs:
    id_=identifier(node.attrs['id'])
    if id_ in ids:raise XBRLError('inline_set_duplicate_id')
    ids[id_]=node
   is_ix=node.name.startswith('{'+IX+'}');kind=node.name.split('}',1)[1]if is_ix else None
   if is_ix and kind not in('header','resources','references','hidden','nonFraction','nonNumeric','continuation','exclude'):raise XBRLError('inline_set_feature_unsupported')
   if is_ix and node.attrs.get('target',''):raise XBRLError('inline_set_named_target_unsupported')
   value=kind in('nonFraction','nonNumeric','continuation')
   if value and in_value:raise XBRLError('inline_set_nested_fact_or_continuation_unsupported')
   if kind=='exclude'and not in_value:raise XBRLError('inline_set_exclude_without_value')
   if kind=='resources':
    if node.text().strip()or any(n.name not in(tag(X,'context'),tag(X,'unit'))for n in node.children):raise XBRLError('inline_set_resource_profile')
    resources.extend(node.children)
   elif kind=='references':
    reference_blocks.append((node,parent))
    for n in node.children:
     if n.name==tag(L,'linkbaseRef'):
      ref=linkbase_reference(n)
      linkbase_refs.append({**ref,'uri':uri(urljoin(key,ref['href'])),'document_uri':key,
                            'document_sha256':location['document_sha256']})
      if len(linkbase_refs)>16:raise XBRLError('inline_set_linkbase_reference_budget')
      continue
     href=n.attrs.get(tag(XL,'href'))
     if n.name!=tag(L,'schemaRef')or n.attrs.get(tag(XL,'type'))!='simple'or type(href)is not str:raise XBRLError('inline_set_reference_profile')
     target=uri(urljoin(key,href));refs.append({'uri':target,'document_uri':key,'document_sha256':location['document_sha256']})
     if len(refs)>32:raise XBRLError('inline_set_schema_reference_budget')
   elif node.name==tag(L,'linkbaseRef') and parent!=tag(IX,'references'):
    raise XBRLError('inline_set_linkbase_reference_location')
   elif kind=='continuation':
    if 'id'not in node.attrs or set(node.attrs)-{'id','continuedAt'}:raise XBRLError('inline_set_continuation_contract')
    continuations[node.attrs['id']]=(node,location)
   elif kind in('nonFraction','nonNumeric'):
    if len(fact_nodes)>=MAX_FACTS:raise XBRLError('inline_set_fact_budget')
    fact_nodes.append((node,location,kind))
   pending.extend((child,in_value or value,node.name)for child in reversed(node.children))
 if linkbase_refs:
  namespaces={};has_root_id=False
  for block,parent in reference_blocks:
   if (parent!=tag(IX,'header') or not block.children or block.text().strip() or
       set(block.attrs)-{'id'} or 'id'in block.attrs and has_root_id):
    raise XBRLError('inline_set_linkbase_reference_target')
   has_root_id|='id'in block.attrs
   for prefix,namespace in block.ns:
    if prefix in namespaces and namespaces[prefix]!=namespace:raise XBRLError('inline_set_reference_namespace_conflict')
    namespaces[prefix]=namespace
 if not resources or not fact_nodes:raise XBRLError('inline_set_resources_and_facts_required')
 virtual=Node(tag(X,'xbrl'),{},());virtual.children.extend(resources);traces=[];used=set();trace_bytes=0
 for node,location,kind in fact_nodes:
  nonnumeric=kind=='nonNumeric';nil=node.attrs.get(tag(I,'nil'),'false')
  if any(k in node.attrs for k in('tupleRef','tupleID','order'))or node.attrs.get('escape','false')not in('false','0'):raise XBRLError('inline_set_fact_feature_unsupported')
  if not nonnumeric and 'continuedAt'in node.attrs:raise XBRLError('inline_set_numeric_continuation_unsupported')
  if nil in('true','1')and 'continuedAt'in node.attrs:raise XBRLError('inline_set_nil_continuation')
  text=_text(node,nonnumeric=nonnumeric);segments=[location];next_id=node.attrs.get('continuedAt');chain=set()
  while next_id is not None:
   identifier(next_id)
   if len(chain)>=MAX_CHAIN:raise XBRLError('inline_set_chain_budget')
   if next_id in chain:raise XBRLError('inline_set_continuation_cycle')
   if next_id in used:raise XBRLError('inline_set_shared_continuation_unsupported')
   if next_id not in continuations:raise XBRLError('inline_set_continuation_missing_or_wrong_kind')
   chain.add(next_id);used.add(next_id);part,part_location=continuations[next_id];text+=_text(part,nonnumeric=True);segments.append(part_location)
   if len(text)>MAX_VALUE:raise XBRLError('inline_set_value_budget')
   next_id=part.attrs.get('continuedAt')
  format_name=qname(node.attrs['format'],node)if 'format'in node.attrs else None;scale=node.attrs.get('scale','0');sign=node.attrs.get('sign')
  name=qname(node.attrs.get('name',''),node)
  if nonnumeric and(name in concepts or any(k in node.attrs for k in('unitRef','decimals','precision'))):raise XBRLError('inline_set_fact_kind_conflict')
  if not nonnumeric and 'unitRef'not in node.attrs:raise XBRLError('inline_set_numeric_unit_required')
  if nil in('true','1'):
   if any(k in node.attrs for k in('scale','sign','format')):raise XBRLError('inline_set_nonnumeric_or_nil_transform')
   value=text
  elif nonnumeric:
   if 'scale'in node.attrs or 'sign'in node.attrs:raise XBRLError('inline_set_nonnumeric_or_nil_transform')
   value=_nonnumeric(text,format_name,transformation_profile)
  else:value=_numeric(text,format_name,scale,sign,transformation_profile)
  attrs={k:v for k,v in node.attrs.items()if k in('contextRef','unitRef','decimals','precision','id',tag(I,'nil'))}
  virtual.children.append(Node(name,attrs,node.ns,parts=[value],length=len(value)))
  trace={'kind':kind,'expanded_concept':name,'segments':segments,'extracted_text':text,'transformed_lexical':value,'format':format_name,'scale':scale if not nonnumeric else None,'sign':sign}
  trace_bytes+=len(canonical(trace))
  if trace_bytes>MAX_OUTPUT:raise XBRLError('inline_set_trace_budget')
  traces.append(trace)
 if used!=set(continuations):raise XBRLError('inline_set_unreferenced_continuation_unsupported')
 source=copy.deepcopy(first);source.update(source_sha256=set_sha,source_url=None,received_at=None,permission_reference_sha256=None,source_hash_kind='DERIVED_DOCUMENT_SET_MANIFEST_V1')
 result=_interpret_instance(virtual,source,concepts);result.pop('canonical_sha256');result['schema']='gig.sec.xbrl.inline_set.v1';mapping={}
 for fact,trace in zip(result['facts'],traces):
  old=fact.pop('source_fact_id');fact['inline_source_segments']=trace['segments'];fact['source_fact_id']=digest({'document_set_sha256':set_sha,'fact':fact});mapping[old]=fact['source_fact_id']
 for conflict in result['conflicts']:conflict['source_fact_ids']=[mapping[v]for v in conflict['source_fact_ids']]
 result['document_set']={'schema':'gig.sec.xbrl.document_set.v1','sha256':set_sha,'documents':sources,'resource_sources':[{'kind':r.name,**locations[id(r)]}for r in resources],'schema_references':refs,'profile':'DEFAULT_TARGET_IX11_SET_V1','facts':traces,'receipt_authority':'Original per-document receipts retained;aggregate receipt unknown','limitations':['Narrow2015numeric transforms only','No named targets,tuples,escaped HTML,nested facts or full DTS/schema validation','No inferred source coverage or complete financial statements']}
 if linkbase_refs:result['document_set']['linkbase_references']=linkbase_refs
 if transformation_profile is not None:
  result['document_set']['transformation_profile']=transformation_profile
  result['document_set']['limitations'][0]=(
   'Bounded Registry3–5 decimal, fixed-value and four-digit date functions only'
   if transformation_profile==SCALAR_TRANSFORMATION_PROFILE else
   'Bounded Registry3 numeric functions only;not complete registry conformance')
 result['completeness']='BOUNDED_SUPPLIED_INLINE_SET_NOT_COMPLETE_SCHEMA_DRS_STATEMENTS_OR_HISTORY'
 if len(canonical(result))>MAX_OUTPUT:raise XBRLError('inline_set_output_budget')
 result['canonical_sha256']=digest(result);return result
