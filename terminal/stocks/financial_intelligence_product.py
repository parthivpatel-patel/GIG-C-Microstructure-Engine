"""Explicit private financial-intelligence analysis of supplied or admitted originals."""
import copy
from .xbrl_instance import canonical,digest,XBRLError
from .xbrl_accounting_statements import _accounting_sources
from .xbrl_dts_source_audit import reconstruct_admitted_inline
from .xbrl_product import company_contract
from .xbrl_lineage import filing_lineage

MAX_OUTPUT=1024*1024
MAX_INLINE_OUTPUT=256*1024
CONFIDENCE={'basis':'SUPPLIED_ORIGINAL_AUDIT_RECEIPT','independent_issuer_authentication':False,'browser_original_xml_validation':False}

def _finish(value):
 value['sha256']=digest(value)
 limit=min(MAX_OUTPUT,MAX_INLINE_OUTPUT)if value['schema']=='gig.backend.company_inline_source_audit.v1'else MAX_OUTPUT
 if len(canonical(value))>limit:raise XBRLError('financial_intelligence_export_budget')
 return value

def company_source_accounting(workspace,symbol,as_of,source_inputs,role_bindings,*,form='10-K',expected_collection_sha256=None):
 packet,parsed,graph=_accounting_sources(workspace,symbol,as_of,source_inputs,role_bindings,form=form,expected_collection_sha256=expected_collection_sha256)
 return _finish({'schema':'gig.backend.company_source_accounting.v1','instrument':copy.deepcopy(packet['instrument']),'as_of':as_of,'cutoff_ns':packet['cutoff_ns'],'collection_sha256':packet['collection_sha256'],'status':packet['status'],'reason':packet['reason'],'accounting':packet,'source':parsed,'dts':graph,'source_confidence':copy.deepcopy(CONFIDENCE),'read_only':True,'provider_requested':False})

def company_inline_audit(workspace,symbol,as_of,originals,*,form='10-K',expected_collection_sha256=None):
 if type(originals)is not dict or len(originals)>32:raise XBRLError('financial_intelligence_original_mapping')
 view=company_contract(workspace,symbol,as_of,form=form,profile='accuracy-extension-v2')['statement_view'];collection=workspace.visible_xbrl_collection(symbol);identity=view['collection_sha256']
 if expected_collection_sha256 is not None and expected_collection_sha256!=identity:raise XBRLError('financial_intelligence_stale_collection')
 result={'schema':'gig.backend.company_inline_source_audit.v1','instrument':copy.deepcopy(workspace.resolve(symbol)),'as_of':as_of,'cutoff_ns':view['cutoff_ns'],'form_family':form,'collection_sha256':identity,'status':'UNAVAILABLE','reason':view['reason'],'lineage':None,'admitted_parsed_sha256':None,'parsed_sha256':None,'dts_sha256':None,'receipt':None,'source_confidence':copy.deepcopy(CONFIDENCE),'read_only':True,'provider_requested':False}
 source=view['source_filing']
 if view['status']=='AMBIGUOUS':result['reason']='AMBIGUOUS_LATEST_FILING';return _finish(result)
 if source is None or collection is None:return _finish(result)
 accession=source['accession'];result['lineage']=filing_lineage(collection,accession,as_of)
 if result['lineage']['status']!='SUPPLIED_CHAIN_RESOLVED':result['reason']='EXPLICIT_AMENDMENT_CHAIN_UNRESOLVED';return _finish(result)
 if accession not in originals:result['reason']='SELECTED_INLINE_ORIGINALS_NOT_SUPPLIED';return _finish(result)
 stored=collection._filings[accession];coordinator=workspace.visible_filing_ingestor(symbol)
 has_plan=coordinator is not None and accession in coordinator.plans
 planned_identity=coordinator.plans[accession].get('inline_manifest_sha256')if has_plan else None
 parsed,graph,receipt=reconstruct_admitted_inline(originals[accession],stored,allow_observed=collection.allow_observed,planned_identity=planned_identity,has_plan=has_plan)
 result.update(status='AVAILABLE',reason=None,admitted_parsed_sha256=stored['canonical_sha256'],parsed_sha256=parsed['canonical_sha256'],dts_sha256=graph['canonical_sha256'],receipt=receipt)
 return _finish(result)


def company_issuer_elr_statements(workspace,symbol,as_of,source_inputs,*,form='10-K',label_language='en-US',expected_collection_sha256=None):
 from .xbrl_dts import discover
 from .xbrl_binding import bind_declarations
 from .xbrl_instance import parse_instance,validate_manifest
 from .xbrl_issuer_elr_statements import reconstruct_issuer_elr_statements
 if type(source_inputs)is not dict or len(source_inputs)>32:raise XBRLError('financial_intelligence_original_mapping')
 view=company_contract(workspace,symbol,as_of,form=form,profile='accuracy-extension-v2')['statement_view']
 collection=workspace.visible_xbrl_collection(symbol);identity=view['collection_sha256']
 if expected_collection_sha256 is not None and expected_collection_sha256!=identity:
  raise XBRLError('financial_intelligence_stale_collection')
 source=view['source_filing']
 if view['status']=='AMBIGUOUS' or source is None or collection is None:
  raise XBRLError('financial_intelligence_elr_source_unavailable')
 accession=source['accession']
 if accession not in source_inputs:raise XBRLError('financial_intelligence_elr_source_unavailable')
 entry=source_inputs[accession];stored=collection._filings[accession]
 if 'document_set' in stored:
  coordinator=workspace.visible_filing_ingestor(symbol)
  has_plan=coordinator is not None and accession in coordinator.plans
  planned_identity=coordinator.plans[accession].get('inline_manifest_sha256') if has_plan else None
  parsed,graph,_=reconstruct_admitted_inline(entry,stored,allow_observed=collection.allow_observed,
                                             planned_identity=planned_identity,has_plan=has_plan)
  docs=entry['taxonomy_documents']
 else:
  validate_manifest(entry['raw'],entry['manifest'],collection.allow_observed)
  parsed=parse_instance(entry['raw'],entry['manifest'],entry['concepts'],allow_observed=collection.allow_observed)
  graph=discover(entry['raw'],entry['instance_uri'],source['source_sha256'],entry['documents'],
                 origin=source['origin'],allow_observed=collection.allow_observed,
                 permission_reference=entry['manifest']['permission_reference'],
                 embedded_profile=entry.get('embedded_profile'),
                 namespace_locations=entry.get('namespace_locations'))
  parsed=bind_declarations(parsed,graph)
  docs=entry['documents']
 return reconstruct_issuer_elr_statements(parsed,graph,docs,label_language=label_language)


def company_corpus_completeness(workspace,symbol,submissions_metadata,*,form_family='10-K_AND_10-Q',start_date=None,end_date=None,expected_collection_sha256=None):
 from .xbrl_corpus_completeness import evaluate_corpus_completeness
 collection=workspace.visible_xbrl_collection(symbol)
 if collection is None:raise XBRLError('financial_intelligence_admitted_source_required')
 identity=collection.page()['collection_sha256']
 if expected_collection_sha256 is not None and expected_collection_sha256!=identity:
  raise XBRLError('financial_intelligence_stale_collection')
 return evaluate_corpus_completeness(collection,submissions_metadata,form_family=form_family,
                                     start_date=start_date,end_date=end_date)


def admitted_filing_analysis(workspace,symbol,as_of,form,action,role_binding=None,*,expected_collection_sha256,previous_as_of=None,previous_role_binding=None,calculation_role=None,calculation_profile=None,label_language='en-US',submissions_metadata=None,form_family='10-K_AND_10-Q',start_date=None,end_date=None):
 """Analyze the same authorized bytes that produced the installed collection."""
 from .sec import acceptance_ns
 if action=='corpus':
  return company_corpus_completeness(workspace,symbol,submissions_metadata,form_family=form_family,
                                     start_date=start_date,end_date=end_date,
                                     expected_collection_sha256=expected_collection_sha256)
 collection=workspace.visible_xbrl_collection(symbol)
 coordinator=workspace.visible_filing_ingestor(symbol)
 if collection is None or coordinator is None:
  raise XBRLError('financial_intelligence_admitted_source_required')
 if previous_role_binding is not None and (action!='comparison' or type(previous_role_binding)is not dict):
  raise XBRLError('statement_comparison_previous_roles')
 cutoffs=[as_of]
 if action=='comparison':
  if acceptance_ns(previous_as_of)>=acceptance_ns(as_of):
   raise XBRLError('statement_comparison_cutoff_order')
  cutoffs.insert(0,previous_as_of)
 recipes={};roles={}
 for index,cutoff in enumerate(cutoffs):
  selected=company_contract(workspace,symbol,cutoff,form=form,profile='accuracy-extension-v2')['statement_view']
  source=selected['source_filing']
  if selected['collection_sha256']!=expected_collection_sha256:
   raise XBRLError('financial_intelligence_stale_collection')
  if source is not None and selected['status']!='AMBIGUOUS':
   accession=source['accession']
   if action in ('accounting','comparison'):
    binding=previous_role_binding if index==0 and previous_role_binding is not None else role_binding
    if accession in roles and roles[accession]!=binding:
     raise XBRLError('statement_comparison_same_filing_role_conflict')
    roles[accession]=binding
   if accession not in recipes:
    candidate=coordinator.original_recipe(accession,inline_required=action=='inline')
    if candidate is not None:recipes[accession]=candidate
 if action=='elr':
  return company_issuer_elr_statements(workspace,symbol,as_of,recipes,form=form,
                                       label_language=label_language,
                                       expected_collection_sha256=expected_collection_sha256)
 if action=='calculation':
  from .xbrl_calculation_product import company_calculation_contract
  from .xbrl_calculation_report import WEIGHTED_PROFILE
  from .xbrl_dimensions import OPEN_CROSS_ROLE_PROFILE
  from .xbrl_dts import discover,discover_inline_set
  if calculation_profile not in ('exact','decimal-weights','effective-explicit','effective-defaults','effective-participants'):
   raise XBRLError('financial_intelligence_calculation_profile')
  effective=calculation_profile in ('effective-explicit','effective-defaults','effective-participants')
  graphs={};originals={}
  for accession,entry in recipes.items():
   parsed=collection._filings[accession]
   if 'taxonomy_documents'in entry:
    documents=entry['taxonomy_documents'];instance_uri=None
    references=[v['manifest']['permission_reference']for v in sorted(entry['documents'],key=lambda d:d['uri'])]
    graph=discover_inline_set(parsed,documents,allow_observed=collection.allow_observed,
                             permission_references=references,embedded_profile=entry['embedded_profile'],namespace_locations=entry.get('namespace_locations'))
   else:
    documents=entry['documents'];instance_uri=entry['instance_uri'];source=entry['manifest']
    graph=discover(entry['raw'],instance_uri,source['source_sha256'],documents,origin=source['origin'],
                   allow_observed=collection.allow_observed,permission_reference=source['permission_reference'],
                   embedded_profile=entry['embedded_profile'],namespace_locations=entry.get('namespace_locations'))
   graphs[accession]=graph;originals[accession]={'documents':documents,'instance_uri':instance_uri}
  return company_calculation_contract(workspace,symbol,as_of,graphs,role=calculation_role,form=form,
      expected_collection_sha256=expected_collection_sha256,
      dimensional_profile=OPEN_CROSS_ROLE_PROFILE if effective else None,
      weight_profile=WEIGHTED_PROFILE if calculation_profile=='decimal-weights' else None,
      dts_originals=originals if effective else None,effective_defaults=calculation_profile in ('effective-defaults','effective-participants'),
      participant_scope=calculation_profile=='effective-participants')
 if action=='inline':
  return company_inline_audit(workspace,symbol,as_of,recipes,form=form,
                             expected_collection_sha256=expected_collection_sha256)
 roles={accession:roles[accession] for accession in recipes}
 if action=='accounting':
  return company_source_accounting(workspace,symbol,as_of,recipes,roles,form=form,
                                   expected_collection_sha256=expected_collection_sha256)
 if action=='comparison':
  from .xbrl_statement_comparison import company_statement_vintage_comparison
  return company_statement_vintage_comparison(workspace,symbol,cutoffs,recipes,roles,form=form,
                                             expected_collection_sha256=expected_collection_sha256,require_matching_calculations=True)
 raise XBRLError('financial_intelligence_action')
