"""Explicit server-owned supplied-XBRL product adapter. No provider or file reads.

Admission is an internal operation for an already authorized source collection;
source acquisition is separately gated and no cache substitute is automatic.
"""
import copy
from .xbrl_collection import FilingCollection
from .xbrl_instance import selected_financials,XBRLError,canonical,digest
from .xbrl_statements import select,MAX_OUTPUT
MAX_COMPANIES=8;MAX_BYTES=16*1024*1024

def admit(workspace,symbol,collection):
 identity=workspace.resolve(symbol)
 if type(collection)is not FilingCollection or identity.get('cik')!=collection.cik:raise XBRLError('xbrl_product_issuer_scope')
 # Detach caller-owned state. Admission must complete before any existing entry changes.
 if len(collection._filings)>32 or len(canonical(collection._filings))>MAX_BYTES:raise XBRLError('xbrl_product_memory_budget')
 clone=copy.deepcopy(collection)
 for parsed in clone._filings.values():selected_financials(parsed)
 candidate=dict(workspace.xbrl_collections);candidate[symbol]=clone
 if len(candidate)>MAX_COMPANIES or sum(len(canonical(c._filings))for c in candidate.values())>MAX_BYTES:raise XBRLError('xbrl_product_memory_budget')
 receipt={'schema':'gig.company.xbrl.admission.v1','symbol':symbol,'issuer_cik':clone.cik,'collection_sha256':clone._identity(clone._filings),'origin':clone.origin,'provider_requested':False}
 workspace.xbrl_collections=candidate
 return receipt

def company_contract(workspace,symbol,as_of,*,role=None,form='10-K',profile='legacy-v1'):
 if profile not in('legacy-v1','accuracy-extension-v2'):raise XBRLError('statement_profile_unsupported')
 identity=workspace.resolve(symbol);collection=workspace.visible_xbrl_collection(symbol)
 if collection is None:
  from .xbrl_statement_v2 import statement as v2_statement
  statement=(select if profile=='legacy-v1'else v2_statement)({},identity.get('cik'),'UNAVAILABLE',digest({}),as_of,role=role,form=form)
  statement.pop('sha256');statement['reason']='NO_EXPLICITLY_ADMITTED_XBRL_COLLECTION';statement['sha256']=digest(statement)
 else:
  if identity.get('cik')!=collection.cik:raise XBRLError('xbrl_product_identity_changed')
  statement=collection.statement_at(as_of,role=role,form=form,profile=profile)
 result={'schema':'gig.backend.company_xbrl.v1','instrument':identity,'data_origin':statement['origin'],'statement_view':statement,'read_only':True,'provider_requested':False,'limitations':['Supplied XBRL profile,not complete financial statements or history','No companyfacts replacement or source authentication inferred','Missing source receipt stays unknown;exact values are not browser recalculations']}
 coordinator=workspace.visible_filing_ingestor(symbol)
 if coordinator is not None:result['source_ingestion']={**coordinator.status(),'collection_sha256':coordinator.collection._identity(coordinator.collection._filings),'installed_collection_matches':collection is not None and coordinator.collection._identity(coordinator.collection._filings)==statement['collection_sha256']}
 if profile=='accuracy-extension-v2':
  result['schema']='gig.backend.company_xbrl.v2';result['profile']=profile
  source=statement['source_filing']
  if collection is not None and source is not None:
   value=collection._filings[source['accession']]
   retained=value.get('dts_corroboration',{})
   proof=retained.get('dimensional_validation')
   if proof is not None:
    from .xbrl_dimensions import ALTERNATIVE_CROSS_ROLE_PROFILE,TYPED_TEMPORAL_PROFILE,TYPED_OPEN_PROFILE,PRIMARY_TARGET_ROLE_PROFILE,OPEN_CROSS_ROLE_PROFILE,USABLE_DOMAIN_PROFILE,NEGATIVE_ONLY_CROSS_ROLE_PROFILE,TYPED_EFFECTIVE_PROFILE,MULTIPLE_CONTEXT_PROFILE,EMPTY_CUBE_PROFILE,EFFECTIVE_DOMAIN_PROFILE
    if proof['profile'] in (ALTERNATIVE_CROSS_ROLE_PROFILE,TYPED_TEMPORAL_PROFILE,TYPED_OPEN_PROFILE,PRIMARY_TARGET_ROLE_PROFILE,OPEN_CROSS_ROLE_PROFILE,USABLE_DOMAIN_PROFILE,NEGATIVE_ONLY_CROSS_ROLE_PROFILE,TYPED_EFFECTIVE_PROFILE,MULTIPLE_CONTEXT_PROFILE,EMPTY_CUBE_PROFILE,EFFECTIVE_DOMAIN_PROFILE):
     rows=proof['facts']
     result['dimensional_admission']={
      'profile':proof['profile'],'accession':source['accession'],'selected_instance_sha256':value['canonical_sha256'],
      'dts_sha256':retained['dts_sha256'],'proof_sha256':digest(proof),'admitted_fact_count':len(rows),
      'valid_role_assignments':sum(sum(a['valid'] for a in row.get('alternatives',())) for row in rows),
      'complete_drs_validation':False,'dimensional_values_promoted':False}
 result['sha256']=digest(result)
 if len(canonical(result))>MAX_OUTPUT:raise XBRLError('xbrl_product_output_budget')
 return result
