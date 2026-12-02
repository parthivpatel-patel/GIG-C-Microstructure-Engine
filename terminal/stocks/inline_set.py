"""Explicit bounded target projections of Inline XBRL 1.1 document sets.

Preserves ordered text,original document identities and continuation lineage.
Only documented numeric and scalar transformation subsets are admitted. This is not
HTML rendering,full inline-XBRL/schema validation or complete financial statements.
"""
import copy,re
from datetime import date
from fractions import Fraction
from urllib.parse import urljoin
from .xbrl_instance import X,L,I,XL,MAX_BYTES,MAX_FACTS,Node,tag,parse_xml,qname,identifier,validate_manifest,_interpret_instance,digest,canonical,XBRLError,linkbase_reference
from .inline_xbrl import IX,HTML,transformed
from .xbrl_dts import uri
from .inline_sec_transforms import SEC_TRANSFORMS,transform_sec_nonnumeric,transform_sec_numeric,transform_locale_date
from . import sec

MAX_DOCUMENTS=8;MAX_SET_BYTES=8*1024*1024;MAX_NODES=60000;MAX_VALUE=16384;MAX_CHAIN=32;MAX_OUTPUT=8*1024*1024
TRANSFORMS='http://www.xbrl.org/inlineXBRL/transformation/2015-02-26'
TRANSFORMATION_PROFILE='REGISTRY_2015_NUMERIC_V2'
SCALAR_TRANSFORMATION_PROFILE='REGISTRY_2015_2022_SCALAR_V3'
SHORT_YEAR_TRANSFORMATION_PROFILE='REGISTRY_2015_2022_SCALAR_V4'
SEC_TRANSFORMATION_PROFILE='REGISTRY_2015_2022_SEC_V5'
SCALAR_TRANSFORMATION_PROFILES=(SCALAR_TRANSFORMATION_PROFILE,SHORT_YEAR_TRANSFORMATION_PROFILE,SEC_TRANSFORMATION_PROFILE)
TRANSFORMATION_PROFILES=(TRANSFORMATION_PROFILE,*SCALAR_TRANSFORMATION_PROFILES)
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
# Bounded dates use ASCII digits and English month names. V4 also admits the
# Registry 4/5 short-year rule for the verified Gregorian date functions.
SHORT_YEAR_DATES={
 'date-month-day-year','date-day-month-year','date-year-month-day',
 'date-monthname-day-year-en','date-day-monthname-year-en',
 'date-month-year','date-year-month','date-monthname-year-en','date-year-monthname-en',
}


def _date_year(token):
 return int(token)+(2000 if len(token)<4 else 0)


def _registry_name(format_name):
 namespace,separator,local=format_name.partition('}')
 if not separator or not namespace.startswith('{'):
  raise XBRLError('inline_set_transform_unsupported')
 return namespace[1:],local


def _nonnumeric(text,format_name,profile):
 if format_name is None:return text
 if profile not in SCALAR_TRANSFORMATION_PROFILES or type(format_name)is not str:
  raise XBRLError('inline_set_nonnumeric_or_nil_transform')
 namespace,local=_registry_name(format_name)
 if namespace==SEC_TRANSFORMS:
  if profile!=SEC_TRANSFORMATION_PROFILE:raise XBRLError('inline_set_transform_unsupported')
  return transform_sec_nonnumeric(text,local)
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
 short_year=profile in (SHORT_YEAR_TRANSFORMATION_PROFILE,SEC_TRANSFORMATION_PROFILE) and namespace in MODERN_REGISTRIES and local in SHORT_YEAR_DATES
 if profile==SEC_TRANSFORMATION_PROFILE and namespace in MODERN_REGISTRIES:
  locale_result=transform_locale_date(value,local,True)
  if locale_result is not None:return locale_result
 year=r'([0-9]{4}|[0-9]{1,2})' if short_year else r'([0-9]{4})'
 short=r'([0-9]{1,2})'
 if namespace in MODERN_REGISTRIES and local in PARTIAL_DATES:
  order=PARTIAL_DATES[local]
  fields={'y':year,'m':short,'d':DAY if 'M'in order else short,'M':'('+MONTH_NAME+')'}
  match=re.fullmatch(DATE_SEPARATOR.join(fields[part]for part in order),value)
  if match is None:raise XBRLError('inline_set_transform_lexical_subset')
  components=dict(zip(order,match.groups()))
  month=MONTHS[components['M']] if 'M'in components else int(components['m'])
  try:
   if 'y'in components:return date(_date_year(components['y']),month,1).isoformat()[:7]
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
 try:return date(_date_year(y),month,day).isoformat()
 except ValueError:raise XBRLError('inline_set_transform_lexical_subset')from None


APOSTROPHES="'`´’′"
WIDE_DECIMAL_DIGITS=str.maketrans('０１２３４５６７８９','0123456789')


def _normalized_unsigned_decimal(whole,fraction):
 whole=whole.lstrip('0') or '0'
 fraction=fraction.rstrip('0')
 return whole+('.'+fraction if fraction else '')


def _unit_decimal(text,apostrophes):
 # Registry 4/5 §4.1. Separate major and minor denominations remain lexical;
 # the reported monetary unit still comes from the fact's xbrli:unit.
 digits='0-9０-９'
 punctuation=re.escape('.,，'+(APOSTROPHES+'＇' if apostrophes else ''))
 match=re.fullmatch(f'([{digits}{punctuation}]+)[^{digits}{punctuation}][^{digits}]*([{digits}]{{1,2}})[^{digits}]*',text)
 if not match:raise XBRLError('inline_set_transform_lexical_subset')
 whole=re.sub('[^0-9]','',match[1].translate(WIDE_DECIMAL_DIGITS))
 if not whole:raise XBRLError('inline_set_transform_lexical_subset')
 minor=match[2].translate(WIDE_DECIMAL_DIGITS).zfill(2)
 return _normalized_unsigned_decimal(whole,minor)


def _scalar_numeric(text,format_name,profile=None):
 namespace,local=_registry_name(format_name)
 if namespace==SEC_TRANSFORMS:
  if profile!=SEC_TRANSFORMATION_PROFILE:raise XBRLError('inline_set_transform_unsupported')
  return transform_sec_numeric(text,local)
 if namespace==TRANSFORMS:return _registry_numeric(text,format_name)
 if namespace not in MODERN_REGISTRIES:raise XBRLError('inline_set_transform_unsupported')
 if local=='fixed-zero':return '0'
 apostrophes=local.endswith('-apos')
 if apostrophes and namespace!=MODERN_REGISTRIES[1]:raise XBRLError('inline_set_transform_unsupported')
 name=local.removesuffix('-apos')
 value=re.sub('[ \t\r\n]+',' ',text).strip(' ')
 if name=='num-unit-decimal':
  if len(value)>256:raise XBRLError('inline_set_transform_lexical_subset')
  return _unit_decimal(value,apostrophes)
 if name not in ('num-dot-decimal','num-comma-decimal'):raise XBRLError('inline_set_transform_unsupported')
 point=',' if name=='num-comma-decimal' else '.'
 grouping='.' if point==',' else ','
 integer,separator,fraction=value.partition(point)
 whole=integer.replace(grouping,'').replace(' ','').replace('\u00a0','')
 if apostrophes:whole=whole.translate(str.maketrans('','',APOSTROPHES))
 decimal=fraction.replace(' ','').replace('\u00a0','')
 if not re.fullmatch('[0-9]*',whole) or separator and not re.fullmatch('[0-9]+',decimal) or not (whole or decimal):
  raise XBRLError('inline_set_transform_lexical_subset')
 if apostrophes:return _normalized_unsigned_decimal(whole,decimal)
 return (whole or '0')+('.'+decimal if separator else '')


def _numeric(text,format_name,scale,sign,transformation_profile=None):
 if len(text)>MAX_VALUE:raise XBRLError('inline_set_value_budget')
 if format_name is not None and transformation_profile in TRANSFORMATION_PROFILES:
  value=_scalar_numeric(text,format_name,transformation_profile) if transformation_profile in SCALAR_TRANSFORMATION_PROFILES else _registry_numeric(text,format_name)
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


NONFRACTION=tag(IX,'nonFraction')
NUMERIC_NESTING_SCHEMA='gig.sec.inline_nonfraction_nesting.v1'


def _nested_numeric_values(fact_nodes,transformation_profile):
 # Inline XBRL 1.1 §§10.1–10.2: each wrapper takes the leaf's authored
 # text, then transforms it using its own sign and accuracy declaration.
 indices={id(node):index for index,(node,_,_) in enumerate(fact_nodes)}
 values={};edges=[];members=set()
 for index,(node,_,kind) in enumerate(fact_nodes):
  if kind!='nonFraction' or not any(child.name==NONFRACTION for child in node.children):continue
  if len(node.children)!=1 or node.text():raise XBRLError('inline_set_nested_numeric_content')
  child=node.children[0]
  child_index=indices[id(child)]
  edges.append({'parent':index,'child':child_index})
  members.update((index,child_index))
 for index in sorted(members,reverse=True):
  node=fact_nodes[index][0];attrs=node.attrs
  if (set(attrs)-{'name','contextRef','unitRef','decimals','precision','format','scale','sign','id','target',tag(I,'nil')} or
      attrs.get(tag(I,'nil'),'false') not in ('false','0') or
      ('decimals' in attrs)==('precision' in attrs)):
   raise XBRLError('inline_set_nested_numeric_attributes')
  identifier(attrs.get('contextRef'));identifier(attrs.get('unitRef'))
  fmt=qname(attrs['format'],node) if 'format'in attrs else None
  if fmt is not None and transformation_profile not in SCALAR_TRANSFORMATION_PROFILES:
   raise XBRLError('inline_set_nested_numeric_transform_profile')
  scale=attrs.get('scale')
  if scale is not None and (not re.fullmatch('[+-]?[0-9]{1,2}',scale) or abs(int(scale))>18):
   raise XBRLError('inline_set_nested_numeric_attributes')
  properties=(fmt,None if scale is None else int(scale),attrs['unitRef'])
  if node.children:
   child_index=indices.get(id(node.children[0]))
   if child_index not in values:raise XBRLError('inline_set_nested_numeric_content')
   text,child_properties=values[child_index]
   if (properties!=child_properties or
       attrs.get('target','')!=node.children[0].attrs.get('target','')):
    raise XBRLError('inline_set_nested_numeric_property_mismatch')
  else:
   text=node.text()
   if not text or fmt is None and not re.fullmatch(r'\+?[0-9]+(?:\.[0-9]+)?',text.strip(' \t\r\n')):
    raise XBRLError('inline_set_nested_numeric_content')
  values[index]=text,properties
 return values,edges


def validate_numeric_nesting(document_set,facts):
 if 'numeric_nesting' not in document_set:return
 profile=document_set['numeric_nesting'];traces=document_set['facts']
 if (type(profile)is not dict or set(profile)!={'schema','edges'} or profile['schema']!=NUMERIC_NESTING_SCHEMA or
     type(profile['edges'])is not list or not 1<=len(profile['edges'])<len(traces) or len(traces)!=len(facts)):
  raise XBRLError('inline_set_retained_numeric_nesting')
 previous=-1
 for edge in profile['edges']:
  if type(edge)is not dict or set(edge)!={'parent','child'}:
   raise XBRLError('inline_set_retained_numeric_nesting')
  i,j=edge['parent'],edge['child']
  if type(i)is not int or type(j)is not int or not previous<i<j<len(traces) or j!=i+1:
   raise XBRLError('inline_set_retained_numeric_nesting')
  parent,child=traces[i],traces[j]
  outer,inner=parent['segments'][0],child['segments'][0]
  if (outer['document_uri']!=inner['document_uri'] or inner['node_ordinal']!=outer['node_ordinal']+1 or
      any(trace['kind']!='nonFraction' or len(trace['segments'])!=1 or fact['nil'] or
          (fact['decimals'] is None)==(fact['precision'] is None) or
          not isinstance(trace['scale'],str) or not re.fullmatch('[+-]?[0-9]{1,2}',trace['scale'])
          for trace,fact in ((parent,facts[i]),(child,facts[j]))) or
      parent['format']!=child['format'] or int(parent['scale'])!=int(child['scale']) or
      facts[i]['unit_ref']!=facts[j]['unit_ref'] or parent['extracted_text']!=child['extracted_text'] or
      (parent['format'] is not None and document_set.get('transformation_profile') not in SCALAR_TRANSFORMATION_PROFILES) or
      not parent['extracted_text'] or (parent['format'] is None and not re.fullmatch(
       r'\+?[0-9]+(?:\.[0-9]+)?',parent['extracted_text'].strip(' \t\r\n')))):
   raise XBRLError('inline_set_retained_numeric_nesting')
  previous=i

FOOTNOTE_ROLE='http://www.xbrl.org/2003/role/footnote'
FOOTNOTE_LINK_ROLE='http://www.xbrl.org/2003/role/link'
FOOTNOTE_ARCROLE='http://www.xbrl.org/2003/arcrole/fact-footnote'
XML_LANG=tag('http://www.w3.org/XML/1998/namespace','lang')
NCNAME=re.compile(r'[A-Za-z_][A-Za-z0-9_.-]{0,127}\Z')


def _value_chain(node,location,continuations,used,*,nonnumeric,plain=False):
 if plain and node.children:raise XBRLError('oim_inline_footnote_markup_outside_profile')
 text=_text(node,nonnumeric=nonnumeric)
 segments=[location]
 next_id=node.attrs.get('continuedAt');chain=set()
 while next_id is not None:
  identifier(next_id)
  if len(chain)>=MAX_CHAIN:raise XBRLError('inline_set_chain_budget')
  if next_id in chain:raise XBRLError('inline_set_continuation_cycle')
  if next_id in used:raise XBRLError('inline_set_shared_continuation_unsupported')
  if next_id not in continuations:raise XBRLError('inline_set_continuation_missing_or_wrong_kind')
  chain.add(next_id);used.add(next_id)
  part,part_location=continuations[next_id]
  if plain and part.children:raise XBRLError('oim_inline_footnote_markup_outside_profile')
  text+=_text(part,nonnumeric=True);segments.append(part_location)
  if len(text)>MAX_VALUE:raise XBRLError('inline_set_value_budget')
  next_id=part.attrs.get('continuedAt')
 return text,segments


EXPLANATORY_ARCROLE='http://www.xbrl.org/2009/arcrole/fact-explanatoryFact'


def _footnote_relationships(footnotes,relationships,source_facts,selected_facts,*,explanatory_facts=False):
 # Inline XBRL 1.1 §§6 and 13.2: the fact's target determines which
 # XBRL instance gets the footnote resource. Validate the whole IXDS first.
 notes={note['id']:note for note in footnotes}
 linked=set();selected_notes=set();arcs=[];explanatory=[];seen=set();explanatory_seen=set()
 components={}
 def component(fact):
  while fact in components:fact=components[fact]
  return fact
 allowed_arcroles=(FOOTNOTE_ARCROLE,EXPLANATORY_ARCROLE) if explanatory_facts else (FOOTNOTE_ARCROLE,)
 for node,location in relationships:
  attrs=node.attrs
  arcrole=attrs.get('arcrole',FOOTNOTE_ARCROLE)
  if (set(attrs)-{'fromRefs','toRefs','arcrole','linkRole','order'} or node.children or node.text().strip() or
      arcrole not in allowed_arcroles or
      attrs.get('linkRole',FOOTNOTE_LINK_ROLE)!=FOOTNOTE_LINK_ROLE):
   raise XBRLError('inline_set_footnote_relationship_profile')
  is_note=arcrole==FOOTNOTE_ARCROLE
  sources=re.split(r'[ \t\r\n]+',attrs.get('fromRefs','').strip(' \t\r\n'))
  targets=re.split(r'[ \t\r\n]+',attrs.get('toRefs','').strip(' \t\r\n'))
  order=attrs.get('order')
  if order is not None and not re.fullmatch(r'[+-]?(?:[0-9]{1,24}(?:\.[0-9]{0,12})?|\.[0-9]{1,12})',order):
   raise XBRLError('inline_set_footnote_relationship_order')
  allowed_targets=notes if is_note else source_facts
  if (not 1<=len(sources)<=32 or len(set(sources))!=len(sources) or
      any(not NCNAME.fullmatch(key) or key not in source_facts for key in sources) or
      not 1<=len(targets)<=32 or len(set(targets))!=len(targets) or
      any(not NCNAME.fullmatch(key) or key not in allowed_targets for key in targets)):
   raise XBRLError('inline_set_footnote_relationship_endpoints')
  for source in sources:
   for target in targets:
    key=(source,target)
    pairs=seen if is_note else explanatory_seen
    if key in pairs:raise XBRLError('inline_set_footnote_relationship_duplicate')
    if not is_note:
     start,end=component(source),component(target)
     if start==end:raise XBRLError('inline_set_explanatory_fact_cycle')
     components[start]=end
    pairs.add(key)
    if is_note:linked.add(target)
    if len(seen)+len(explanatory_seen)>256:raise XBRLError('inline_set_footnote_relationship_budget')
    if is_note and source in selected_facts:
     arcs.append({'source_fact_id':selected_facts[source],'footnote_id':target,'order':order,'source':location})
     selected_notes.add(target)
    elif not is_note and (source in selected_facts or target in selected_facts):
     if source not in selected_facts or target not in selected_facts:
      raise XBRLError('inline_set_explanatory_fact_cross_target')
     explanatory.append({'source_fact_id':selected_facts[source],'target_fact_id':selected_facts[target],'order':order,'source':location})
 if notes.keys()!=linked:raise XBRLError('inline_set_unlinked_footnote_unsupported')
 if not arcs and not explanatory:return None
 core={'schema':'gig.sec.inline_text_footnotes.v1','arcrole':FOOTNOTE_ARCROLE,
       'link_role':FOOTNOTE_LINK_ROLE,'notes':[n for n in footnotes if n['id'] in selected_notes],
       'relationships':arcs}
 if explanatory:core['explanatory_relationships']=explanatory
 return {**core,'sha256':digest(core)}


FRACTION=tag(IX,'fraction')
FRACTION_COMPONENTS={tag(IX,name):name for name in ('numerator','denominator')}
FRACTION_REASON='INLINE_FRACTION_OUTSIDE_DECIMAL_ACCOUNTING_PROFILE'


def _fraction_fact(node,location,locations,transformation_profile):
 # Inline XBRL 1.1 §7. Apply each component's transform, scaling and sign
 # independently. Keep the two source values as well as their exact ratio.
 attrs=node.attrs
 if set(attrs)-{'contextRef','unitRef','name','id','target',tag(I,'nil')}:
  raise XBRLError('inline_set_fraction_attributes')
 context_ref=identifier(attrs.get('contextRef'));unit_ref=identifier(attrs.get('unitRef'))
 nil=attrs.get(tag(I,'nil'),'false')
 if nil not in ('true','false','1','0'):raise XBRLError('inline_set_fraction_nil')
 nil=nil in ('true','1')
 components={};pending=list(reversed(node.children))
 while pending:
  child=pending.pop()
  if child.name not in FRACTION_COMPONENTS:
   if child.name!=FRACTION and (
       not child.name.startswith('{'+HTML+'}')or child.name.split('}',1)[1]not in PASSIVE):
    raise XBRLError('inline_set_fraction_content')
   pending.extend(reversed(child.children));continue
  part=FRACTION_COMPONENTS[child.name]
  if nil or part in components or set(child.attrs)-{'format','scale','sign'}:
   raise XBRLError('inline_set_fraction_component')
  text=_text(child,nonnumeric=False)
  fmt=qname(child.attrs['format'],child)if 'format'in child.attrs else None
  if fmt is None and not re.fullmatch(r'\+?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)',text.strip(' \t\r\n')):
   raise XBRLError('inline_set_fraction_component_lexical')
  token=text.strip(' \t\r\n')
  if fmt is None:
   if token.startswith(('.', '+.')):token=token.replace('.','0.',1)
   if token.endswith('.'):token+='0'
  scale=child.attrs.get('scale','0');sign=child.attrs.get('sign')
  lexical=_numeric(text if fmt is not None else token,fmt,scale,sign,transformation_profile)
  components[part]={'extracted_text':text,'transformed_lexical':lexical,'format':fmt,
                    'scale':scale,'sign':sign,'source':locations[id(child)]}
 ratio=None
 if not nil:
  if components.keys()!={'numerator','denominator'}:raise XBRLError('inline_set_fraction_components_required')
  denominator=Fraction(components['denominator']['transformed_lexical'])
  if not denominator:raise XBRLError('inline_set_fraction_zero_denominator')
  exact=Fraction(components['numerator']['transformed_lexical'])/denominator
  ratio={'numerator':str(exact.numerator),'denominator':str(exact.denominator)}
 return {'name':qname(attrs.get('name',''),node),'reason':FRACTION_REASON,'context_ref':context_ref,
         'unit_ref':unit_ref,'nil':nil,'components':components,'exact_value':ratio,'source':location}


def _target_reference_blocks(blocks):
 # Inline XBRL 1.1 §12.1.2. Namespace and root ID constraints are per target.
 namespaces={};root_id=None;default_namespaces=set()
 for block,parent in blocks:
  if (parent!=tag(IX,'header') or not block.children or block.text().strip() or
      set(block.attrs)-{'id','target'} or 'id'in block.attrs and
      (root_id is not None or not NCNAME.fullmatch(block.attrs['id']))):
   raise XBRLError('inline_set_target_reference_contract')
  root_id=block.attrs.get('id',root_id)
  default_namespaces.add(dict(block.ns).get(None)or None)
  for prefix,namespace in block.ns:
   if prefix in namespaces and namespaces[prefix]!=namespace:raise XBRLError('inline_set_reference_namespace_conflict')
   namespaces[prefix]=namespace
 if len(default_namespaces)>1:raise XBRLError('inline_set_reference_namespace_conflict')
 return root_id


def parse_document_set(documents,concepts,*,allow_observed=False,transformation_profile=None,target_name=None,plain_footnotes=False,preserve_text_language=False,explanatory_facts=False,preserve_fact_namespaces=False):
 # None retains the legacy default-only profile. An explicit empty string selects
 # the default target of a multi-target set, while an NCName selects a named target.
 if target_name is not None and (type(target_name)is not str or target_name and not NCNAME.fullmatch(target_name)):
  raise XBRLError('inline_set_target_name')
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
 set_sha=digest(sources);nodes=[];ids={};continuations={};fact_nodes=[];resources=[];refs=[];linkbase_refs=[];reference_blocks=[];locations={};footnote_nodes=[];relationship_nodes=[];targets={};target_facts=set();reference_count=linkbase_count=0
 text_languages={}
 for key in ordered:
  root=parse_xml(supplied[key]['raw'])
  if root.name!=tag(HTML,'html'):raise XBRLError('inline_set_xhtml_profile')
  pending=[(root,False,None,None,None)];ordinal=0
  while pending:
   node,in_value,parent,inherited_language,enclosing_fraction=pending.pop()
   language=node.attrs.get(XML_LANG,inherited_language)
   location={'document_uri':key,'document_sha256':supplied[key]['source']['source_sha256'],'node_ordinal':ordinal,'id':node.attrs.get('id')};ordinal+=1;nodes.append((node,location))
   locations[id(node)]=location
   if len(nodes)>MAX_NODES:raise XBRLError('inline_set_node_budget')
   if '{http://www.w3.org/XML/1998/namespace}base'in node.attrs:raise XBRLError('inline_set_xml_base_unsupported')
   if node.name.startswith('{http://www.xbrl.org/2008/inlineXBRL}'):raise XBRLError('inline_set_version_unsupported')
   if 'id'in node.attrs:
    id_=identifier(node.attrs['id'])
    if id_ in ids:raise XBRLError('inline_set_duplicate_id')
    ids[id_]=node
   is_ix=node.name.startswith('{'+IX+'}');kind=node.name.split('}',1)[1]if is_ix else None
   if is_ix and kind not in('header','resources','references','hidden','nonFraction','nonNumeric','continuation','exclude','footnote','relationship','fraction','numerator','denominator'):raise XBRLError('inline_set_feature_unsupported')
   target=node.attrs.get('target','')if is_ix else ''
   if target_name is None and target:raise XBRLError('inline_set_named_target_unsupported')
   if target_name is not None and is_ix and 'target'in node.attrs and (
       kind not in('references','nonFraction','nonNumeric','fraction')or not NCNAME.fullmatch(target)):
    raise XBRLError('inline_set_target_attribute')
   value=kind in('nonFraction','nonNumeric','continuation','footnote','fraction')
   if value and in_value and not (kind=='nonFraction'and parent==NONFRACTION or
                                  kind=='fraction'and enclosing_fraction is not None):
    raise XBRLError('inline_set_nested_fact_or_continuation_unsupported')
   if kind=='fraction':
    if enclosing_fraction is not None:
     if node.attrs.get(tag(I,'nil'))in('true','1') or enclosing_fraction.attrs.get(tag(I,'nil'))in('true','1'):
      raise XBRLError('inline_set_nested_fraction_nil')
     if node.attrs.get('unitRef')!=enclosing_fraction.attrs.get('unitRef'):
      raise XBRLError('inline_set_nested_fraction_unit')
     if node.attrs.get('target','')!=enclosing_fraction.attrs.get('target',''):
      raise XBRLError('inline_set_nested_fraction_target')
    enclosing_fraction=node
   if kind in('numerator','denominator') and enclosing_fraction is None:
    raise XBRLError('inline_set_fraction_component_location')
   if kind=='exclude'and not in_value:raise XBRLError('inline_set_exclude_without_value')
   if kind=='resources':
    if target_name is not None and parent!=tag(IX,'header'):raise XBRLError('inline_set_target_resource_location')
    if node.text().strip()or any(n.name not in(tag(X,'context'),tag(X,'unit'),tag(IX,'relationship'))for n in node.children):raise XBRLError('inline_set_resource_profile')
    resources.extend(n for n in node.children if n.name!=tag(IX,'relationship'))
   elif kind=='references':
    if target_name is None:reference_blocks.append((node,parent))
    else:targets.setdefault(target,[]).append((node,parent))
    selected=target_name is None or target==target_name
    for n in node.children:
     if n.name==tag(L,'linkbaseRef'):
      ref=linkbase_reference(n)
      resolved=uri(urljoin(key,ref['href']))
      if selected:linkbase_refs.append({**ref,'uri':resolved,'document_uri':key,
                                       'document_sha256':location['document_sha256']})
      linkbase_count+=1
      if linkbase_count>16:raise XBRLError('inline_set_linkbase_reference_budget')
      continue
     href=n.attrs.get(tag(XL,'href'))
     if n.name!=tag(L,'schemaRef')or n.attrs.get(tag(XL,'type'))!='simple'or type(href)is not str:raise XBRLError('inline_set_reference_profile')
     resolved=uri(urljoin(key,href))
     if selected:refs.append({'uri':resolved,'document_uri':key,'document_sha256':location['document_sha256']})
     reference_count+=1
     if reference_count>32:raise XBRLError('inline_set_schema_reference_budget')
   elif node.name==tag(L,'linkbaseRef') and parent!=tag(IX,'references'):
    raise XBRLError('inline_set_linkbase_reference_location')
   elif kind=='footnote':
    if len(footnote_nodes)>=64:raise XBRLError('inline_set_footnote_budget')
    footnote_nodes.append((node,location,language))
   elif kind=='relationship':
    if parent!=tag(IX,'resources'):raise XBRLError('inline_set_footnote_relationship_location')
    if len(relationship_nodes)>=256:raise XBRLError('inline_set_footnote_relationship_budget')
    relationship_nodes.append((node,location))
   elif kind=='continuation':
    if 'id'not in node.attrs or set(node.attrs)-{'id','continuedAt'}:raise XBRLError('inline_set_continuation_contract')
    continuations[node.attrs['id']]=(node,location)
   elif kind in('nonFraction','nonNumeric','fraction'):
    if len(fact_nodes)>=MAX_FACTS:raise XBRLError('inline_set_fact_budget')
    fact_nodes.append((node,location,kind))
    if preserve_text_language and kind=='nonNumeric' and language is not None:
     text_languages[id(node)]=language
    target_facts.add(target)
   pending.extend((child,in_value or value,node.name,language,enclosing_fraction)for child in reversed(node.children))
 if target_name is not None:
  if target_name not in target_facts:raise XBRLError('inline_set_selected_target_missing')
  if not target_facts.issubset(targets):raise XBRLError('inline_set_target_references_required')
  if len(targets)>8:raise XBRLError('inline_set_target_budget')
  target_root_ids={name:_target_reference_blocks(blocks)for name,blocks in targets.items()}
 elif linkbase_refs:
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
 nested_values,nested_edges=_nested_numeric_values(fact_nodes,transformation_profile)
 if (target_name is not None or any(kind=='fraction'for _,_,kind in fact_nodes))and nested_edges:
  indexes={index:selected for selected,index in enumerate(
   i for i,(node,_,kind) in enumerate(fact_nodes)if kind!='fraction'and
   (target_name is None or node.attrs.get('target','')==target_name))}
  nested_edges=[{'parent':indexes[edge['parent']],'child':indexes[edge['child']]}
                for edge in nested_edges if edge['parent'] in indexes]
 virtual=Node(tag(X,'xbrl'),{},());virtual.children.extend(resources);traces=[];fractions=[];fraction_component_locations=set();used=set();trace_bytes=0
 resource_ids={id(resource)for resource in resources}
 for index,(node,location,kind) in enumerate(fact_nodes):
  selected=target_name is None or node.attrs.get('target','')==target_name
  if kind=='fraction':
   fraction=_fraction_fact(node,location,locations,transformation_profile)
   if fraction['name']in concepts:raise XBRLError('inline_set_fraction_selected_decimal_concept')
   for ref,resource_name in ((fraction['context_ref'],tag(X,'context')),(fraction['unit_ref'],tag(X,'unit'))):
    resource=ids.get(ref)
    if resource is None or resource.name!=resource_name or id(resource)not in resource_ids:
     raise XBRLError('inline_set_fraction_resource_reference')
   fraction_component_locations.update((part['source']['document_uri'],part['source']['node_ordinal'])
                                       for part in fraction['components'].values())
   if selected:
    fraction['source_fact_id']=digest({'document_set_sha256':set_sha,'target_name':target_name,'fraction':fraction})
    trace_bytes+=len(canonical(fraction))
    if trace_bytes>MAX_OUTPUT:raise XBRLError('inline_set_trace_budget')
    fractions.append(fraction)
   continue
  nonnumeric=kind=='nonNumeric';nil=node.attrs.get(tag(I,'nil'),'false')
  if any(k in node.attrs for k in('tupleRef','tupleID','order'))or node.attrs.get('escape','false')not in('false','0'):raise XBRLError('inline_set_fact_feature_unsupported')
  if not nonnumeric and 'continuedAt'in node.attrs:raise XBRLError('inline_set_numeric_continuation_unsupported')
  if nil in('true','1')and 'continuedAt'in node.attrs:raise XBRLError('inline_set_nil_continuation')
  if index in nested_values:text,segments=nested_values[index][0],[location]
  else:text,segments=_value_chain(node,location,continuations,used,nonnumeric=nonnumeric)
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
  if id(node) in text_languages:attrs[XML_LANG]=text_languages[id(node)]
  if target_name is not None:
   for attr,resource_name in (('contextRef',tag(X,'context')),('unitRef',tag(X,'unit'))):
    if attr=='unitRef'and attr not in attrs:continue
    resource=ids.get(attrs.get(attr))
    if resource is None or resource.name!=resource_name or id(resource)not in resource_ids:
     raise XBRLError('inline_set_target_resource_reference')
   if node.attrs.get('target','')!=target_name:continue
  virtual.children.append(Node(name,attrs,node.ns,parts=[value],length=len(value)))
  trace={'kind':kind,'expanded_concept':name,'segments':segments,'extracted_text':text,'transformed_lexical':value,'format':format_name,'scale':scale if not nonnumeric else None,'sign':sign}
  trace_bytes+=len(canonical(trace))
  if trace_bytes>MAX_OUTPUT:raise XBRLError('inline_set_trace_budget')
  traces.append(trace)
 footnotes=[]
 for node,location,language in footnote_nodes:
  attrs=node.attrs;note_id=attrs.get('id','');title=attrs.get('title')
  if (set(attrs)-{'id','continuedAt','title','footnoteRole',XML_LANG} or not NCNAME.fullmatch(note_id) or
      attrs.get('footnoteRole',FOOTNOTE_ROLE)!=FOOTNOTE_ROLE or
      not language or not re.fullmatch(r'[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,4}',language) or
      title is not None and len(title)>512):
   raise XBRLError('inline_set_footnote_profile')
  text,segments=_value_chain(node,location,continuations,used,nonnumeric=True,plain=plain_footnotes)
  if not text.strip():raise XBRLError('inline_set_footnote_text_required')
  note={'id':note_id,'language':language,'title':title,'text':text,'role':FOOTNOTE_ROLE,'segments':segments}
  trace_bytes+=len(canonical(note))
  if trace_bytes>MAX_OUTPUT:raise XBRLError('inline_set_trace_budget')
  footnotes.append(note)
 if any((loc['document_uri'],loc['node_ordinal'])not in fraction_component_locations
        for node,loc in nodes if node.name in FRACTION_COMPONENTS):
  raise XBRLError('inline_set_fraction_component_location')
 if used!=set(continuations):raise XBRLError('inline_set_unreferenced_continuation_unsupported')
 source=copy.deepcopy(first);source.update(source_sha256=set_sha,source_url=None,received_at=None,permission_reference_sha256=None,source_hash_kind='DERIVED_DOCUMENT_SET_MANIFEST_V1')
 result=_interpret_instance(virtual,source,concepts);result.pop('canonical_sha256');result['schema']='gig.sec.xbrl.inline_set.v1';mapping={}
 for fact,trace in zip(result['facts'],traces):
  old=fact.pop('source_fact_id');fact['inline_source_segments']=trace['segments']
  identity={'document_set_sha256':set_sha,'fact':fact}
  if target_name is not None:identity['target_name']=target_name
  fact['source_fact_id']=digest(identity);mapping[old]=fact['source_fact_id']
 for conflict in result['conflicts']:conflict['source_fact_ids']=[mapping[v]for v in conflict['source_fact_ids']]
 result['document_set']={'schema':'gig.sec.xbrl.document_set.v1','sha256':set_sha,'documents':sources,'resource_sources':[{'kind':r.name,**locations[id(r)]}for r in resources],'schema_references':refs,'profile':'DEFAULT_TARGET_IX11_SET_V1','facts':traces,'receipt_authority':'Original per-document receipts retained;aggregate receipt unknown','limitations':['Narrow2015numeric transforms only','No named targets,tuples,escaped HTML,nested facts or full DTS/schema validation','No inferred source coverage or complete financial statements']}
 if fractions:
  result['unsupported_nodes'].extend(fractions)
  result['document_set']['fraction_scope']={'status':'RETAINED_EXACT_SOURCE_FRACTIONS','count':len(fractions),
                                             'sha256':digest(fractions),'oim_error':'xbrlxe:unsupportedFraction'}
 if nested_edges:
  result['document_set']['numeric_nesting']={'schema':NUMERIC_NESTING_SCHEMA,'edges':nested_edges}
  result['document_set']['limitations'][1]='Only direct nonFraction nesting;no named targets,tuples,escaped HTML or full DTS/schema validation'
  validate_numeric_nesting(result['document_set'],result['facts'])
 if target_name is not None:
  ds=result['document_set'];ds['profile']='EXPLICIT_TARGET_IX11_SET_V1'
  ds['target']={'name':target_name,'root_id':target_root_ids[target_name],
                'references':[locations[id(block)]for block,_ in targets[target_name]]}
  ds['limitations'][1]='Explicit target projection only;no tuples,escaped HTML or full DTS/schema validation'
 if linkbase_refs:result['document_set']['linkbase_references']=linkbase_refs
 if footnotes or relationship_nodes:
  source_facts={node.attrs['id']for node,_,_ in fact_nodes if 'id'in node.attrs}
  selected_facts={fact['attributes']['id']:fact['source_fact_id']
                  for fact in result['facts'] if 'id'in fact['attributes']}
  selected_facts.update({row['source']['id']:row['source_fact_id']
                         for row in fractions if row['source']['id'] is not None})
  footprint=_footnote_relationships(footnotes,relationship_nodes,source_facts,selected_facts,explanatory_facts=explanatory_facts)
  if footprint is not None:result['document_set']['footnotes']=footprint
 if transformation_profile is not None:
  result['document_set']['transformation_profile']=transformation_profile
  result['document_set']['limitations'][0]=(
   'Bounded Registry3–5 decimal, fixed-value and four-digit date functions only'
   if transformation_profile==SCALAR_TRANSFORMATION_PROFILE else
   'Bounded Registry3–5 decimal, fixed-value and date functions;Registry4/5 short-year subset'
   if transformation_profile==SHORT_YEAR_TRANSFORMATION_PROFILE else
   'Bounded Registry3–5, fr/de/es date and SEC ixt-sec (2015-08-31) transformation subset'
   if transformation_profile==SEC_TRANSFORMATION_PROFILE else
   'Bounded Registry3 numeric functions only;not complete registry conformance')
 result['completeness']='BOUNDED_SUPPLIED_INLINE_SET_NOT_COMPLETE_SCHEMA_DRS_STATEMENTS_OR_HISTORY'
 if len(canonical(result))>MAX_OUTPUT:raise XBRLError('inline_set_output_budget')
 result['canonical_sha256']=digest(result)
 if preserve_fact_namespaces:
  fact_namespaces={fact['source_fact_id']:{k or '':v for k,v in virtual.children[fact['ordinal']].ns}for fact in result['facts']}
  return result,fact_namespaces
 return result
