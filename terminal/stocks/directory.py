"""Fixed official listing sources;rights-gated,atomic two-file replacement,not feed entitlement."""
import asyncio,bisect,datetime,hashlib,httpx,re,time
from copy import deepcopy
from pathlib import Path
from .market_catalog import MarketCatalog
from .identity import SYMBOL_PATTERN
URLS={'nasdaq':'https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt','other':'https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt'}
HEADERS={'nasdaq':['Symbol','Security Name','Market Category','Test Issue','Financial Status','Round Lot Size','ETF','NextShares'],'other':['ACT Symbol','Security Name','Exchange','CQS Symbol','ETF','Round Lot Size','Test Issue','NASDAQ Symbol']}
EXCHANGES={'A':'NYSE American','N':'NYSE','P':'NYSE Arca','Z':'Cboe BZX','V':'IEX'}
MAX_BYTES=8*1024*1024;MAX_ROWS=100000
class SearchIndex:
 def __init__(self,rows):
  self.rows=rows;self.symbols=sorted(rows);self.tokens={};self.aliases={}
  for s,r in rows.items():
   for token in set(re.findall(r'[a-z0-9]+',r['name'].casefold())):self.tokens.setdefault(token,set()).add(s)
   for alias in r.get('aliases',{}).values():
    if alias and alias!=s:self.aliases.setdefault(alias.upper(),set()).add(s)
  self.words=sorted(self.tokens)
  self.filter_options={key:sorted({r.get(key,'UNVERIFIED') for r in rows.values()}) for key in ('exchange','security_type','listing_status')}
 def search(self,query,offset=0,limit=20,filters=None):
  if type(query) is not str or len(query)>80 or any(ord(c)<32 for c in query) or type(offset) is not int or type(limit) is not int or not 0<=offset<=150000 or not 1<=limit<=100:raise ValueError('directory_search_bounds')
  filters={} if filters is None else filters
  if type(filters) is not dict or set(filters)-set(self.filter_options) or any(type(v) is not str or not 1<=len(v)<=64 or any(ord(c)<32 for c in v) for v in filters.values()):raise ValueError('directory_filter_bounds')
  q=query.strip().upper();prefix=self.symbols[bisect.bisect_left(self.symbols,q):bisect.bisect_right(self.symbols,q+'\uffff')] if q else self.symbols
  hits=set(prefix);terms=re.findall(r'[a-z0-9]+',query.casefold());names=None
  for term in terms:
   found=set()
   for word in self.words[bisect.bisect_left(self.words,term):bisect.bisect_right(self.words,term+'\uffff')]:found.update(self.tokens[word])
   names=found if names is None else names&found
  alias_hits=self.aliases.get(q,set())-hits
  ordered=list(prefix)+sorted(alias_hits)+sorted((names or set())-hits-alias_hits)
  if filters:ordered=[s for s in ordered if all(self.rows[s].get(k,'UNVERIFIED')==v for k,v in filters.items())]
  chosen=ordered[offset:offset+limit]
  return {'results':[deepcopy(self.rows[s]) for s in chosen],'matches':len(ordered),'returned':len(chosen),'offset':offset,'limit':limit,'next_offset':offset+limit if offset+limit<len(ordered) else None,'search_method':'exact ticker, ticker prefix, exact directory alias, all company-name word prefixes','filters_applied':dict(filters),'available_filters':{k:v[:64] for k,v in self.filter_options.items()},'filter_options_truncated':any(len(v)>64 for v in self.filter_options.values())}
def parse_files(files,origin='HISTORICAL_SYNTHETIC'):
 if type(files)is not dict or set(files)!=set(URLS)or origin not in ('HISTORICAL_SYNTHETIC','OBSERVED_OFFICIAL_RESPONSE'):
  raise ValueError('directory_source_contract')
 rows={};excluded={'test_issue':0,'unsupported_symbol':0};sources=[]
 for kind in ('nasdaq','other'):
  raw=files[kind]
  if type(raw) is not bytes or not 1<=len(raw)<=MAX_BYTES:raise ValueError('directory_bytes')
  text=raw.decode('utf-8-sig');lines=text.splitlines()
  if len(lines)<3 or len(lines)>MAX_ROWS+2 or any(len(l)>2048 for l in lines):raise ValueError('directory_record_bounds')
  if lines[0].split('|')!=HEADERS[kind]:raise ValueError('directory_header')
  footer=lines[-1].split('|');stamp=footer[0]
  if len(footer)!=len(HEADERS[kind]) or any(footer[1:]) or not stamp.startswith('File Creation Time: '):raise ValueError('directory_footer')
  if not re.fullmatch(r'[0-9]{10}:[0-9]{2}',stamp[20:]):raise ValueError('directory_footer')
  created=datetime.datetime.strptime(stamp[20:],'%m%d%Y%H:%M').isoformat()
  for line in lines[1:-1]:
   values=line.split('|')
   if len(values)!=len(HEADERS[kind]):raise ValueError('directory_columns')
   r=dict(zip(HEADERS[kind],values));symbol=r['Symbol' if kind=='nasdaq' else 'ACT Symbol'];name=r['Security Name']
   if not 1<=len(name)<=256 or any(ord(c)<32 for c in name) or r['Test Issue'] not in ('Y','N') or r['ETF'] not in ('Y','N') or not re.fullmatch(r'[1-9][0-9]{0,8}',r['Round Lot Size']):raise ValueError('directory_fields')
   if kind=='nasdaq' and (r['Market Category'] not in ('Q','G','S') or r['Financial Status'] not in tuple('NDEQGHJK') or r['NextShares'] not in ('Y','N')):raise ValueError('directory_nasdaq_enum')
   if kind=='other' and r['Exchange'] not in EXCHANGES:raise ValueError('directory_exchange')
   if kind=='other' and any(len(r[k])>32 or any(not 32<=ord(c)<=126 for c in r[k]) for k in ('CQS Symbol','NASDAQ Symbol')):
    raise ValueError('directory_alias')
   if r['Test Issue']=='Y':excluded['test_issue']+=1;continue
   if not re.fullmatch(SYMBOL_PATTERN,symbol):excluded['unsupported_symbol']+=1;continue
   if symbol in rows:raise ValueError('directory_symbol_collision')
   if len(rows)>=MAX_ROWS:raise ValueError('directory_total_budget')
   rows[symbol]={'symbol':symbol,'name':name,'exchange':'NASDAQ' if kind=='nasdaq' else EXCHANGES[r['Exchange']],'asset_id':None,'security_type':'ETF' if r['ETF']=='Y' else 'NEXTSHARES' if r.get('NextShares')=='Y' else 'UNCLASSIFIED_LISTED_SECURITY','listing_status':'PRESENT_IN_SOURCE_NOT_TRADABILITY','round_lot_size':r['Round Lot Size'],'financial_status':r.get('Financial Status'),'aliases':{k:r[k] for k in ('CQS Symbol','NASDAQ Symbol') if k in r},'source_directory':kind}
  sources.append({'url':URLS[kind],'sha256':hashlib.sha256(raw).hexdigest(),'file_creation_local_time':created,'clock_zone':'UNSPECIFIED_BY_FILE','source_records':len(lines)-2})
 if len({s['file_creation_local_time'][:10] for s in sources})!=1:raise ValueError('directory_date_mismatch')
 if not rows:raise ValueError('directory_empty')
 catalog=MarketCatalog();catalog.rows=rows;catalog.source={'reference':'Nasdaq Trader two-file symbol directory','as_of':None,'authority':'OFFICIAL_DIRECTORY_RESPONSE' if origin=='OBSERVED_OFFICIAL_RESPONSE' else 'AUTHORED_DIRECTORY_FIXTURE','sources':sources,'snapshot_sha256':hashlib.sha256(b''.join(bytes.fromhex(s['sha256'])for s in sources)).hexdigest(),'received_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'classification':origin,'excluded':excluded,'coverage':'Accepted non-test symbols from both complete files;not delisted history,security subtype inference,SEC identity or feed entitlement'};catalog.index=[];catalog.search_index=SearchIndex(rows)
 return catalog

def _alias_matches(previous,candidate):
 """Detect shared unique labels without inferring a security rename."""
 def index(rows):
  claims={}
  for symbol,row in rows.items():
   for field,alias in row.get('aliases',{}).items():
    if not re.fullmatch(r'[A-Z][A-Z0-9._+/^-]{0,31}',alias):continue
    key=(row['source_directory'],row['exchange'],field,alias)
    claims[key]=None if key in claims else symbol
  return claims
 before,after=index(previous),index(candidate)
 matches={}
 for key,old in before.items():
  new=after.get(key)
  if old is None or new is None or old in candidate or new in previous:continue
  matches.setdefault((old,new),[]).append({'field':key[2],'alias':key[3]})
 old_targets={};new_sources={}
 for old,new in matches:
  old_targets.setdefault(old,set()).add(new)
  new_sources.setdefault(new,set()).add(old)
 pairs=sorted((old,new) for old,new in matches if len(old_targets[old])==len(new_sources[new])==1)
 return {'count':len(pairs),'examples':[
  {'previous_symbol':old,'current_symbol':new,'exchange':candidate[new]['exchange'],
   'shared_aliases':sorted(matches[old,new],key=lambda item:(item['field'],item['alias']))}
  for old,new in pairs[:20]],'same_security_established':False}


def reconcile_catalog(previous,candidate):
 source=candidate.source
 base=previous.source
 receipt={'schema':'gig.market.directory_reconciliation.v1','snapshot_sha256':source['snapshot_sha256'],
          'previous_snapshot_sha256':None,'status':'FIRST_COMPARABLE_SNAPSHOT',
          'added':0,'no_longer_reported':0,'changed':0,'unchanged':0,
          'example_symbols':{'added':[],'no_longer_reported':[],'changed':[]}}
 if (base.get('authority')!=source['authority'] or base.get('classification')!=source['classification']
     or not base.get('snapshot_sha256')):
  return receipt
 receipt['previous_snapshot_sha256']=base['snapshot_sha256']
 for old,new in zip(base['sources'],source['sources']):
  if old['url']!=new['url'] or new['file_creation_local_time']<old['file_creation_local_time']:
   raise ValueError('directory_snapshot_time_regression')
 receipt['status']='SAME_SOURCE_REVISION' if source['snapshot_sha256']==base['snapshot_sha256'] else 'COMPARED_SOURCE_REVISIONS'
 for symbol in sorted(previous.rows.keys()|candidate.rows.keys()):
  old,new=previous.rows.get(symbol),candidate.rows.get(symbol)
  change='added' if old is None else 'no_longer_reported' if new is None else 'changed' if old!=new else 'unchanged'
  receipt[change]+=1
  examples=receipt['example_symbols'].get(change)
  if examples is not None and len(examples)<20:examples.append(symbol)
 if receipt['status']=='COMPARED_SOURCE_REVISIONS' and receipt['added'] and receipt['no_longer_reported']:
  receipt['alias_matches']=_alias_matches(previous.rows,candidate.rows)
 return receipt


def _build_catalog(files,origin,previous):
 catalog=parse_files(files,origin)
 return catalog,reconcile_catalog(previous,catalog)

def reconcile_issuer_coverage(catalog,issuers,issuer_source):
 """Count exact ticker membership across two admitted, comparable sources."""
 listing_source=catalog.source
 if (not issuer_source or not listing_source.get('snapshot_sha256')
     or listing_source['classification']!=issuer_source.get('classification')):
  return None
 shared=sum(ticker in issuers for ticker in catalog.rows)
 return {'schema':'gig.market.directory_sec_coverage.v1',
         'classification':listing_source['classification'],
         'directory_snapshot_sha256':listing_source['snapshot_sha256'],
         'sec_reference_sha256':issuer_source['sha256'],
         'exact_ticker_matches':shared,'directory_only':len(catalog.rows)-shared,
         'sec_reference_only':len(issuers)-shared,
         'scope':'Admitted routable ticker overlap only; aliases and company names are excluded'}

class DirectoryService:
 def __init__(self,workspace,fetcher=None,clock=time.monotonic):
  self.workspace=workspace;self.fetcher=fetcher;self.clock=clock;self.last_attempt=None;self.lock=asyncio.Lock();self.state={'status':'NOT_LOADED','last_error':None,'accepted_count':0,'last_success':None}
 def _permission_reference(self):
  e=self.workspace.environment;ref=e.get('GIG_DIRECTORY_PERMISSION_REFERENCE','')
  if e.get('GIG_DIRECTORY_USE_APPROVED')=='1' and type(ref) is str and 1<=len(ref)<=256 and not any(ord(c)<32 or ord(c)==127 for c in ref):
   return ref
  return None
 def approved(self):
  return self._permission_reference() is not None
 async def refresh(self):
  reference=self._permission_reference()
  if reference is None:raise ValueError('directory_source_use_not_approved')
  def require_grant():
   if self._permission_reference()!=reference:raise ValueError('directory_source_use_not_approved')
  if self.lock.locked():raise ValueError('directory_refresh_busy')
  if self.last_attempt is not None and self.clock()-self.last_attempt<300:raise ValueError('directory_refresh_cooldown')
  async with self.lock:
   self.last_attempt=self.clock();files={}
   try:
    async with asyncio.timeout(25):
     if self.fetcher:
      for kind,url in URLS.items():
       require_grant()
       files[kind]=await self.fetcher(url)
     else:
      async with httpx.AsyncClient(timeout=10,follow_redirects=False,trust_env=True) as client:
       for kind,url in URLS.items():
        require_grant()
        async with client.stream('GET',url,headers={'Accept-Encoding':'identity'}) as response:
         if response.status_code!=200:raise ValueError('directory_http_status')
         if response.headers.get('content-encoding','identity').lower() not in ('identity',''):raise ValueError('directory_content_encoding')
         length=response.headers.get('content-length')
         if length is not None and (not re.fullmatch('[0-9]{1,9}',length) or not 0<int(length)<=MAX_BYTES):raise ValueError('directory_content_length')
         raw=bytearray()
         async for block in response.aiter_raw(65536):
          if len(raw)+len(block)>MAX_BYTES:raise ValueError('directory_bytes')
          raw.extend(block)
         if length is not None and len(raw)!=int(length):raise ValueError('directory_content_length')
         files[kind]=bytes(raw)
     parent=self.workspace._catalog
     previous=self.workspace.catalog
     catalog,change=await asyncio.to_thread(_build_catalog,files,'HISTORICAL_SYNTHETIC' if self.fetcher else 'OBSERVED_OFFICIAL_RESPONSE',previous)
     if self.workspace._catalog is not parent or self.workspace.catalog is not previous:
      raise ValueError('directory_snapshot_superseded')
     require_grant()
     if self.fetcher:self.workspace.catalog=catalog
     else:self.workspace.install_observed_catalog(catalog,'official-directory',reference)
     self.state={'status':'ACCEPTED','last_error':None,'accepted_count':len(catalog.rows),'last_success':catalog.source['received_at'],'reconciliation':change}
   except asyncio.CancelledError:raise
   except (ValueError,OSError,UnicodeError,httpx.HTTPError,TimeoutError):
    self.state={**self.state,'status':'STALE_LAST_ACCEPTED' if self.state['accepted_count'] else 'UNAVAILABLE','last_error':'directory_refresh_rejected;previous_identity_snapshot_preserved'}
    raise ValueError('directory_refresh_rejected') from None
  return self.view()
 def view(self):
  try:self.workspace.permission('sec');sec_ready=True
  except ValueError:sec_ready=False
  catalog=self.workspace.catalog
  if self.workspace._catalog is not catalog and self.workspace._catalog.source.get('authority')=='OFFICIAL_DIRECTORY_RESPONSE':
   state={'status':'PERMISSION_SCOPE_CHANGED','last_error':None,'accepted_count':0,'last_success':None}
  elif self.state.get('reconciliation') and catalog.source.get('snapshot_sha256')!=self.state['reconciliation']['snapshot_sha256']:
   state={'status':'SUPERSEDED','last_error':None,'accepted_count':0,'last_success':None}
  else:state=self.state
  issuer_coverage=reconcile_issuer_coverage(catalog,self.workspace.issuers,self.workspace.issuer_source)
  return {**deepcopy(state),'approved':self.approved(),'source':deepcopy(catalog.source),'catalog_count':len(catalog.rows),'actual_official_count':state['accepted_count'] if catalog.source.get('authority')=='OFFICIAL_DIRECTORY_RESPONSE' else 0,'limits':{'bytes_per_file':MAX_BYTES,'max_rows_resource_budget':MAX_ROWS,'refresh_interval_seconds':21600},'retention':'Process-lifetime catalog only;no directory file persisted','identity_only':True,'sec_ready':sec_ready,'sec_identity_count':len(self.workspace.issuers),'sec_identity_source':deepcopy(self.workspace.issuer_source),'sec_reference_status':getattr(self,'sec_status','NOT_REQUESTED'),'issuer_coverage':issuer_coverage,'asset_reference':self.workspace.asset_reference.view()}
 async def run(self):
  while True:
   if self.approved():
    try:await self.refresh()
    except ValueError:pass
   mode=self.workspace.environment.get('GIG_SEC_DIRECTORY_AUTO_REFRESH')
   auto=mode=='1' or mode is None and (self.approved() or self.workspace.production_configuration and self.workspace.fetcher is None)
   if auto:
    try:
     self.workspace.permission('sec')
     await self.workspace.refresh_identities()
     self.sec_status='ACCEPTED'
    except (ValueError,httpx.HTTPError,TimeoutError):self.sec_status='UNAVAILABLE_OR_IDENTIFYING_CONFIGURATION_REQUIRED'
   elif mode=='0':self.sec_status='AUTOMATIC_REFRESH_DISABLED'
   elif mode is not None:self.sec_status='INVALID_AUTOMATIC_REFRESH_CONFIGURATION'
   await asyncio.sleep(21600)
