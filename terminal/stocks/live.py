"""Bounded IEX MessagePack stream,official alpaca-py protocol profile.
No network on construction/import. Explicit owner gates and lifecycle required.
"""
import asyncio,datetime,hashlib,hmac,json,math,time,random
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from .identity import instrument
from .prices import timestamp,decimal
from .trade_tape import ALPACA_CANCEL_PROFILE,AUTHORED_CANCEL_PROFILE,reconcile
from terminal.providers.kraken import timestamp_ns

ENDPOINT='wss://stream.data.alpaca.markets/v2/iex'
AUTHENTICATION_SECONDS=10
SUBSCRIPTION_ACK_SECONDS=15
IDLE_RECEIVE_SECONDS=30
class ProtocolError(ValueError):
    def __init__(self,code,*,provider_code=None):
        self.provider_code=provider_code
        super().__init__(code)

def stream_enabled(environment):
    # Explicit new configuration always wins, including false/invalid values.
    # The legacy name is supported only when the new key is entirely absent.
    return environment.get('GIG_ALPACA_IEX_STREAM_ENABLED',
                           environment.get('GIG_ALPACA_LIVE_ENABLED')) == '1'

def secure_msgpack():
    import msgpack
    if msgpack.version<(1,2,3):raise ProtocolError('msgpack_security_patch_required')
    return msgpack

def unpack(raw):
    msgpack=secure_msgpack()
    if type(raw) is not bytes or not 1<=len(raw)<=32768:raise ProtocolError('binary_frame_budget')
    def pairs(rows):
        out={}
        for k,v in rows:
            if type(k) is not str or k in out:raise ProtocolError('duplicate_or_invalid_key')
            out[k]=v
        return out
    try:rows=msgpack.unpackb(raw,raw=False,strict_map_key=True,object_pairs_hook=pairs,max_array_len=128,max_map_len=32,max_str_len=512,max_bin_len=32768,max_ext_len=12)
    except (ValueError,TypeError,OverflowError) as exc:raise ProtocolError('invalid_messagepack') from None
    if type(rows) is not list or not 1<=len(rows)<=128 or any(type(r) is not dict for r in rows):raise ProtocolError('batch_budget')
    return rows

def stamp(v):
    import msgpack
    if isinstance(v,msgpack.Timestamp):
        try:return datetime.datetime.fromtimestamp(v.seconds,datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')+f'.{v.nanoseconds:09d}Z'
        except (ValueError,OverflowError,OSError):raise ProtocolError('timestamp_range') from None
    timestamp(v);return v

def amount(v,positive=False):
    # Source MessagePack binary64 remains explicitly disclosed,not exchange tick exactness.
    if type(v) is float:
        if not math.isfinite(v):raise ProtocolError('nonfinite_price')
        if v<0 or v>10**15 or (positive and v==0):raise ProtocolError('price_numeric')
        return repr(v)
    return decimal(v,positive)

def validate_subscription(row, channels, symbols):
    """Validate the complete v2 acknowledgement, including automatic trade channels."""
    requested = set(channels)
    accepted = set(symbols)
    automatic = {'corrections', 'cancelErrors'}
    # Older acknowledgements can omit these lists. When an automatic list is
    # present it must exactly match the acknowledged trade subscription.
    for channel in requested | (automatic & row.keys()):
        expected = accepted if channel in requested or 'trades' in requested else set()
        entries = row.get(channel)
        if (type(entries) is not list or len(entries) != len(expected)
                or any(type(symbol) is not str for symbol in entries) or set(entries) != expected):
            raise ProtocolError('subscription_mismatch')
    if any(value != [] for channel, value in row.items()
           if channel not in requested | automatic | {'T'}):
        raise ProtocolError('subscription_mismatch')


class LiveIEX:
    def __init__(self,workspace,*,connector=None,clock=time.monotonic,wall=time.time,wall_ns=None,store=None,retry_budget=5,random_source=random.random,stable_seconds=30,shutdown_seconds=3.):
        if type(retry_budget) is not int or not 1<=retry_budget<=5:raise ValueError('live_retry_budget')
        import math
        if type(stable_seconds) not in (int,float) or not math.isfinite(stable_seconds) or not 1<=stable_seconds<=300:raise ValueError('live_stability_budget')
        if type(shutdown_seconds)not in(int,float)or not math.isfinite(shutdown_seconds)or not .001<=shutdown_seconds<=5:raise ValueError('live_shutdown_budget')
        self.shutdown_seconds=shutdown_seconds
        self.stable_seconds=stable_seconds
        self.retry_budget=retry_budget
        self.random_source=random_source
        from .session_schedule import SessionSchedule
        from .market_catalog import MarketCatalog
        self.catalog=workspace.catalog
        self.schedule=SessionSchedule.configured(workspace.environment)
        self.workspace=workspace;self.connector=connector;self.clock=clock;self.wall=wall
        self.wall_ns=wall_ns if wall_ns is not None else time.time_ns if wall is time.time else lambda:int(self.wall()*10**9)
        self.command_lock=asyncio.Lock();self.failure_context=None
        self.task=None;self.stop_event=asyncio.Event();self.state='DISABLED';self.phase='DISCONNECTED';self.symbols=();self.latest={};self.seen=[];self.receipts=0;self.duplicates=0;self.generation=0;self.failures=0;self.reason=None;self.last_data=None;self.channels=('quotes','trades');self.history=[];self.out_of_order=0;self.evicted=0;self.pending=None;self.socket=None;self.connection_count=0
        self.source_session_id=__import__('uuid').uuid4().hex
        self._native_quotes = {}
        self.store=store;self.store_reason='disabled_by_default';self._managed_retention=False
        if self.store is None and workspace.environment.get('GIG_ALPACA_STORE_ENABLED')=='1':
            try:
                from .observation_store import ObservationStore
                workspace.permission('alpaca');e=workspace.environment
                if e.get('GIG_ALPACA_STORAGE_APPROVED')!='1':raise ValueError('retention_not_approved')
                self.store=ObservationStore(e.get('GIG_ALPACA_STORE_DIRECTORY','.gig-observations'),allow_observed=True,permission_reference=e.get('GIG_ALPACA_STORAGE_REFERENCE'),retention_seconds=int(e['GIG_ALPACA_STORAGE_SECONDS']))
                self._managed_retention=True
            except (ValueError,KeyError,OSError):self.store_reason='unapproved_or_invalid_storage_configuration'
        self.capture_id=self.source_session_id if self.store else None
        self.restored_control=None
        self.restored_backfill_endpoints={}
        self.backfill_anchors={}
        self.trade_history={};self.trade_seen={}
        self._observation_grant=None
        self._durable_source_scope=None
        self._socket_permission=None
        self._receive_timeout=None
        if self.store and workspace.environment.get('GIG_ALPACA_RECOVER_CONTROL')=='1':self.restore_control()
    def control(self,*,symbols=None,channels=None,generation=None,receipt=None,phase=None,pending=None):
        pending=self.pending if pending is None else pending
        selected=tuple(self.symbols if symbols is None else symbols);chosen=tuple(self.channels if channels is None else channels)
        if pending:selected,chosen=pending['symbols'],pending['channels']
        value={'schema':'gig.iex.control.v1','source_session_id':self.source_session_id,'symbols':sorted(selected),'channels':sorted(chosen or ('quotes','trades')),'generation':self.generation if generation is None else generation,'accepted_receipt':self.receipts if receipt is None else receipt,'failures':self.failures,'retry_budget':self.retry_budget,'connection_count':self.connection_count,'active':bool(selected) and not self.stop_event.is_set(),'phase':self.phase if phase is None else phase}
        if self._durable_source_scope is not None:
            value.update(schema='gig.iex.control.v2',acquisition_scope_sha256=self._durable_source_scope)
        return value

    def _retained_source_scope(self,keys):
        if self.connector is not None or self.store is None or self.store.policy_hash is None:
            return None
        value=json.dumps(['gig.iex.control.v2',keys['APCA-API-KEY-ID'],self.permission_reference(),
                          self.store.policy_hash],separators=(',',':')).encode()
        return hmac.new(keys['APCA-API-SECRET-KEY'].encode(),value,'sha256').hexdigest()
    def retention_current(self):
        if not self.store:return False
        if not self._managed_retention:return True
        e=self.workspace.environment
        reference=e.get('GIG_ALPACA_STORAGE_REFERENCE')
        try:
            return (e.get('GIG_ALPACA_STORE_ENABLED')=='1' and e.get('GIG_ALPACA_STORAGE_APPROVED')=='1'
                    and type(reference)is str and 1<=len(reference)<=256
                    and hashlib.sha256(reference.encode()).hexdigest()==self.store.policy_hash
                    and int(e['GIG_ALPACA_STORAGE_SECONDS'])==self.store.ttl
                    and Path(e.get('GIG_ALPACA_STORE_DIRECTORY','.gig-observations')).absolute()==self.store.path.parent)
        except (TypeError,ValueError,KeyError,UnicodeError):
            return False

    def _retention_fence(self):
        if not self.retention_current():raise ProtocolError('observation_retention_permission_changed')

    def persist_control(self):
        if self.retention_current():
            try:self.store.save_control(self.control(),before_publish=self._retention_fence)
            except (ValueError,OSError):raise ProtocolError('recovery_checkpoint_rejected') from None
    def restore_control(self):
        # No socket,task,credential serialization,observed-data replay or automatic start.
        keys=self.require()
        grant=self.workspace._market_grant('alpaca',keys)
        durable_scope=self._retained_source_scope(keys)
        if self.task and not self.task.done() or self.history or self.receipts:raise ValueError('live_recovery_requires_idle_worker')
        if self.restored_control is not None:
            if self.generation!=self.restored_control['generation']:raise ValueError('live_recovery_already_consumed')
            return deepcopy(self.restored_control)
        if not self.retention_current():raise ValueError('live_recovery_store_required')
        from .iex_backfill import ENDPOINT_PROOF,KINDS
        endpoints={}
        def retain_endpoint(control,value):
            event=value['event']
            if event['origin']=='OBSERVED_OFFICIAL_RESPONSE':
                retained_scope=control.get('acquisition_scope_sha256')
                if (durable_scope is None or retained_scope is None
                        or not hmac.compare_digest(durable_scope,retained_scope)
                        or value['retention_policy']['permission_reference_sha256']!=self.store.policy_hash):
                    return
            symbol,kind=event.get('symbol'),event.get('kind')
            if (type(symbol) is not str or symbol not in control['symbols'] or
                type(kind) is not str or KINDS.get(kind) not in control['channels'] or
                event.get('source_session_id')!=value['capture'] or
                event.get('out_of_order') is not False or
                type(event.get('generation')) is not int or not 0<=event['generation']<=control['generation'] or
                type(event.get('timestamp')) is not str or len(event['timestamp'])>40):
                return
            endpoints[symbol,KINDS[kind]]={key:event[key] for key in
                ('timestamp','receipt_index','origin','source_session_id','generation')}
            endpoints[symbol,KINDS[kind]].update({key:event[key] for key in ENDPOINT_PROOF if key in event})
            endpoints[symbol,KINDS[kind]]['expires_seconds']=value['expires_seconds']
        envelope=self.store.recover_control(visit=retain_endpoint)
        if envelope is None:return {'status':'NO_CONTROL_CHECKPOINT','requires_fresh_observation':True}
        old=envelope['control']
        if len(old['symbols'])>self.symbol_limit():raise ValueError('live_recovery_symbol_budget')
        for symbol in old['symbols']:self.workspace.market_identity(symbol)
        # The saved capture stays historical. A new local namespace plus a higher
        # connection generation fences acknowledgments and observations on restart.
        receipt={'status':'RESTORED_INTENT_ONLY','checkpoint_sha256':envelope['checkpoint_sha256'],'previous_source_session_id':old['source_session_id'],'previous_accepted_receipt':old['accepted_receipt'],'observation_boundary':{'capture':envelope['capture'],'receipt':envelope['receipt'],'tail_sha256':envelope['observation_tail']},'generation':old['generation'],'was_active':old['active'],'requires_fresh_observation':True,'hot_l3_restored':False}
        if self.connector is None:
            retained_scope=old.get('acquisition_scope_sha256')
            receipt['source_binding_status']=('EXACT_ACQUISITION_SCOPE' if durable_scope is not None
                and retained_scope is not None and hmac.compare_digest(durable_scope,retained_scope)
                else 'INTENT_ONLY_SOURCE_SCOPE_UNAVAILABLE')
        candidate=(tuple(old['symbols']),tuple(old['channels']),old['generation'],old['failures'],old['connection_count'],receipt);returned=deepcopy(receipt)
        self.symbols,self.channels,self.generation,self.failures,self.connection_count,self.restored_control=candidate
        self.restored_backfill_endpoints=endpoints
        self._observation_grant=grant
        self._durable_source_scope=durable_scope
        self.pending=None;self.phase='DISCONNECTED';self.state='RECOVERY_REQUIRED';self.reason='restored_intent_requires_explicit_start'
        return returned
    def symbol_limit(self):
        value=self.workspace.environment.get('GIG_ALPACA_LIVE_MAX_SYMBOLS','4')
        if value not in tuple(str(i) for i in range(1,31)):
            raise ValueError('live_invalid_symbol_limit')
        return int(value)
    def require(self):
        self.symbol_limit()
        secure_msgpack()  # Refuse an unpatched runtime before any upstream open.
        keys=self.workspace.permission('alpaca')
        if not stream_enabled(self.workspace.environment):raise ValueError('live_explicit_enable_required')
        if self.workspace.environment.get('GIG_ALPACA_IEX_CANCEL_PROFILE') not in (None,ALPACA_CANCEL_PROFILE):
            raise ValueError('live_cancel_profile_unsupported')
        return keys
    def permission_reference(self):
        return self.workspace.environment.get('GIG_ALPACA_PERMISSION_REFERENCE')

    def current_observation_scope(self,keys=None):
        if self.connector is not None:
            return True
        try:
            current=self.workspace._market_grant('alpaca',self.require() if keys is None else keys)
        except ValueError:
            return False
        return self._observation_grant in (None,current)

    def _bind_observation_scope(self,keys):
        if self.connector is not None:return
        grant=self.workspace._market_grant('alpaca',keys)
        if self._observation_grant is not None and self._observation_grant!=grant:
            self.evicted+=len(self.history)
            self.history=[];self.trade_history={};self.trade_seen={};self.seen=[];self.latest={}
            self.backfill_anchors={};self.restored_backfill_endpoints={};self._native_quotes={}
        self._observation_grant=grant
        self._durable_source_scope=self._retained_source_scope(keys)

    def _socket_scope_current(self,keys):
        return self._socket_permission==(self.permission_reference(),keys)

    def _require_current_transport(self,keys,reference):
        try:current=self.require()
        except ValueError:raise ProtocolError('provider_permission_changed')from None
        if current!=keys or self.permission_reference()!=reference:
            raise ProtocolError('provider_permission_changed')

    async def _send_control(self,socket,message,keys,reference,generation,*,auth_deadline=None):
        import msgpack
        def admit():
            self._require_current_transport(keys,reference)
            if self.stop_event.is_set() or socket is not self.socket or generation!=self.generation:
                raise ProtocolError('stale_transport_control')
            if self.connector is None and not self._socket_scope_current(keys):
                raise ProtocolError('provider_permission_changed')
        admit()
        send_timeout=min(3,self._handover_time_left()) if self.pending else 3
        if auth_deadline is not None:
            send_timeout=min(send_timeout,self._authentication_time_left(auth_deadline))
        async with asyncio.timeout(send_timeout):
            await socket.send(msgpack.packb(message))
        if auth_deadline is not None:self._authentication_time_left(auth_deadline)
        admit()

    def process(self,raw,*,socket_owner=None):
        if self.connector is None and (socket_owner is None or self._observation_grant is None):
            raise ProtocolError('observed_transport_token_required')
        if socket_owner is not None and socket_owner is not self.socket:raise ProtocolError('stale_transport_frame')
        if self.connector is None:
            keys=self.require()
            if not self.current_observation_scope(keys) or not self._socket_scope_current(keys):
                raise ProtocolError('provider_permission_changed')
        # Accepted event dictionaries are never edited by process();copy containers only.
        # All new rows/counters are staged until the complete frame validates.
        symbols,channels,generation=self.symbols,self.channels,self.generation
        pending=dict(self.pending) if self.pending else None
        candidate=(self.phase,dict(self.latest),list(self.seen),self.receipts,self.duplicates,self.last_data,list(self.history),self.out_of_order,self.evicted)
        phase,latest,seen,count,dups,last,history,late_count,evicted=candidate;out=[];received=self.clock();wall_ns=self.wall_ns()
        if type(wall_ns) is not int or not 0<=wall_ns<=2**63-1:
            raise ProtocolError('invalid_receive_clock')
        seconds,nanos=divmod(wall_ns,10**9)
        received_at=(datetime.datetime.fromtimestamp(seconds,datetime.timezone.utc)+
                     datetime.timedelta(microseconds=nanos//1000)).isoformat()
        rows=unpack(raw)
        anchors=dict(self.backfill_anchors)
        trade_history=dict(self.trade_history);trade_seen=dict(self.trade_seen)
        from .iex_backfill import retain_anchor
        import msgpack
        frame_sha256=hashlib.sha256(raw).hexdigest()
        for row in rows:
            t=row.get('T')
            if t=='error':
                code=str(row['code'])if type(row.get('code'))is int else None
                raise ProtocolError('provider_error_'+code if code is not None else'provider_error',provider_code=code)
            if t=='success':
                if phase=='CONNECTED_PENDING' and row.get('msg')=='connected':phase='AUTH_PENDING'
                elif phase=='AUTH_SENT' and row.get('msg')=='authenticated':phase='SUBSCRIBE_PENDING'
                else:raise ProtocolError('unexpected_success')
            elif t=='subscription':
                if pending and pending['step'] in ('UNSUBSCRIBE_SENT','SUBSCRIBE_SENT'):
                    expected=() if pending['step']=='UNSUBSCRIBE_SENT' else pending['symbols']
                    expected_channels=channels if pending['step']=='UNSUBSCRIBE_SENT' else pending['channels']
                    validate_subscription(row,expected_channels,expected)
                    if pending['step']=='UNSUBSCRIBE_SENT':pending['step']='SUBSCRIBE_READY';symbols=();channels=()
                    else:
                        if generation>=2**53-2:raise ProtocolError('generation_exhausted')
                        symbols,channels=pending['symbols'],pending['channels'];generation+=1
                        latest={};seen=[];pending=None
                    phase='SUBSCRIBED'
                else:
                    if phase!='SUBSCRIBE_SENT':raise ProtocolError('subscription_mismatch')
                    validate_subscription(row,channels,symbols)
                    phase='SUBSCRIBED'
                if pending is None:
                    anchors={key:points for key,points in anchors.items() if key[0] in symbols and key[1] in channels}
                    allowed_trade_symbols=set(symbols) if 'trades'in channels else set()
                    trade_history={symbol:window for symbol,window in trade_history.items()
                                   if symbol in allowed_trade_symbols and window and window[-1]['generation']==generation}
                    trade_seen={symbol:keys for symbol,keys in trade_seen.items() if symbol in trade_history}
            elif t in ('q','t','b','c','x'):
                if phase!='SUBSCRIBED' or row.get('S') not in symbols:raise ProtocolError('unsubscribed_observation')
                source_time=stamp(row.get('t'));ns=int(timestamp_ns(source_time))
                if ns>wall_ns+5_000_000_000:raise ProtocolError('future_source_timestamp')
                ticker=row['S'];kind={'q':'quote','t':'trade','b':'bar','c':'correction','x':'cancel'}[t]
                channel={'q':'quotes','t':'trades','b':'bars','c':'trades','x':'trades'}[t]
                if channel not in channels:raise ProtocolError('unrequested_channel')
                def reference(v):
                    if type(v) is int and 0<=v<2**64:return str(v)
                    if type(v) is str and 1<=len(v)<=64 and all(32<ord(c)<127 for c in v):return v
                    raise ProtocolError('invalid_trade_reference')
                if t=='q':data={'bid':amount(row['bp']),'ask':amount(row['ap']),'bid_size':amount(row['bs']),'ask_size':amount(row['as'])}
                elif t=='t':data={'price':amount(row['p'],True),'size':amount(row['s'],True)}
                elif t=='b':
                    data={k:amount(row[f],True) for k,f in [('open','o'),('high','h'),('low','l'),('close','c')]};data['volume']=amount(row['v'])
                    if not Decimal(data['low'])<=min(Decimal(data['open']),Decimal(data['close']))<=max(Decimal(data['open']),Decimal(data['close']))<=Decimal(data['high']):raise ProtocolError('invalid_bar_ohlc')
                    if 'vw' in row:data['vwap']=amount(row['vw'],True)
                    if 'n' in row:
                        count_value=row['n']
                        if type(count_value) is not int or not 0<=count_value<2**64:
                            raise ProtocolError('invalid_bar_trade_count')
                        data['trade_count']=str(count_value)
                elif t=='c':data={'original_id':reference(row['oi']),'corrected_id':reference(row['ci']),'original_price':amount(row['op'],True),'corrected_price':amount(row['cp'],True),'original_size':amount(row['os'],True),'corrected_size':amount(row['cs'],True),'policy':'correction observation only;no automatic tape/book rewrite'}
                else:data={'trade_id':reference(row['i']),'price':amount(row['p'],True),'size':amount(row['s'],True),'action':reference(row['a']),'policy':'cancel/error observation only;no automatic liquidity restoration'}
                conditions={}
                for name in (('oc','cc') if t=='c' else ('c',) if t in ('q','t') else ()):
                    if name not in row:continue
                    value=row[name]
                    if value is not None and (type(value) is not list or len(value)>32 or any(type(v) is not str or not 1<=len(v)<=16 or any(ord(ch)<32 or ord(ch)>126 for ch in v) for v in value)):raise ProtocolError('invalid_conditions')
                    conditions[name]=value
                # Keep accepted receipt identity unchanged. Deduplication uses
                # deterministic map-key order so a provider reordering fields
                # cannot repeat an otherwise identical trade or correction.
                dedup_key=hashlib.sha256(msgpack.packb(dict(sorted(row.items())))).hexdigest()
                retained_trade_keys=trade_seen.get(ticker,()) if channel=='trades' else ()
                if dedup_key in seen or dedup_key in retained_trade_keys:dups+=1;continue
                seen=(seen+[dedup_key])[-256:]
                if channel=='trades':
                    trade_seen[ticker]=(*retained_trade_keys[-255:],dedup_key)
                identity=hashlib.sha256(msgpack.packb(row)).hexdigest()
                if count>=2**53-2:raise ProtocolError('receipt_exhausted')
                count+=1;last=received
                previous=latest.get(ticker+':'+kind);late=bool(previous and ns<int(previous['source_timestamp_ns']));late_count+=int(late)
                event={'source_session_id':self.source_session_id,'instrument_metadata':self.workspace.market_identity(ticker),'provider':'alpaca','feed':'iex','symbol':ticker,'kind':kind,'timestamp':source_time,'source_timestamp_ns':str(ns),'source_sha256':frame_sha256,'identity_sha256':identity,'receipt_index':count,'generation':generation,'out_of_order':late,'received_at':received_at,'received_at_ns':str(wall_ns),'exchange_codes':{k:reference(row[k]) for k in ('x','bx','ax') if k in row},'conditions':conditions,'tape_code':reference(row['z']) if 'z' in row else None,'trade_id':reference(row['i']) if t=='t' and 'i' in row else None,'clock_quality':'SOURCE_AHEAD_WITHIN_TOLERANCE' if ns>wall_ns else 'UNSYNCHRONIZED_SOURCE_RECEIVE_CLOCKS','origin':'HISTORICAL_SYNTHETIC' if self.connector else 'OBSERVED_OFFICIAL_RESPONSE','source_age_at_receipt_ns':str(max(0,wall_ns-ns)),'received_monotonic':received,'data':data,'numeric_policy':'MessagePack binary64 uses shortest roundtrip decimal;wire hex retained;not exact exchange ticks','wire_binary64':{k:v.hex() for k,v in row.items() if type(v) is float},'scope':'Single-venue IEX only;not SIP/NBBO/depth;no native book mutation','size_unit':'provider_reported_unverified_no_lot_conversion'}
                if not late:latest[ticker+':'+kind]=event
                retain_anchor(anchors,event,channel)
                if channel=='trades':
                    retained=trade_history.get(ticker,())
                    trade_history[ticker]=(*retained[-255:],event)
                history.append(event)
                if len(history)>256:history.pop(0);evicted+=1
                out.append(event)
            else:raise ProtocolError('unsupported_message_type')
        prepared=(phase,latest,seen,count,dups,last,history,late_count,evicted,symbols,channels,generation,pending)
        # Allocate caller-owned copies before committing the verified frame.
        accepted=deepcopy(out)
        if self.store:
            def before_publish():
                self._retention_fence()
                if self.connector is None:
                    try:active_keys=self.require()
                    except ValueError:raise ProtocolError('provider_permission_changed')from None
                    if (self.socket is not socket_owner or not self.current_observation_scope(active_keys) or
                        not self._socket_scope_current(active_keys)):
                        raise ProtocolError('provider_permission_changed')
            before_publish()
            control=self.control(symbols=symbols,channels=channels,generation=generation,receipt=count,phase=phase,pending=pending or {})
            try:
                if out:self.store.append(self.capture_id,out,control=control,before_publish=before_publish)
                else:self.store.save_control(control,before_publish=before_publish)
            except ProtocolError:raise
            except (ValueError,OSError):raise ProtocolError('observation_storage_rejected_frame')from None
        self.phase,self.latest,self.seen,self.receipts,self.duplicates,self.last_data,self.history,self.out_of_order,self.evicted,self.symbols,self.channels,self.generation,self.pending=prepared
        self.backfill_anchors=anchors
        self.trade_history=trade_history;self.trade_seen=trade_seen
        return accepted
    def _live_quote_analytics(self, rows):
        from .quote_analytics import analyze

        result = {}
        retained = {}
        for row in rows:
            if row['kind'] != 'quote' or row['state'] not in ('LIVE', 'SIMULATED') or row['out_of_order']:
                continue
            symbol = row['symbol']
            receipt = row['receipt_index']
            previous = self._native_quotes.get(symbol)
            if previous is not None and previous['receipt_index'] == receipt:
                value = previous
            else:
                value = {
                    **analyze(row['data']),
                    **{key: row[key] for key in (
                        'source_session_id', 'source_sha256', 'source_timestamp_ns',
                        'receipt_index', 'generation', 'origin',
                    )},
                }
            retained[symbol] = value
            result[symbol] = deepcopy(value)
        self._native_quotes = retained
        return result

    def _visibility(self):
        try:
            keys=self.require()
            ready={'ready':True,'reason':None,'symbol_limit':self.symbol_limit()}
        except ValueError as exc:
            keys=None
            ready={'ready':False,'reason':str(exc)[:128],'symbol_limit':None}
        retention=self.retention_current()
        durable=deepcopy(self.store.cached) if retention else {'enabled':False,'reason':'retention_permission_changed' if self.store else self.store_reason}
        allowed=(ready['ready'] and self.current_observation_scope(keys)) or self.connector is not None
        ready['retained_observation_scope_current']=allowed
        live_eligible=allowed and (self.connector is not None or self._socket_scope_current(keys))
        return ready,retention,durable,allowed,live_eligible

    def _observation_state(self, event, now):
        if self.phase!='SUBSCRIBED' or event['symbol'] not in self.symbols or event['generation']!=self.generation:
            return 'UNAVAILABLE'
        age_ns=int(max(0,now-event['received_monotonic'])*10**9)
        if age_ns+int(event['source_age_at_receipt_ns'])>(120_000_000_000 if event['kind']=='bar' else 30_000_000_000):
            return 'STALE'
        return 'SIMULATED' if self.connector else 'LIVE'

    def _symbol_health(self, history, states):
        counts={symbol:0 for symbol in self.symbols}
        for row in history:
            if row['generation']==self.generation and row['symbol'] in counts:counts[row['symbol']]+=1
        return {symbol:{'state':next((state for state in ('LIVE','SIMULATED','STALE') if state in states.get(symbol,())),'WAITING_OR_UNAVAILABLE'),
                        'retained_current_generation':count,
                        'clock_authority':'Source/receive clocks unsynchronized;no exchange latency claim'}
                for symbol,count in counts.items()}

    def health(self):
        ready,_,durable,allowed,live_eligible=self._visibility()
        now=self.clock();states={}
        channel_states={symbol:{channel:('WAITING_OR_UNAVAILABLE' if channel in self.channels else 'NOT_SUBSCRIBED')
                                for channel in ('quotes','trades','bars')} for symbol in self.symbols}
        observed_kinds={'quote':'quotes','trade':'trades','bar':'bars'}
        if live_eligible:
            for row in self.latest.values():
                state=self._observation_state(row,now)
                states.setdefault(row['symbol'],set()).add(state)
                channel=observed_kinds.get(row['kind'])
                if channel in self.channels and row['symbol'] in channel_states and row['generation']==self.generation:
                    channel_states[row['symbol']][channel]='WAITING_OR_UNAVAILABLE' if state=='UNAVAILABLE' else state
        return {'schema':'gig.iex.live_health.v1','state':self.state,'phase':self.phase,'reason':self.reason,
                'generation':self.generation,'connection_count':self.connection_count,
                'accepted_observations':self.receipts,'retention_evictions':self.evicted,
                'readiness':ready,'durable_observations':durable,
                'symbol_health':self._symbol_health(self.history if allowed else (),states),
                'channel_health':channel_states,
                'provider_requested':False}

    def view(self):
        from .live_metrics import metrics
        cancel_profile = self.workspace.environment.get('GIG_ALPACA_IEX_CANCEL_PROFILE')
        if cancel_profile != ALPACA_CANCEL_PROFILE:
            cancel_profile = None
        if self.connector:
            cancel_profile = AUTHORED_CANCEL_PROFILE
        from .prices import market_window
        now=self.clock()
        def present(event):
            row=deepcopy({k:v for k,v in event.items() if k!='received_monotonic'})
            row['receive_age_seconds']=max(0,now-event['received_monotonic'])
            row['state']=self._observation_state(event,now)
            return row
        ready,retention,durable,allowed,live_eligible=self._visibility()
        observations=self.history if allowed else ()
        rows=[present(e) for e in self.latest.values()]if live_eligible else []
        history=[present(e) for e in observations if e['symbol'] in self.symbols]
        trade_rows={s:[event for event in self.trade_history.get(s,())
                       if event['generation']==self.generation] for s in self.symbols} if allowed else {}
        adjusted={s for s,window in trade_rows.items() if any(e['kind']in('correction','cancel') for e in window)}
        # The trade ring advances on trades and trade actions independently
        # of the display ring. Preserve exact parents after display eviction.
        trade_inputs = {symbol: [
            [event['receipt_index'], event['kind'], event['source_sha256'], event['identity_sha256']]
            for event in trade_rows.get(symbol, ())
        ] for symbol in self.symbols}
        states={}
        for row in rows:states.setdefault(row['symbol'],set()).add(row['state'])
        return {'schema':'gig.alpaca.live.v1','source_session_id':self.source_session_id,'durable_observations':durable,'state':self.state,'phase':self.phase,'symbols':list(self.symbols),'channels':list(self.channels),'generation':self.generation,'connection_count':self.connection_count,'subscription_transition':{'state':self.pending['step'],'symbols':list(self.pending['symbols'])} if self.pending else None,'accepted_observations':self.receipts,'duplicate_observations':self.duplicates,'out_of_order_observations':self.out_of_order,'retained_history_limit':256,'trade_reconciliation_history_limit':256,'trade_reconciliation_history_scope':'PER_SYMBOL_CURRENT_GENERATION','retention_evictions':self.evicted,'history':history,'readiness':ready,'trade_reconciliation_inputs':trade_inputs,'trade_reconciliation':{s:reconcile(trade_rows.get(s,[]),s,self.generation,cancellation_contract=cancel_profile,include_action_lineage=True,include_valuation=True) for s in self.symbols},'recovery':{'worker_state':self.state,'phase':self.phase,'generation':self.generation,'requires_fresh_observation':not any(r['state']in ('LIVE','SIMULATED')for r in rows),'hot_l3_restored':False,'source_loss':'UNKNOWN_NO_EXCHANGE_SEQUENCE','accepted_receipt':self.receipts,'control_checkpoint':deepcopy(self.restored_control),'durable_control_enabled':retention},'native_quote_analytics':self._live_quote_analytics(rows),'metrics':{s:metrics(observations,s,self.generation,trade_actions_retained=s in adjusted) for s in self.symbols},'session_evidence':{s:self.schedule.at(s,next((r['timestamp'] for r in reversed(history) if r['symbol']==s and r['generation']==self.generation),None)) for s in self.symbols},'sessions':{s:market_window(next(r['timestamp'] for r in reversed(history) if r['symbol']==s)) if any(r['symbol']==s for r in history) else {'authority':'No source observations;market open/closed unavailable'} for s in self.symbols},'symbol_health':self._symbol_health(history,states),'retry_policy':{'maximum_consecutive_failures':self.retry_budget,'reset_after_stable_subscribed_seconds':self.stable_seconds,'one_observation_is_not_stability':True},'last_failure':dict(self.failure_context)if self.failure_context else None,'consecutive_failures':self.failures,'reason':self.reason,'observations':rows,'authorization':'existing provider gates plus explicit live enable;not independent entitlement verification','backpressure':{'websocket_frame_capacity':4,'frame_bytes_limit':32768,'queue_depth':'NOT_INSTRUMENTED','missing_source_observations':'UNKNOWN_NO_EXCHANGE_SEQUENCE'},'limitations':['Bounded 256-event display window and 256 trade/action identities per subscribed symbol;no complete tape or exactly-once claim','No exchange sequence or market-open/calendar authority inferred','Corrections/cancels are observations;trade-derived volume not reconciled','In-place unsubscribe-all/subscribe handover has an explicit observation gap;not atomic exchange capture','No observed acceptance from offline fixtures']}
    async def start(self,symbols,channels=None):
        async with self.command_lock:return await self._start(symbols,channels)
    async def _start(self,symbols,channels=None):
        keys=self.require();reference=self.permission_reference()
        if type(symbols) is not list or not 1<=len(symbols)<=self.symbol_limit() or len(set(symbols))!=len(symbols):raise ValueError('live_symbol_budget')
        for s in symbols:self.workspace.market_identity(s)
        channels=('quotes','trades') if channels is None else channels
        if type(channels) not in (list,tuple) or not channels or len(channels)>3 or any(c not in ('quotes','trades','bars') for c in channels) or len(set(channels))!=len(channels) or not any(c in channels for c in ('quotes','trades')):raise ValueError('live_channel_budget')
        selected=tuple(sorted(symbols));chosen=tuple(sorted(channels))
        if self.task and not self.task.done() and self.socket is not None and not self._socket_scope_current(keys):
            # A scope change requires a fresh socket and authorization handshake.
            await self._close()
        if self.pending and not(self.task and self.task.done() and self.phase=='DISCONNECTED'):raise ValueError('subscription_update_pending')
        if self.task and not self.task.done() and self.symbols==selected and tuple(sorted(self.channels))==chosen:return
        if self.task and not self.task.done() and self.phase=='SUBSCRIBED' and self.socket:
            if self.pending:raise ValueError('subscription_update_pending')
            self.pending={'symbols':selected,'channels':chosen,'step':'UNSUBSCRIBE_SENT','started':self.clock()};self.state='UPDATING'
            # The socket worker may already be inside its longer idle read.
            # Shorten that receive in place so a silent handover cannot inherit
            # the steady-state deadline or leave a second receive in flight.
            timeout=self._receive_timeout
            if timeout is not None and not timeout.expired():
                timeout.reschedule(asyncio.get_running_loop().time()+SUBSCRIPTION_ACK_SECONDS)
            try:
                self.persist_control()
                await self._send_control(self.socket,{'action':'unsubscribe',**{c:list(self.symbols) for c in self.channels}},
                                         keys,reference,self.generation)
            except Exception:
                await self._close();self.state='FAILED';self.reason='subscription_send_failed';raise ValueError('subscription_send_failed') from None
            return
        await self._close();self.latest={};self.symbols=selected;self.channels=chosen;self.stop_event=asyncio.Event();self.state='CONNECTING';self.reason=None;self.failure_context=None;self.failures=0;self.task=asyncio.create_task(self.run())
    async def close(self):
        async with self.command_lock:await self._close()
    async def _close(self):
        self.stop_event.set()
        # Revoke publication before awaiting possibly uncooperative transport
        # cleanup. Keep the task reference on timeout;start cannot orphan it.
        self.socket=None;self._socket_permission=None;self.pending=None;self.phase='DISCONNECTED';self.state='FAILED';self.reason='worker_stopping'
        if self.task:
            if not self.task.done():
                self.task.cancel()
                done,_=await asyncio.wait({self.task},timeout=self.shutdown_seconds)
                if not done:
                    self.state='FAILED';self.reason='worker_shutdown_pending';self.persist_control()
                    raise ValueError('worker_shutdown_pending')
            try:self.task.result()
            except asyncio.CancelledError:pass
            except Exception:
                self.task=None;self.state='FAILED';self.reason='worker_shutdown_failure';self.persist_control()
                raise ValueError('worker_shutdown_failure')from None
        self.task=None;self.socket=None;self.pending=None;self.phase='DISCONNECTED';self.state='STOPPED';self.reason='owner_stop'
        try:self.persist_control()
        except (ValueError,OSError):self.state='FAILED';self.reason='recovery_checkpoint_rejected';raise ValueError('recovery_checkpoint_rejected') from None
    def _handover_time_left(self):
        interval=SUBSCRIPTION_ACK_SECONDS-(self.clock()-self.pending['started'])
        if interval<=0:raise TimeoutError('subscription_ack_timeout')
        return interval

    @staticmethod
    def _authentication_time_left(deadline):
        interval=deadline-asyncio.get_running_loop().time()
        if interval<=0:raise TimeoutError('authentication_deadline')
        return interval

    async def _receive(self, ws, *, auth_deadline=None):
        interval=IDLE_RECEIVE_SECONDS if self.phase=='SUBSCRIBED' else SUBSCRIPTION_ACK_SECONDS
        if self.pending:interval=self._handover_time_left()
        if auth_deadline is not None:
            interval=min(interval,self._authentication_time_left(auth_deadline))
        async with asyncio.timeout(interval) as timeout:
            self._receive_timeout=timeout
            try:raw=await ws.recv()
            finally:self._receive_timeout=None
        if auth_deadline is not None:self._authentication_time_left(auth_deadline)
        return raw

    async def run(self):
        from websockets.asyncio.client import connect
        class FixedEndpoint(connect):
            def process_redirect(self,error):return error
        connector=self.connector or FixedEndpoint
        try:
            if self.failures>=self.retry_budget:
                self.state='FAILED';self.reason='retry_budget_exhausted';return
            while not self.stop_event.is_set():
                try:
                    keys=self.require()
                    reference=self.permission_reference()
                    self._bind_observation_scope(keys)
                    if self.pending:self.symbols,self.channels=self.pending['symbols'],self.pending['channels'];self.pending=None
                    if self.generation>=2**53-2:raise ProtocolError('generation_exhausted')
                    self.generation+=1;generation=self.generation
                    # A row repeated by the source in a new generation must
                    # still establish that generation's observed state.
                    self.seen=[];self.trade_history={};self.trade_seen={}
                    self.phase='CONNECTED_PENDING';self.latest={};self.state='CONNECTING';self.last_data=None
                    self.persist_control()
                    self._require_current_transport(keys,reference)
                    async with connector(ENDPOINT,additional_headers={'Content-Type':'application/msgpack'},open_timeout=10,close_timeout=3,ping_interval=20,ping_timeout=10,max_size=32768,max_queue=4) as ws:
                        # Alpaca's message authentication window starts when the socket opens.
                        auth_deadline=asyncio.get_running_loop().time()+AUTHENTICATION_SECONDS
                        self._require_current_transport(keys,reference)
                        if self.stop_event.is_set() or generation!=self.generation:raise ProtocolError('stale_transport_control')
                        self.socket=ws;self._socket_permission=(reference,dict(keys));self.connection_count+=1
                        subscribed_at=None
                        while not self.stop_event.is_set():
                            awaiting_welcome=self.phase=='CONNECTED_PENDING'
                            try:raw=await self._receive(ws,auth_deadline=auth_deadline if awaiting_welcome else None)
                            except asyncio.TimeoutError:
                                self._require_current_transport(keys,reference)
                                if self.phase=='SUBSCRIBED' and not self.pending:
                                    # Silence is not proof of transport failure or market closure.
                                    # WebSocket ping/pong still enforces transport liveness.
                                    self.state='IDLE';self.reason='no_recent_market_observations_session_unverified'
                                    if subscribed_at is not None and self.clock()-subscribed_at>=self.stable_seconds:self.failures=0
                                    continue
                                raise
                            self._require_current_transport(keys,reference)
                            if self.pending and self.clock()-self.pending['started']>=SUBSCRIPTION_ACK_SECONDS:raise TimeoutError('subscription_ack_timeout')
                            accepted=self.process(raw,socket_owner=ws)
                            # A successful in-place handover advances the subscription
                            # generation while the authenticated socket remains open.
                            if self.generation != generation:
                                generation = self.generation
                                subscribed_at = None
                            if accepted and subscribed_at is not None and self.clock()-subscribed_at>=self.stable_seconds:self.failures=0
                            if self.pending and self.pending['step']=='SUBSCRIBE_READY':
                                message={'action':'subscribe',**{c:list(self.pending['symbols']) for c in self.pending['channels']}}
                                await self._send_control(ws,message,keys,reference,generation)
                                self.pending['step']='SUBSCRIBE_SENT';self.state='UPDATING'
                            elif self.phase=='AUTH_PENDING':
                                message={'action':'auth','key':keys['APCA-API-KEY-ID'],'secret':keys['APCA-API-SECRET-KEY']}
                                await self._send_control(ws,message,keys,reference,generation,auth_deadline=auth_deadline)
                                self.phase='AUTH_SENT'
                            elif self.phase=='SUBSCRIBE_PENDING':
                                message={'action':'subscribe',**{c:list(self.symbols) for c in self.channels}}
                                await self._send_control(ws,message,keys,reference,generation)
                                self.phase='SUBSCRIBE_SENT'
                            elif self.phase=='SUBSCRIBED':
                                if subscribed_at is None:subscribed_at=self.clock()
                                self.state='UPDATING' if self.pending else 'SUBSCRIBED';self.reason=None
                except MemoryError:
                    self.state='FAILED';self.reason='resource_exhausted';self.phase='DISCONNECTED';return
                except ProtocolError as exc:
                    phase=self.phase
                    if exc.provider_code is None:category='LOCAL_PROTOCOL_REJECTION'
                    elif phase in ('AUTH_SENT','AUTH_PENDING'):category='PROVIDER_AUTH_REJECTION'
                    elif phase in ('SUBSCRIBE_SENT','SUBSCRIBE_PENDING')or self.pending:category='PROVIDER_SUBSCRIPTION_REJECTION'
                    elif phase=='SUBSCRIBED':category='PROVIDER_RUNTIME_REJECTION'
                    else:category='PROVIDER_CONNECT_REJECTION'
                    self.failure_context={'category':category,'phase':phase,'provider_code':exc.provider_code,'code':str(exc)[:80]}
                    self.phase='DISCONNECTED';self.reason=str(exc)[:64]
                    # Slow-consumer and upstream internal failures can be retried on
                    # a fresh generation. Re-admission does not restore missed events.
                    if exc.provider_code not in ('407','500'):
                        self.state='FAILED';return
                    self.state='BACKOFF';self.failures+=1
                except (ValueError,KeyError,TypeError,OverflowError):
                    self.state='FAILED';self.reason='protocol_or_authorization_rejected';self.phase='DISCONNECTED';return
                except (OSError,TimeoutError,ConnectionError):
                    self.phase='DISCONNECTED';self.state='BACKOFF';self.failures+=1;self.reason='transport_or_data_timeout'
                except Exception:
                    # WebSocket closure/handshake failures never log exception text or keys.
                    self.phase='DISCONNECTED';self.state='BACKOFF';self.failures+=1;self.reason='transport_closed'
                self.socket=None;self._socket_permission=None
                try:self.persist_control()
                except MemoryError:self.state='FAILED';self.reason='resource_exhausted';return
                except ProtocolError:self.state='FAILED';self.reason='recovery_checkpoint_rejected';return
                if self.failures>=self.retry_budget:self.state='FAILED';self.reason='retry_budget_exhausted';return
                from .retry import retry_delay
                delay=retry_delay(self.failures,random_source=self.random_source)
                try:await asyncio.wait_for(self.stop_event.wait(),delay)
                except asyncio.TimeoutError:pass
        except asyncio.CancelledError:
            self.state='STOPPED' if self.stop_event.is_set() else 'RECOVERY_REQUIRED';self.reason='owner_stop' if self.stop_event.is_set() else 'worker_interrupted';raise
        finally:
            self.socket=None;self._socket_permission=None;self.phase='DISCONNECTED'
            if self.stop_event.is_set():self.state='STOPPED';self.reason='owner_stop'
            try:self.persist_control()
            except MemoryError:self.state='FAILED';self.reason='resource_exhausted'
            except (ValueError,OSError):self.state='FAILED';self.reason='recovery_checkpoint_rejected'
