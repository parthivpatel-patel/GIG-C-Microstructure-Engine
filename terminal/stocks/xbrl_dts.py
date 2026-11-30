"""Bounded offline DTS discovery and explicit presentation-relationship profile.

Never fetches a URI. Closure/known declarations are structural evidence,not full
XML Schema validation,extension semantics or complete financial statements.
"""
import hashlib,re
from collections import deque
from fractions import Fraction
from urllib.parse import urldefrag,urljoin,urlsplit
from .xbrl_instance import X,L,XL,tag,parse_xml,qname,digest,canonical,XBRLError,instance_linkbase_references,LINKBASE_ROLES,linkbase_href
EMBEDDED_PROFILE='SCHEMA_APPINFO_LINKBASE_V1'
XS='http://www.w3.org/2001/XMLSchema';PARENT='http://www.xbrl.org/2003/arcrole/parent-child'

def uri(value,*,fragment=False):
 if type(value)is not str or not 1<=len(value)<=512:raise XBRLError('dts_uri')
 u=urlsplit(value)
 if u.scheme not in('http','https')or not u.hostname or u.username or u.password or u.query or u.port is not None or not fragment and u.fragment or any(ord(c)<33 for c in value):raise XBRLError('dts_uri')
 return value

def namespace_imports(values):
 """Validate an explicit offline resolver for locationless XML Schema imports."""
 if values is None:return {}
 if type(values)is not dict or len(values)>16:
  raise XBRLError('dts_namespace_import_map')
 bindings={}
 for namespace,location in values.items():
  if (type(namespace)is not str or not 1<=len(namespace)<=512 or
      any(ord(c)<=32 or ord(c)==127 for c in namespace) or not urlsplit(namespace).scheme):
   raise XBRLError('dts_namespace_import_identity')
  bindings[namespace]=uri(location)
 if len(set(bindings.values()))!=len(bindings):
  raise XBRLError('dts_namespace_import_location_ambiguous')
 return dict(sorted(bindings.items()))


def walk(root):
 pending=[root]
 while pending:
  node=pending.pop()
  if '{http://www.w3.org/XML/1998/namespace}base'in node.attrs:raise XBRLError('dts_xml_base_unsupported')
  yield node;pending.extend(reversed(node.children))

def discover(raw,instance_uri,expected_instance_sha256,documents,*,origin='HISTORICAL_SYNTHETIC',allow_observed=False,permission_reference=None,embedded_profile=None,namespace_locations=None):
 if embedded_profile not in(None,EMBEDDED_PROFILE):raise XBRLError('dts_embedded_profile_unsupported')
 if origin not in('HISTORICAL_SYNTHETIC','OBSERVED_OFFICIAL_RESPONSE')or type(allow_observed)is not bool:raise XBRLError('dts_origin')
 if origin!='HISTORICAL_SYNTHETIC'and(not allow_observed or type(permission_reference)is not str or not 1<=len(permission_reference)<=256):raise XBRLError('dts_observed_processing_not_approved')
 uri(instance_uri)
 if type(raw)is not bytes or not 1<=len(raw)<=2*1024*1024 or hashlib.sha256(raw).hexdigest()!=expected_instance_sha256:raise XBRLError('dts_instance_digest_or_budget')
 if type(documents)is not list or len(documents)>16:raise XBRLError('dts_document_budget')
 supplied=_supplied_documents(documents)
 root=parse_xml(raw);schema_roots=[]
 if root.name!=tag(X,'xbrl'):raise XBRLError('dts_original_instance_root')
 references=[{**ref,'uri':uri(urljoin(instance_uri,ref['href']))}
             for ref in instance_linkbase_references(root)]
 direct={id(node)for node in root.children}
 for node in walk(root):
  if node.name==tag(L,'linkbaseRef') and id(node)not in direct:raise XBRLError('dts_linkbase_reference_location')
  if node.name==tag(L,'schemaRef'):
   if id(node)not in direct:raise XBRLError('dts_schema_reference_location')
   href=node.attrs.get(tag(XL,'href'))
   if node.attrs.get(tag(XL,'type'))!='simple'or type(href)is not str or not href:raise XBRLError('dts_schema_reference')
   target=uri(urljoin(instance_uri,href));schema_roots.append(target)
   if len(schema_roots)>32:raise XBRLError('dts_schema_root_budget')
 if not schema_roots:raise XBRLError('dts_schema_reference_required')
 return _discover_roots(schema_roots,supplied,{'schema':'gig.sec.xbrl.dts.v1','origin':origin,'instance_sha256':expected_instance_sha256,'permission_reference_sha256':hashlib.sha256(permission_reference.encode()).hexdigest()if type(permission_reference)is str else None},embedded_profile=embedded_profile,namespace_locations=namespace_locations,instance_uri=instance_uri,instance_references=references)

def _supplied_documents(documents):
 if type(documents)is not list or len(documents)>16:raise XBRLError('dts_document_budget')
 supplied={};total=0
 for doc in documents:
  if type(doc)is not dict or set(doc)!={'uri','raw','sha256'}or type(doc['raw'])is not bytes or not 1<=len(doc['raw'])<=2*1024*1024:raise XBRLError('dts_document_contract')
  key=uri(doc['uri']);total+=len(doc['raw'])
  if total>8*1024*1024:raise XBRLError('dts_total_byte_budget')
  if hashlib.sha256(doc['raw']).hexdigest()!=doc['sha256']:raise XBRLError('dts_document_digest')
  if key in supplied and supplied[key]!=doc:raise XBRLError('dts_document_conflict')
  supplied[key]=doc
 return supplied

def _linkbase_dependencies(source,root):
 # XBRL 2.1 §3.2 discovery via standard concept locators and direct
 # linkbase role references. Only simple ID fragments are supported.
 concept_links={tag(L,kind+'Link')for kind in ('presentation','calculation','definition')}
 ref_names={tag(L,'roleRef'):'role',tag(L,'arcroleRef'):'arcrole'}
 for node in root.children:
  if node.name in ref_names:
   kind=ref_names[node.name];href=node.attrs.get(tag(XL,'href'));role=node.attrs.get(kind+'URI')
   if (node.attrs.get(tag(XL,'type'))!='simple' or not href or node.children or node.text().strip() or
       not role or len(role)>512 or not re.fullmatch(r'[A-Za-z][A-Za-z0-9+.-]*:[^\s]+',role)):
    raise XBRLError('dts_linkbase_role_reference')
   target=uri(urljoin(source,href),fragment=True)
   document,fragment=urldefrag(target)
   if not re.fullmatch('[A-Za-z_][A-Za-z0-9_.-]{0,127}',fragment):raise XBRLError('dts_linkbase_reference_fragment')
   yield document,fragment,kind,role
  elif node.name in concept_links:
   for locator in node.children:
    if locator.name!=tag(L,'loc'):continue
    href=locator.attrs.get(tag(XL,'href'))
    if locator.attrs.get(tag(XL,'type'))!='locator' or not href:raise XBRLError('dts_linkbase_locator')
    target=uri(urljoin(source,href),fragment=True)
    document,fragment=urldefrag(target)
    if not re.fullmatch('[A-Za-z_][A-Za-z0-9_.-]{0,127}',fragment):raise XBRLError('dts_linkbase_reference_fragment')
    yield document,fragment,'concept',None


def _discover_roots(schema_roots,supplied,metadata,*,embedded_profile=None,namespace_locations=None,instance_uri=None,instance_references=(),inline_references=()):
 imports=namespace_imports(namespace_locations);used_imports=set()
 if embedded_profile not in(None,EMBEDDED_PROFILE):raise XBRLError('dts_embedded_profile_unsupported')
 embedded_records=[]
 requests=deque((target,0,None,'schema')for target in schema_roots)
 edges=[]
 reference_roles={}
 if instance_references:
  metadata={**metadata,'instance_uri':instance_uri,'instance_linkbase_references':instance_references}
 if inline_references:metadata={**metadata,'inline_linkbase_references':inline_references}
 for reference in (*instance_references,*inline_references):
  destination=reference['uri'];role=reference['role']
  reference_roles.setdefault(destination,set())
  if role is not None:
   reference_roles[destination].add(LINKBASE_ROLES[role])
   if len(reference_roles[destination])>1:raise XBRLError('dts_instance_linkbase_conflicting_roles')
  requests.append((destination,0,None,'linkbase'))
  edges.append({'from':reference.get('document_uri',instance_uri),'to':destination,'kind':'linkbase'})
 loaded={};unresolved=[];namespaces={};concepts={};locators={};linkbases=[];unsupported=[];types={}
 extended_discovery=bool(instance_references or inline_references)
 role_declarations={};dependency_targets=set()
 def extend(source,root,depth):
  for target,fragment,kind,role in _linkbase_dependencies(source,root):
   edge={'from':source,'to':target,'kind':'linkbase_'+kind,'fragment':fragment}
   if role is not None:edge['role_uri']=role
   edges.append(edge)
   if len(edges)>4096:raise XBRLError('dts_edge_budget')
   dependency_targets.add((target,fragment,kind,role))
   if target not in loaded:requests.append((target,depth+1,None,'schema'))
 while requests:
  if len(edges)>4096:raise XBRLError('dts_edge_budget')
  key,depth,namespace,kind=requests.popleft()
  if depth>8:raise XBRLError('dts_discovery_depth')
  if key in loaded:
   if loaded[key]['kind']!=kind:raise XBRLError('dts_reference_document_kind')
   if namespace is not None and namespaces.get(key)!=namespace:raise XBRLError('dts_import_namespace_conflict')
   continue
  if key not in supplied:
   if {'uri':key,'reason':'NOT_SUPPLIED_NO_NETWORK_FETCH'}not in unresolved:unresolved.append({'uri':key,'reason':'NOT_SUPPLIED_NO_NETWORK_FETCH'})
   continue
  doc=supplied[key];node=parse_xml(doc['raw']);items=list(walk(node));loaded[key]={'uri':key,'sha256':doc['sha256'],'received_at':None,'fetched':False,'kind':kind}
  if node.name!=(tag(XS,'schema')if kind=='schema'else tag(L,'linkbase')):raise XBRLError('dts_reference_document_kind')
  if node.name==tag(XS,'schema'):
   target=node.attrs.get('targetNamespace')
   if type(target)is not str or not 1<=len(target)<=512:raise XBRLError('dts_chameleon_or_missing_namespace_unsupported')
   if namespace is not None and target!=namespace:raise XBRLError('dts_import_namespace_conflict')
   namespaces[key]=target
   if extended_discovery:
    for annotation in node.children:
     if annotation.name!=tag(XS,'annotation'):continue
     for appinfo in annotation.children:
      if appinfo.name!=tag(XS,'appinfo'):continue
      for declaration in appinfo.children:
       if declaration.name not in(tag(L,'roleType'),tag(L,'arcroleType')):continue
       kind='role' if declaration.name==tag(L,'roleType') else 'arcrole'
       identifier=declaration.attrs.get('id')
       if identifier is None:continue
       identity=(key,identifier)
       if identity in role_declarations:raise XBRLError('dts_role_declaration_duplicate')
       role_declarations[identity]=(kind,declaration.attrs.get(kind+'URI'))
       if len(role_declarations)>512:raise XBRLError('dts_role_declaration_budget')
   embedded=[]
   for annotation in node.children:
    if annotation.name!=tag(XS,'annotation'):continue
    for appinfo in annotation.children:
     if appinfo.name==tag(XS,'appinfo'):embedded.extend(n for n in appinfo.children if n.name==tag(L,'linkbase'))
   markers=[n for n in items if n.name in(tag(L,'linkbase'),tag(L,'presentationLink'),tag(L,'calculationLink'),tag(L,'definitionLink'))]
   if markers and embedded_profile is None:unsupported.append({'uri':key,'feature':'EMBEDDED_LINKBASE_UNSUPPORTED'})
   elif embedded_profile is not None:
    covered=set()
    for container in embedded:
     if container.attrs or container.text().strip()or any(n.name not in(tag(L,'presentationLink'),tag(L,'calculationLink'),tag(L,'definitionLink'))for n in container.children):raise XBRLError('dts_embedded_content_unsupported')
     covered.add(id(container));covered.update(id(n)for n in container.children)
     embedded_records.append({'uri':key,'source_sha256':doc['sha256'],'root_node_ordinal':container.source_ordinal})
     if len(embedded_records)>32:raise XBRLError('dts_embedded_budget')
     linkbases.append((key,container))
     if extended_discovery:extend(key,container,depth)
    if any(id(n)not in covered for n in markers):unsupported.append({'uri':key,'feature':'EMBEDDED_LINKBASE_UNSUPPORTED'})
   direct={id(child)for child in node.children}
   for child in items:
    if child.name in(tag(XS,'redefine'),tag(XS,'override')):raise XBRLError('dts_schema_redefinition_unsupported')
    if child.name in(tag(XS,'import'),tag(XS,'include')):
     if id(child)not in direct:raise XBRLError('dts_schema_dependency_location')
     include=child.name==tag(XS,'include')
     allowed={'id','schemaLocation'}if include else{'id','schemaLocation','namespace'}
     if set(child.attrs)-allowed or child.text().strip()or any(n.name!=tag(XS,'annotation')for n in child.children)or len(child.children)>1:
      raise XBRLError('dts_schema_dependency_structure')
     path=child.attrs.get('schemaLocation');expected=target if include else child.attrs.get('namespace')
     if not include and expected==target:raise XBRLError('dts_import_same_namespace')
     explicit_namespace=False
     if path is None:
      if include:raise XBRLError('dts_include_location_required')
      path=imports.get(expected)
      if path is None:
       unresolved.append({'namespace':expected,'reason':'IMPORT_LOCATION_NOT_DECLARED'});continue
      used_imports.add(expected);explicit_namespace=True
     if not path:raise XBRLError('dts_schema_dependency_location')
     if not include and expected is None:
      unresolved.append({'uri':uri(urljoin(key,path)),'reason':'NO_NAMESPACE_IMPORT_UNSUPPORTED'});continue
     if not 1<=len(expected)<=512:raise XBRLError('dts_schema_dependency_namespace')
     destination=uri(urljoin(key,path))
     edge={'from':key,'to':destination,'kind':'include'if include else'import','namespace':expected}
     if explicit_namespace:edge['resolution']='EXPLICIT_NAMESPACE_IMPORT_LOCATION'
     edges.append(edge);requests.append((destination,depth+1,expected,'schema'))
    if child.name==tag(L,'linkbaseRef'):
     href=child.attrs.get(tag(XL,'href'))
     if child.attrs.get(tag(XL,'type'))!='simple'or type(href)is not str or not href:raise XBRLError('dts_linkbase_reference')
     destination=uri(urljoin(key,href));edges.append({'from':key,'to':destination,'kind':'linkbase'});requests.append((destination,depth+1,None,'linkbase'))
   for element in node.children:
    if element.name in(tag(XS,'simpleType'),tag(XS,'complexType')):
     from .xbrl_types import declaration
     name=element.attrs.get('name')
     if type(name)is not str or not re.fullmatch('[A-Za-z_][A-Za-z0-9_.-]{0,127}',name):raise XBRLError('dts_type_identity')
     expanded=tag(target,name);value=declaration(element,attribute_form_default=node.attrs.get('attributeFormDefault','unqualified'))
     if expanded in types and types[expanded]['declaration']!=value:raise XBRLError('dts_type_conflict')
     entry=types.setdefault(expanded,{'declaration':value,'source_documents':[]})
     if key in entry['source_documents']:raise XBRLError('dts_duplicate_type_declaration')
     entry['source_documents'].append(key)
     if len(types)>128:raise XBRLError('dts_type_budget')
     unsupported.append({'uri':key,'feature':'CUSTOM_TYPE_SCHEMA_VALIDATION_NOT_PERFORMED'});continue
    if element.name!=tag(XS,'element'):continue
    name=element.attrs.get('name');identifier=element.attrs.get('id')
    if type(name)is not str or not re.fullmatch('[A-Za-z_][A-Za-z0-9_.-]{0,127}',name)or identifier is not None and not re.fullmatch('[A-Za-z_][A-Za-z0-9_.-]{0,127}',identifier):raise XBRLError('dts_element_identity')
    period=element.attrs.get(tag(X,'periodType'));balance=element.attrs.get(tag(X,'balance'))
    if period not in(None,'instant','duration')or balance not in(None,'credit','debit'):raise XBRLError('dts_element_semantics')
    for field in('abstract','nillable'):
     if element.attrs.get(field,'false')not in('true','false','0','1'):raise XBRLError('dts_boolean')
    concept=tag(target,name);record={'concept':concept,'type':qname(element.attrs['type'],element)if'type'in element.attrs else None,'substitution_group':qname(element.attrs['substitutionGroup'],element)if'substitutionGroup'in element.attrs else None,'period_type':period,'balance':balance,'abstract':element.attrs.get('abstract','false')in('true','1'),'nillable':element.attrs.get('nillable','false')in('true','1')}
    typed=element.attrs.get('{http://xbrl.org/2005/xbrldt}typedDomainRef')
    if typed is not None:
     if not typed:raise XBRLError('dts_typed_domain_reference')
     record['typed_domain_ref']=uri(urljoin(key,typed),fragment=True)
    if concept in concepts and concepts[concept]['declaration']!=record:raise XBRLError('dts_concept_conflict')
    entry=concepts.setdefault(concept,{'declaration':record,'source_documents':[]})
    if key in entry['source_documents']:raise XBRLError('dts_duplicate_concept_declaration')
    entry['source_documents'].append(key)
    if identifier:
     ref=key+'#'+identifier
     if ref in locators:raise XBRLError('dts_duplicate_schema_id')
     locators[ref]=concept
    if len(concepts)>2048:raise XBRLError('dts_concept_budget')
  elif node.name==tag(L,'linkbase'):
   if key in reference_roles:
    roles=reference_roles[key]
    extended_links=[link for link in node.children if link.name not in(tag(L,'roleRef'),tag(L,'arcroleRef'))]
    if (roles and not extended_links or any(link.attrs.get(tag(XL,'type'))!='extended' or
         roles and roles!={link.name} for link in extended_links)):
     raise XBRLError('dts_instance_linkbase_role_content')
   linkbases.append((key,node))
   if extended_discovery:extend(key,node,depth)
  else:raise XBRLError('dts_document_root')
 for target,fragment,kind,role in dependency_targets:
  if target not in loaded:continue
  if loaded[target]['kind']!='schema' or (target+'#'+fragment not in locators if kind=='concept' else
      role_declarations.get((target,fragment))!=(kind,role)):
   raise XBRLError('dts_linkbase_dependency_target')
 if imports:
  if not unresolved and used_imports!=set(imports):raise XBRLError('dts_unused_namespace_import_location')
  metadata={**metadata,'namespace_import_locations':imports}
 networks=[]
 for key,root in linkbases:
  for link in root.children:
   if link.name==tag(L,'definitionLink'):continue
   if link.name!=tag(L,'presentationLink'):unsupported.append({'uri':key,'feature':'NON_PRESENTATION_LINK_NOT_INTERPRETED'});continue
   if len(networks)>=64:raise XBRLError('dts_network_budget')
   if link.attrs.get(tag(XL,'type'))!='extended':raise XBRLError('dts_extended_link_type')
   role=link.attrs.get(tag(XL,'role'))
   if type(role)is not str or not 1<=len(role)<=512:raise XBRLError('dts_presentation_role')
   labels={};arcs=[];issues=[]
   for node in link.children:
    if node.name==tag(L,'loc'):
     if node.attrs.get(tag(XL,'type'))!='locator':raise XBRLError('dts_locator_type')
     label=node.attrs.get(tag(XL,'label'));href=node.attrs.get(tag(XL,'href'))
     if type(label)is not str or not 1<=len(label)<=128 or type(href)is not str:raise XBRLError('dts_locator')
     ref=uri(urljoin(key,href),fragment=True);concept=locators.get(ref)
     if label in labels:raise XBRLError('dts_duplicate_locator_label')
     labels[label]=concept
     if concept is None:issues.append('UNRESOLVED_LOCATOR')
   for node in link.children:
    if node.name!=tag(L,'presentationArc'):continue
    a=node.attrs
    if a.get(tag(XL,'type'))!='arc':raise XBRLError('dts_arc_type')
    before=a.get(tag(XL,'from'));after=a.get(tag(XL,'to'));order=a.get('order','1')
    if before not in labels or after not in labels or not re.fullmatch(r'[+-]?[0-9]{1,24}(?:\.[0-9]{1,12})?',order):raise XBRLError('dts_presentation_arc')
    if a.get(tag(XL,'arcrole'))!=PARENT or a.get('priority','0')!='0'or a.get('use','optional')!='optional':issues.append('ARC_PRECEDENCE_OR_ROLE_UNSUPPORTED');continue
    arcs.append({'from':labels[before],'to':labels[after],'order':order,'preferred_label':a.get('preferredLabel'),'source_uri':key})
    if len(arcs)>4096:raise XBRLError('dts_arc_budget')
   if issues:networks.append({'role':role,'usable':False,'issues':sorted(set(issues)),'arcs':arcs,'roots':[]});continue
   vertices={v for arc in arcs for v in(arc['from'],arc['to'])};degree={v:0 for v in vertices};children={v:[]for v in vertices}
   for arc in arcs:degree[arc['to']]+=1;children[arc['from']].append(arc['to'])
   roots=sorted(v for v,n in degree.items()if n==0);queue=deque(roots);visited=0
   while queue:
    parent=queue.popleft();visited+=1
    for child in children[parent]:
     degree[child]-=1
     if degree[child]==0:queue.append(child)
   if visited!=len(vertices):issues.append('DIRECTED_PRESENTATION_CYCLE')
   arcs.sort(key=lambda a:(a['from'],Fraction(a['order']),a['to']))
   networks.append({'role':role,'usable':not issues,'issues':issues,'arcs':arcs,'roots':roots})
   if len(networks)>64:raise XBRLError('dts_network_budget')
 # A role split across links may require cross-document equivalence/precedence.
 # Preserve the inputs but refuse to present a partial link as the complete role.
 roles={n['role']for n in networks}
 for role in roles:
  links=[n for n in networks if n['role']==role]
  if len(links)>1:
   for network in links:network['usable']=False;network['issues']=sorted(set(network['issues']+['ROLE_SPLIT_ACROSS_LINKS_UNSUPPORTED']))
 result={**metadata,'schema_roots':sorted(set(schema_roots)),'documents':sorted(loaded.values(),key=lambda d:d['uri']),'discovery_edges':sorted(edges,key=lambda e:(e['from'],e['to'])),'concepts':concepts,'presentation':networks,'unresolved':unresolved,'unsupported_semantics':unsupported,'structural_closure':not unresolved,'schema_type_validation':False,'complete_statements':False,'provider_requested':False}
 if types:result['type_declarations']=types;result['type_declaration_profile']='NAMED_NUMERIC_DERIVATION_METADATA_V2'if any('derivation'in value['declaration']for value in types.values())else'NAMED_RESTRICTION_METADATA_V1'
 from .xbrl_relationships import effective
 result['effective_relationships']=effective(linkbases,locators,concepts,result['documents'],node_provenance=embedded_profile is not None)
 from .xbrl_dimensions import networks
 definitions=networks(linkbases,locators,node_provenance=embedded_profile is not None)
 if definitions:result['definition']=definitions;result['definition_metadata_profile']='RESTRICTED_DEFINITION_ARCS_V1'
 if any(u['feature']=='EMBEDDED_LINKBASE_UNSUPPORTED'for u in unsupported):
  # An omitted embedded arc could override an external relationship or add DRS.
  # Do not publish a usable partial role while its effective scope is unknown.
  for network in result['presentation']+result['effective_relationships']['networks']:
   network['usable']=False;network['issues']=sorted(set(network['issues']+['EMBEDDED_LINKBASE_UNSUPPORTED']))
  graph=result['effective_relationships'];graph['sha256']=digest({k:v for k,v in graph.items()if k!='sha256'})
 if embedded_profile is not None:result['embedded_linkbase_profile']=embedded_profile;result['embedded_linkbases']=embedded_records
 if len(canonical(result))>16*1024*1024:raise XBRLError('dts_output_budget')
 result['canonical_sha256']=digest(result);return result

def inline_linkbase_references(source_set):
 if 'linkbase_references' not in source_set:return []
 refs=source_set['linkbase_references']
 if type(refs)is not list or not 1<=len(refs)<=16:raise XBRLError('dts_inline_linkbase_reference_budget')
 documents={row['uri']:row['source']['source_sha256']for row in source_set['documents']}
 last=None
 for ref in refs:
  if type(ref)is not dict or set(ref)!={'uri','href','role','source_ordinal','document_uri','document_sha256'}:
   raise XBRLError('dts_inline_linkbase_reference')
  doc=uri(ref['document_uri']);ordinal=ref['source_ordinal'];href=ref['href'];role=ref['role']
  if (doc not in documents or ref['document_sha256']!=documents[doc] or
      not linkbase_href(href) or
      role is not None and(type(role)is not str or role not in LINKBASE_ROLES) or
      type(ordinal)is not int or not 1<ordinal<=30000 or
      last is not None and (doc,ordinal)<=last or
      ref['uri']!=uri(urljoin(doc,href))):
   raise XBRLError('dts_inline_linkbase_reference')
  last=doc,ordinal
 return refs


def discover_inline_set(parsed,documents,*,allow_observed=False,permission_references=None,embedded_profile=None,namespace_locations=None):
 if embedded_profile not in(None,EMBEDDED_PROFILE):raise XBRLError('dts_embedded_profile_unsupported')
 """Discover the parsed set's exact supplied reference union;never fabricate XML."""
 if type(parsed)is not dict or parsed.get('schema')!='gig.sec.xbrl.inline_set.v1'or digest({k:v for k,v in parsed.items()if k!='canonical_sha256'})!=parsed.get('canonical_sha256'):raise XBRLError('dts_set_identity')
 source_set=parsed['document_set'];sources=source_set['documents'];origin=parsed['origin']
 if source_set['sha256']!=digest(sources)or parsed['source']['source_sha256']!=source_set['sha256']:raise XBRLError('dts_set_source_scope')
 if origin not in('HISTORICAL_SYNTHETIC','OBSERVED_OFFICIAL_RESPONSE')or type(allow_observed)is not bool:raise XBRLError('dts_origin')
 if origin=='OBSERVED_OFFICIAL_RESPONSE':
  if not allow_observed or type(permission_references)is not list or len(permission_references)!=len(sources):raise XBRLError('dts_observed_processing_not_approved')
  for reference,source in zip(permission_references,sources):
   if type(reference)is not str or not 1<=len(reference)<=256 or hashlib.sha256(reference.encode()).hexdigest()!=source['source']['permission_reference_sha256']:raise XBRLError('dts_observed_processing_not_approved')
 roots=[uri(r['uri'])for r in source_set['schema_references']]
 if not 1<=len(roots)<=32:raise XBRLError('dts_schema_reference_required')
 supplied=_supplied_documents(documents)
 metadata={'schema':'gig.sec.xbrl.dts_set.v1','origin':origin,'document_set_sha256':source_set['sha256'],'original_inline_documents':[{'uri':s['uri'],'source_sha256':s['source']['source_sha256']}for s in sources],'permission_reference_sha256s':[s['source']['permission_reference_sha256']for s in sources]}
 if 'target'in source_set:metadata['inline_target']=source_set['target']
 return _discover_roots(roots,supplied,metadata,embedded_profile=embedded_profile,namespace_locations=namespace_locations,inline_references=inline_linkbase_references(source_set))
