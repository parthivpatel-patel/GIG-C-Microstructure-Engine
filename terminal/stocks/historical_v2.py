"""Exact-time explicit-feed historical reads. No automatic startup acquisition.

API/profile assumptions are explicit. HTTPWire requires specific server-owned
permissions; FixtureWire remains explicitly synthetic and cannot qualify a provider.
"""
import asyncio
from collections import OrderedDict
import datetime as dt
from dataclasses import dataclass
import hashlib
import json
import re
import time
import random
from urllib.parse import urlencode, urlsplit, parse_qs
from fractions import Fraction
from decimal import Decimal
from terminal.alpaca_wire import WireError, FixtureWire, HTTPWire, decode
from .identity import symbol
from .prices import bars,quote,trade,market_window
from .alpaca_history import metadata
from .session_schedule import SessionSchedule

UTC=dt.timezone.utc
BASE='https://data.alpaca.markets/v2/stocks/'
MAX_NS=2**63-1
DAY_NS=86400*10**9
BAR_DAYS={'1Day':366,'1Hour':31,'1Min':7}
ADJUSTMENTS=('raw','split','dividend','all')
MAX_BACKFILL_PAGES=32
MAX_BACKFILL_CURSORS=8

def ns(value):
    # RFC3339 with explicit offset;exact nanoseconds retained independently of datetime.
    if type(value) is not str or len(value)>40:raise WireError('history_timestamp')
    m=re.fullmatch(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d:\d\d)',value)
    if not m or m[3]=='-00:00':raise WireError('history_timestamp')
    try:
        if m[3]!='Z' and (int(m[3][1:3])>23 or int(m[3][4:])>59):raise ValueError()
        base=dt.datetime.fromisoformat(m[1]+('+00:00' if m[3]=='Z' else m[3]))
        epoch=dt.datetime(1970,1,1,tzinfo=UTC);delta=base.astimezone(UTC)-epoch
        result=(delta.days*86400+delta.seconds)*10**9+int((m[2] or '').ljust(9,'0') or '0')
    except (ValueError,OverflowError):raise WireError('history_timestamp') from None
    if not 0<=result<=MAX_NS:raise WireError('history_timestamp_boundary')
    return result

def utc(value):
    value=ns(value) if type(value) is str else value
    if type(value) is not int or not 0<=value<=MAX_NS:raise WireError('history_timestamp_boundary')
    s,n=divmod(value,10**9)
    return (dt.datetime(1970,1,1,tzinfo=UTC)+dt.timedelta(seconds=s)).strftime('%Y-%m-%dT%H:%M:%S')+(f'.{n:09d}' if n else '')+'Z'

def canonical(v):return json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False).encode()

@dataclass(frozen=True)
class HistoricalPermission:
    enabled:bool=False
    cloud:bool=False
    private_display:bool=False
    protocol_reviewed:bool=False
    no_cost:bool=False
    reference:str=''
    feeds:tuple=()
    export_approved:bool=False
    def require(self,feed):
        if not all(v is True for v in (self.enabled,self.cloud,self.private_display,self.protocol_reviewed,self.no_cost)) or type(self.reference) is not str or not 1<=len(self.reference)<=256 or any(ord(c)<32 or ord(c)>126 for c in self.reference):
            raise WireError('historical_provider_disabled_pending_specific_permissions')
        if feed not in self.feeds or feed not in ('iex','sip'):raise WireError('historical_feed_not_authorized')
    @classmethod
    def configured(cls,e):
        return cls(*(e.get('GIG_ALPACA_HISTORY_'+k)=='1' for k in ('ENABLED','CLOUD_APPROVED','PRIVATE_DISPLAY_APPROVED','PROTOCOL_REVIEWED','NO_COST_CONFIRMED')),e.get('GIG_ALPACA_HISTORY_PERMISSION_REFERENCE',''),tuple(f for f in ('iex','sip') if e.get('GIG_ALPACA_HISTORY_'+f.upper()+'_APPROVED')=='1'),e.get('GIG_ALPACA_HISTORY_EXPORT_APPROVED')=='1')


def validate_query(q,now_ns):
    if type(q) is not dict or set(q)!={'symbol','kind','feed','start','end','timeframe','adjustment','max_pages'}:raise WireError('history_query_fields')
    try:symbol(q['symbol'])
    except (ValueError,TypeError):raise WireError('history_symbol') from None
    if q['kind'] not in ('bars','quotes','trades') or q['feed'] not in ('iex','sip') or type(q['timeframe']) is not str or q['timeframe'] not in BAR_DAYS or q['adjustment'] not in ADJUSTMENTS or (q['kind']!='bars' and q['adjustment']!='raw'):
        raise WireError('history_query_profile')
    if type(q['max_pages']) is not int or not 1<=q['max_pages']<=4:raise WireError('history_page_budget')
    lo,hi=ns(q['start']),ns(q['end'])
    maximum=(BAR_DAYS[q['timeframe']] if q['kind']=='bars' else 2)*DAY_NS
    if not lo<hi or hi-lo>maximum or hi>now_ns:raise WireError('history_interval')
    if q['feed']=='sip' and hi>now_ns-900*10**9:raise WireError('history_sip_minimum_delay_900_seconds')
    return {**q,'start':utc(lo),'end':utc(hi)}


def validate_plan(method,url,body=None):
    u=urlsplit(url);query=parse_qs(u.query,keep_blank_values=True)
    if method!='GET' or body is not None or u.scheme!='https' or u.netloc!='data.alpaca.markets' or u.path not in ('/v2/stocks/bars','/v2/stocks/quotes','/v2/stocks/trades') or u.fragment or any(len(v)!=1 for v in query.values()):raise WireError('history_fixed_destination')
    allowed={'symbols','start','end','feed','limit','sort','page_token'}|({'timeframe','adjustment'} if u.path.endswith('bars') else set())
    required={'symbols','start','end','feed','limit','sort'}|({'timeframe','adjustment'} if u.path.endswith('bars') else set())
    if not required<=set(query) or set(query)-allowed or query.get('limit')!=['64'] or query.get('sort')!=['asc'] or query.get('feed') not in (['iex'],['sip']):raise WireError('history_wire_query')
    try:symbol(query['symbols'][0]);lo=ns(query['start'][0]);hi=ns(query['end'][0])
    except (ValueError,KeyError,TypeError):raise WireError('history_wire_query') from None
    maximum=2*DAY_NS
    if u.path.endswith('bars'):
        timeframe=query['timeframe'][0]
        if timeframe not in BAR_DAYS or query['adjustment'][0] not in ADJUSTMENTS:
            raise WireError('history_wire_query')
        maximum=BAR_DAYS[timeframe]*DAY_NS
    if not 1<=hi-lo+1<=maximum:
        raise WireError('history_wire_query')
    if 'page_token' in query:
        cursor=query['page_token'][0]
        if not 1<=len(cursor)<=512 or any(not 32<ord(c)<127 for c in cursor):
            raise WireError('history_wire_query')


class HistoricalClient:
    def __init__(self,transport=None,*,permission=HistoricalPermission(),clock=time.time,monotonic=time.monotonic,sleep=asyncio.sleep,identity=None,schedule=None,clock_ns=None,random_source=random.random,permission_source=None,grant_source=None):
        if transport is not None and type(transport) not in (FixtureWire,HTTPWire):raise WireError('history_transport_boundary')
        self.transport,self.permission=transport,permission
        self.permission_source=permission_source
        self.grant_source=grant_source
        self.clock,self.monotonic,self.sleep=clock,monotonic,sleep
        self.random_source=random_source
        self.now_ns=clock_ns or (time.time_ns if clock is time.time else lambda:int(Decimal(str(clock()))*10**9))
        self.identity=identity or (lambda s:{'symbol':s,'identity_authority':'REQUESTED_IDENTIFIER_NOT_LISTING_VERIFICATION'})
        self.schedule=schedule or SessionSchedule()
        self.lock=asyncio.Lock();self.cache=OrderedDict();self.backfill_cursors=OrderedDict();self.last_request=None;self.failures=0
        self._cache_permission=permission;self._cache_transport=transport
        self._cache_grant=None
    def _current_permission(self):
        return self.permission if self.permission_source is None else self.permission_source()

    def _require(self,feed):
        if self._current_permission()!=self.permission:
            self.prune()
            raise WireError('history_source_configuration_changed')
        self.permission.require(feed)

    def _grant(self):
        if self.grant_source is None or type(self.transport)is not HTTPWire:return None
        try:grant=self.grant_source()
        except ValueError:raise WireError('history_source_configuration_changed') from None
        if type(grant)is not bytes or len(grant)!=32:raise WireError('history_source_configuration_changed')
        return grant

    def readiness(self):
        self.prune()
        feeds=[];reasons=[]
        for f in ('iex','sip'):
            try:self._require(f);feeds.append(f)
            except WireError as e:reasons.append(e.code)
        return {'schema':'gig.history.readiness.v2','ready':bool(feeds and self.transport),'feeds':feeds,'provider_access_enabled':bool(feeds and self.transport),'transport':'AUTHORED_FIXTURE' if type(self.transport)is FixtureWire else 'DISABLED' if self.transport is None else 'CONFIGURED_HTTP_NOT_QUALIFIED','reason':None if feeds and self.transport else reasons[0] if reasons else 'explicit_server_transport_required','cache_entries':len(self.cache),'cache_limit':16,'ttl_seconds':60,'observed_disk_retention_enabled':False,'export_ready':type(self.transport)is FixtureWire or self.permission.export_approved,'licensing':'Specific cloud/display/feed permission must be configured;configuration is not independent provider qualification.'}
    def prune(self):
        permission=self._current_permission()
        if self._cache_permission!=permission or self._cache_transport is not self.transport:
            self.cache.clear()
            self.backfill_cursors.clear()
            self._cache_permission,self._cache_transport=permission,self.transport
            self._cache_grant=None
        if self.cache or self.backfill_cursors:
            try:matches=self._grant()==self._cache_grant
            except WireError:matches=False
            if not matches:
                self.cache.clear()
                self.backfill_cursors.clear()
                self._cache_grant=None
        now=self.monotonic()
        for key,(accepted,_) in list(self.cache.items()):
            if not 0<=now-accepted<60:del self.cache[key]
        for key,state in list(self.backfill_cursors.items()):
            if not 0<=now-state['created']<60:del self.backfill_cursors[key]
    def delete(self,identity=None):
        if identity is not None and (type(identity)is not str or not re.fullmatch('[0-9a-f]{64}',identity)):raise WireError('history_cache_identity')
        keys=[k for k,(_,v) in self.cache.items() if identity is None or v['canonical_sha256']==identity]
        for k in keys:del self.cache[k]
        for k in list(self.backfill_cursors):
            if identity is None or k[1]==identity:del self.backfill_cursors[k]
        return {'deleted':len(keys),'scope':'in_process_only_no_provider_request'}
    def accepted(self,identity):
        if type(identity)is not str or not re.fullmatch('[0-9a-f]{64}',identity):raise WireError('history_accepted_revision_identity')
        self.prune()
        for _,v in self.cache.values():
            if v['canonical_sha256']==identity:
                self._require(v['feed'])
                if self._grant()!=self._cache_grant:raise WireError('history_source_configuration_changed')
                return json.loads(canonical(v))
        raise WireError('history_accepted_revision_unavailable_or_expired')
    async def _fetch(self,url,query,transport,permission,*,source_scope=None,grant=None):
        def require_current():
            if self.transport is not transport or self.permission!=permission:
                raise WireError('history_source_configuration_changed')
            self._require(query['feed'])
            if self._grant()!=grant:raise WireError('history_source_configuration_changed')
            if source_scope is not None:source_scope()
        for attempt in range(3):
            now=self.monotonic()
            if self.last_request is not None:
                if now<self.last_request:raise WireError('history_clock_regression')
                await self.sleep(max(0,1.01-(now-self.last_request)))
            require_current();validate_query(query,self.now_ns())
            self.last_request=self.monotonic()
            response=await transport.send('GET',url)
            require_current()
            try:return decode(response)
            except WireError as e:
                if e.status!=429 or attempt==2:raise
                if e.retry_after is not None and e.retry_after>5:raise WireError('history_rate_limit_retry_budget',status=429)
                from .retry import retry_delay
                await self.sleep(retry_delay(attempt+1,minimum=max(1,e.retry_after or 0),
                                            ceiling=5,random_source=self.random_source))
        raise WireError('history_retry_budget')
    async def acquire(self,query):
        result,_=await self._acquire(query)
        return result

    async def acquire_backfill(self,query,gap_id,after_revision=None,*,source_scope=None):
        """Continue one admitted gap by a local receipt, keeping wire tokens private."""
        if (type(gap_id)is not str or not re.fullmatch('[0-9a-f]{64}',gap_id) or
            after_revision is not None and (type(after_revision)is not str or not re.fullmatch('[0-9a-f]{64}',after_revision))):
            raise WireError('iex_backfill_continuation_identity')
        if source_scope is not None and not callable(source_scope):raise WireError('iex_backfill_source_scope')
        return await self._acquire(query,scope=gap_id,after_revision=after_revision,source_scope=source_scope)

    async def _acquire(self,query,*,scope=None,after_revision=None,source_scope=None):
        now_ns=self.now_ns();q=validate_query(query,now_ns);self._require(q['feed'])
        transport,permission=self.transport,self.permission
        if transport is None:raise WireError('history_provider_transport_disabled')
        self.identity(q['symbol'])
        if scope is not None and (q['feed']!='iex' or q['kind'] not in ('quotes','trades')):
            raise WireError('iex_backfill_continuation_query')
        if self.lock.locked():raise WireError('history_busy')
        self.prune();key=hashlib.sha256(canonical(q)).hexdigest()
        grant=self._grant()
        if self._cache_grant!=grant:
            self.cache.clear()
            self.backfill_cursors.clear()
        if scope is None and key in self.cache:
            return {**json.loads(canonical(self.cache[key][1])),'cache_status':'ACCEPTED_MEMORY_REFERENCE'},None
        async with self.lock:
            async with asyncio.timeout(30):
                if source_scope is not None:source_scope()
                cursor_key=(scope,after_revision)
                saved=self.backfill_cursors.get(cursor_key) if after_revision is not None else None
                if after_revision is not None and (saved is None or saved['query_sha256']!=key or
                    saved['permission']!=permission or saved['transport'] is not transport or self._cache_grant!=grant):
                    raise WireError('iex_backfill_continuation_unavailable')
                records=[];receipts=[];duplicates=0
                seen_tokens=set(saved['seen_tokens']) if saved else set()
                seen=set(saved['seen']) if saved else set()
                trade_ids=dict(saved['trade_ids']) if saved else {}
                prior=saved['prior'] if saved else None
                token=saved['token'] if saved else None
                consumed=saved['pages'] if saved else 0
                limit=min(q['max_pages'],MAX_BACKFILL_PAGES-consumed) if scope is not None else q['max_pages']
                start,end=ns(q['start']),ns(q['end'])
                for page in range(limit):
                    # Delay is checked again before every request;never change feed.
                    self._require(q['feed']);validate_query(q,self.now_ns())
                    # Alpaca's wire end is inclusive. Keep the public query half-open.
                    params={'symbols':q['symbol'],'start':q['start'],'end':utc(end-1),'feed':q['feed'],'limit':64,'sort':'asc'}
                    if q['kind']=='bars':params.update(timeframe=q['timeframe'],adjustment=q['adjustment'])
                    if token:params['page_token']=token
                    url=BASE+q['kind']+'?'+urlencode(params);validate_plan('GET',url)
                    payload,digest=await self._fetch(url,q,transport,permission,source_scope=source_scope,grant=grant)
                    if type(payload)is not dict or type(payload.get(q['kind']))is not dict or set(payload[q['kind']])-{q['symbol']} or type(payload[q['kind']].get(q['symbol'],[]))is not list or len(payload[q['kind']].get(q['symbol'],[]))>64:raise WireError('history_page_identity_or_budget')
                    rows=payload[q['kind']].get(q['symbol'],[])
                    for raw in rows:
                        if type(raw)is not dict:raise WireError('history_row_schema')
                        try:
                            exact=ns(raw.get('t'));wire={**raw,'t':utc(exact)}
                            if q['kind']=='bars':r=bars({'symbol':q['symbol'],'bars':[wire]},q['symbol'])['bars'][0]
                            else:r=(quote if q['kind']=='quotes' else trade)({'symbol':q['symbol'],'quote' if q['kind']=='quotes' else 'trade':wire},q['symbol'])
                            annotations={} if q['kind']=='bars' else metadata(raw)
                            if q['kind']!='bars':r['scope']='Historical '+q['feed'].upper()+' requested source;not a real-time/depth or corrected-tape claim'
                        except (ValueError,TypeError,KeyError,OverflowError):raise WireError('history_row_schema') from None
                        if not start<=exact<end:raise WireError('history_record_outside_interval')
                        digest_row=hashlib.sha256(canonical({**r,'annotations':annotations})).hexdigest()
                        if q['kind']=='trades' and 'i' in annotations:
                            trade_key=(annotations.get('x'),annotations['i'],exact)
                            if trade_key in trade_ids and trade_ids[trade_key]!=digest_row:raise WireError('history_conflicting_trade_identity')
                            trade_ids[trade_key]=digest_row
                        if digest_row in seen:duplicates+=1;continue
                        if prior is not None and (exact<prior or q['kind']=='bars' and exact==prior):raise WireError('history_out_of_order_or_conflicting_bar')
                        prior=exact;seen.add(digest_row)
                        records.append({**r,'timestamp':utc(exact),'source_timestamp_ns':str(exact),'source_record_sha256':digest_row,'source_timestamp_text':raw['t'],'record_hash_scope':'normalized_observation_and_supported_annotations','wire_metadata':annotations})
                    receipt_time=utc(self.now_ns())
                    receipts.append({'endpoint':BASE+q['kind'],'page':page+1,'records':len(rows),'sha256':digest,'received_at':receipt_time})
                    token=payload.get('next_page_token')
                    if token in (None,''):break
                    if type(token)is not str or not 1<=len(token)<=512 or any(not 32<ord(c)<127 for c in token) or token in seen_tokens or not rows:raise WireError('history_cursor_loop_or_no_progress')
                    seen_tokens.add(token)
                origin='HISTORICAL_SYNTHETIC' if type(transport)is FixtureWire else 'OBSERVED_OFFICIAL_RESPONSE'
                result={'schema':'gig.alpaca.history.v2','query':q,'symbol':q['symbol'],'kind':q['kind'],'feed':q['feed'],'origin':origin,'records':records,'record_count':len(records),'duplicate_records_removed':duplicates,'deduplication_policy':'Identical normalized records collapsed;source receipts retain physical counts;not an exactly-once tape','source_records':receipts,'received_at':receipts[-1]['received_at'],'has_more':token not in (None,''),'complete_history':False,'freshness':'HISTORICAL_NOT_LIVE','adjustment':q['adjustment'],'instrument':self.identity(q['symbol']),'session':self.schedule.at(q['symbol'],records[-1]['timestamp'] if records else None),'clock_window':market_window(records[-1]['timestamp']) if records else None,'coverage':'IEX venue-limited observations' if q['feed']=='iex' else 'Historical SIP requested with minimum900second delay;not real-time entitlement','cache_policy':'16in-process queries,60secondTTL,explicit deletion;no disk retention enabled','limitations':['No full-session/holiday/halt completeness inferred.','Raw prices may contain split/dividend jumps;provider adjustment selection is disclosed,not independently verified.','Quote sizes retain provider units;no depth,queue or aggressor direction inferred.','Source symbols do not independently prove historical security identity.']}
                result['canonical_sha256']=hashlib.sha256(canonical(result)).hexdigest()
                if len(canonical(result))>512*1024:raise WireError('history_result_budget')
                materialized=json.loads(canonical(result))
                self._require(q['feed'])
                if self.transport is not transport or self._grant()!=grant:
                    raise WireError('history_source_configuration_changed')
                if source_scope is not None:source_scope()
                self._cache_grant=grant
                continuation=None
                if scope is None:
                    self.cache[key]=(self.monotonic(),result)
                    while len(self.cache)>16:self.cache.popitem(last=False)
                else:
                    count=consumed+len(receipts)
                    if after_revision is not None:self.backfill_cursors.pop(cursor_key,None)
                    if result['has_more'] and count<MAX_BACKFILL_PAGES:
                        continuation=result['canonical_sha256']
                        self.backfill_cursors[scope,continuation]={
                            'created':self.monotonic(),'query_sha256':key,'permission':permission,'transport':transport,
                            'pages':count,'seen_tokens':seen_tokens,'seen':seen,'trade_ids':trade_ids,'prior':prior,'token':token}
                        while len(self.backfill_cursors)>MAX_BACKFILL_CURSORS:self.backfill_cursors.popitem(last=False)
                    continuation={'after_revision':after_revision,'next_revision':continuation,
                                  'pages_seen':count,'page_limit':MAX_BACKFILL_PAGES}
                return materialized,continuation
