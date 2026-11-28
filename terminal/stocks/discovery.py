"""Exact-identifier union,not guessed security equivalence or listing completeness."""
from .directory import SearchIndex
from hashlib import sha256
from terminal.recording import canonical


class DirectoryRevisionChanged(ValueError):
 pass

def snapshot(workspace,catalog=None):
 catalog=workspace.catalog if catalog is None else catalog
 cached=getattr(workspace,'_discovery_cache',None)
 if cached and cached[0] is catalog and cached[1] is workspace.issuers:return cached[2]
 rows={s:{**r,'cik':None,'identity_kind':'LISTING_OR_FALLBACK_IDENTITY'} for s,r in catalog.rows.items()}
 for s,r in workspace.issuers.items():
  if s in rows:rows[s]={**rows[s],'cik':r['cik'],'identity_kind':'CATALOG_AND_SEC_TICKER_MAPPING'}
  else:rows[s]={'symbol':s,'name':r['company_name'],'exchange':'UNVERIFIED','asset_id':None,'cik':r['cik'],'security_type':'SEC_REGISTRANT_NOT_LISTING_CLASSIFICATION','listing_status':'NOT_ESTABLISHED_BY_SEC_TICKER_MAPPING','identity_kind':'SEC_TICKER_MAPPING_ONLY'}
 index=SearchIndex(rows)
 identity=sha256(canonical(['gig.security.discovery.revision.v1',catalog.source,workspace.issuer_source]))
 for name in index.symbols:
  identity.update(canonical(rows[name])+b'\n')
 index.revision=identity.hexdigest()
 workspace._discovery_cache=(catalog,workspace.issuers,index)
 return index

def search(workspace,query,offset=0,limit=20,filters=None,*,expected_revision=None):
 c=workspace.catalog
 index=snapshot(workspace,c)
 if expected_revision is not None and index.revision!=expected_revision:
  raise DirectoryRevisionChanged('directory_source_changed')
 return {**index.search(query,offset,limit,filters),'directory_revision':index.revision,'schema':'gig.security.discovery.v2','catalog_count':len(set(c.rows)|set(workspace.issuers)),'source':{**c.source,'authority':c.source['authority'] if not workspace.issuers else 'EXACT_SYMBOL_UNION_OF_CATALOG_AND_SEC_IDENTITIES','source_classifications':sorted({c.source.get('classification',c.source['authority']),*([] if workspace.issuer_source is None else [workspace.issuer_source['classification']])}),'sec_identity_source':workspace.issuer_source,'sec_identity_count':len(workspace.issuers),'coverage':'Identifiers from accepted reference snapshots;not a complete current US listing,tradability or feed-entitlement claim. No alias/name-based CIK inference.'},'reason':c.reason}
