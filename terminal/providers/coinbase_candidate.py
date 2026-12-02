"""Unverified legacy Exchange-shaped offline candidate. Never opens a socket.

Official current docs/terms are blocked. This is not current protocol or live
qualification. Global source sequence, when supplied, is preserved but is not a
contiguous L2 sequence. Match side is retained as reported maker-side candidate,
not silently reinterpreted as aggressor direction. No FIFO/order identities inferred.
"""
from collections import deque
from decimal import Decimal, InvalidOperation
import heapq
import json
import re
from .kraken import _pairs,MAX_PAYLOAD,decimal_wire,timestamp_ns,bounded_integer,ProviderError,PRICE_MAX,UINT64_MAX,structure_diagnostic

COINBASE_SNAPSHOT_MAX_BYTES=4*1024*1024
COINBASE_SNAPSHOT_MAX_LEVELS=50_000
COINBASE_UPDATE_MAX_CHANGES=1024
ALLOWED_SUBSCRIPTION_CHANNELS=('level2','level2_batch','level2_50','matches','heartbeat')
ALLOWED_SUBSCRIPTION_CHANNEL_KEYS=frozenset({'name','product_ids','account_ids'})


def _decode_coinbase(raw: str) -> dict:
    if type(raw) is not str or len(raw) > COINBASE_SNAPSHOT_MAX_BYTES:
        raise ProviderError('payload_limit')
    try:
        size = len(raw.encode('utf-8'))
        if size > COINBASE_SNAPSHOT_MAX_BYTES:
            raise ProviderError('payload_limit')
        value = json.loads(
            raw,
            parse_float=Decimal,
            parse_int=Decimal,
            parse_constant=lambda _: (_ for _ in ()).throw(ProviderError('nonfinite_number')),
            object_pairs_hook=_pairs,
        )
    except (ValueError, RecursionError, InvalidOperation) as error:
        if isinstance(error, ProviderError):
            raise
        raise ProviderError('malformed_json') from error
    if type(value) is not dict:
        raise ProviderError('object_required')
    if size > MAX_PAYLOAD and value.get('type') != 'snapshot':
        raise ProviderError('payload_limit')
    return value


def _top_levels(full_side: dict[int, str], limit: int, *, reverse: bool) -> dict[str, str]:
    if len(full_side) <= limit:
        return {str(price): qty for price, qty in full_side.items()}
    best = heapq.nlargest(limit, full_side.keys()) if reverse else heapq.nsmallest(limit, full_side.keys())
    return {str(price): full_side[price] for price in best}


class CoinbaseCandidate:
    def __init__(self,apply_native,*,symbol='BTC-USD',max_levels=256,origin='HISTORICAL_SYNTHETIC'):
        if symbol not in ('BTC-USD','ETH-USD') or type(max_levels) is not int or not 1<=max_levels<=256:raise ProviderError('coinbase_configuration')
        if origin not in ('HISTORICAL_SYNTHETIC','LIVE_OBSERVED'):raise ProviderError('coinbase_origin')
        self.origin=origin;self.snapshots=self.updates=0
        self.apply=apply_native;self.symbol=symbol;self.limit=max_levels
        self.bids={};self.asks={};self._full_bids={};self._full_asks={}
        self.state='DISCONNECTED';self.last_book_ns=None;self.last_receive=None
        self.trades=deque(maxlen=128);self.trade_ids=set();self.rejected=0;self.snapshot_truncated=False
    def _unit(self,value,price=False):
        result=decimal_wire(value,maximum=PRICE_MAX if price else UINT64_MAX,scale=100000000)[0]
        if price and result=='0':raise ProviderError('coinbase_zero_price')
        return result
    @property
    def last_book_receive_ns(self):return self.last_book_ns
    def connect(self):
        self.disconnected();self.state='SYNCHRONIZING'
    def disconnected(self):
        self.state='DISCONNECTED';self.bids={};self.asks={};self._full_bids={};self._full_asks={}
        self.last_book_ns=self.last_receive=None
        self.trades.clear();self.trade_ids.clear();self.snapshot_truncated=False
    def status(self,now):
        if self.last_book_ns is not None and now-self.last_book_ns>10_000_000_000 and self.state=='CANDIDATE_READY':self.state='STALE'
        return {'state':self.state,'reason':'depth_freshness_deadline' if self.state=='STALE' else 'candidate_profile_no_sequence_or_checksum_proof','provider':'coinbase-exchange-candidate','symbol':self.symbol,
            'profile_verified':False,'live_verified':False,'origin':self.origin,
            'sequence_continuity':'unverified_global_scope_not_a_contiguous_L2_sequence','checksum':'not_defined_in_candidate',
            'snapshot_truncated_to_limit':self.snapshot_truncated,
            'full_book_levels':{'bids':len(self._full_bids),'asks':len(self._full_asks)}}
    def feed(self,raw,now):
        try:
            if type(now) is not int or now<0 or (self.last_receive is not None and now<self.last_receive):raise ProviderError('coinbase_receive_order')
            result=self._feed(_decode_coinbase(raw),now)
            self.last_receive=now
            return result
        except (ProviderError,MemoryError):self.state='RESYNCING';self.rejected+=1;raise
    def _feed(self,p,now):
        kind=p.get('type')
        fields={'snapshot':{'type','product_id','bids','asks','sequence','time'},
            'l2update':{'type','product_id','changes','time','sequence'},
            'match':{'type','product_id','side','trade_id','price','size','time','sequence','maker_order_id','taker_order_id'},
            'last_match':{'type','product_id','side','trade_id','price','size','time','sequence','maker_order_id','taker_order_id'},
            'heartbeat':{'type','product_id','sequence','last_trade_id','time'},'subscriptions':{'type','channels'}}
        if type(kind) is not str or kind not in fields:
            raise ProviderError(
                'coinbase_unsupported',
                structure_diagnostic(
                    message_type='unknown',
                    observed_keys=p.keys(),
                    expected_keys={'type'},
                    value_types={'type': type(kind).__name__},
                ),
            )
        if set(p)-fields[kind]:
            raise ProviderError(
                'coinbase_unknown_fields',
                structure_diagnostic(
                    message_type=kind,
                    observed_keys=p.keys(),
                    expected_keys=fields[kind],
                    value_types={k: type(p[k]).__name__ for k in set(p) - fields[kind]},
                ),
            )
        if kind=='subscriptions':
            channels=p.get('channels')
            if type(channels) is not list or len(channels)>3:
                raise ProviderError(
                    'coinbase_subscription',
                    structure_diagnostic(
                        message_type='subscriptions',
                        value_types={'channels': type(channels).__name__},
                        extra={'channel_count': len(channels) if type(channels) is list else None},
                    ),
                )
            for c in channels:
                valid = (
                    type(c) is dict
                    and {'name','product_ids'} <= set(c)
                    and not (set(c) - ALLOWED_SUBSCRIPTION_CHANNEL_KEYS)
                    and c.get('name') in ALLOWED_SUBSCRIPTION_CHANNELS
                    and c.get('product_ids') == [self.symbol]
                    and ('account_ids' not in c or c['account_ids'] in (None, []))
                )
                if not valid:
                    structures = []
                    for item in channels[:8]:
                        if type(item) is dict:
                            structures.append({
                                'keys': sorted(str(k)[:64] for k in item.keys())[:16],
                                'name_type': type(item.get('name')).__name__,
                                'name_allowed': item.get('name') in ALLOWED_SUBSCRIPTION_CHANNELS,
                                'product_ids_type': type(item.get('product_ids')).__name__,
                                'product_ids_count': len(item['product_ids']) if type(item.get('product_ids')) is list else None,
                                'account_ids_type': type(item.get('account_ids')).__name__ if 'account_ids' in item else 'absent',
                            })
                        else:
                            structures.append({'item_type': type(item).__name__})
                    raise ProviderError(
                        'coinbase_subscription',
                        structure_diagnostic(
                            message_type='subscriptions',
                            extra={'channel_count': len(channels), 'channel_structures': structures},
                        ),
                    )
            return {'kind':'acknowledgment','origin':self.origin}
        if p.get('product_id')!=self.symbol:raise ProviderError('coinbase_product')
        sequence=None if p.get('sequence') is None else str(bounded_integer(p['sequence'],UINT64_MAX,'coinbase_source_sequence'))
        source_ns=None if p.get('time') is None else timestamp_ns(p['time'])
        if kind=='heartbeat':
            last=None if p.get('last_trade_id') is None else str(bounded_integer(p['last_trade_id'],UINT64_MAX,'coinbase_last_trade_id'))
            return {'kind':'heartbeat','source_sequence':sequence,'source_timestamp_ns':source_ns,'last_trade_id':last}
        if kind in ('match','last_match'):
            if p.get('side') not in ('buy','sell') or source_ns is None:raise ProviderError('coinbase_match')
            tid=str(bounded_integer(p.get('trade_id'),UINT64_MAX,'coinbase_trade_id'))
            price,qty=self._unit(p.get('price'),True),self._unit(p.get('size'))
            if qty=='0':raise ProviderError('coinbase_zero_trade')
            trade={'trade_id':tid,'price_ticks':price,'quantity':qty,'reported_side':p['side'],
                'reported_side_role':'maker_candidate_unverified','aggressor_side':None,'source_timestamp_ns':source_ns,
                'source_sequence':sequence,'origin':self.origin}
            next_trades=self.trades.copy();ids=self.trade_ids.copy()
            duplicate=tid in ids
            if not duplicate:
                if len(next_trades)==next_trades.maxlen:ids.remove(next_trades[0]['trade_id'])
                next_trades.append(trade);ids.add(tid)
            references={}
            for name in ('maker_order_id','taker_order_id'):
                if name in p:
                    if type(p[name]) is not str or not re.fullmatch(r'[A-Za-z0-9-]{1,64}',p[name]):raise ProviderError('coinbase_reference')
                    references[name]=p[name]
            trade['source_order_references']=references
            receipt={'kind':'historical_trade' if kind=='last_match' else 'trade','duplicate':duplicate,'trade':trade}
            self.trades,self.trade_ids=next_trades,ids
            return receipt
        if kind not in ('snapshot','l2update'):raise ProviderError('coinbase_unsupported')
        snapshot=kind=='snapshot'
        if not snapshot and self.state!='CANDIDATE_READY':raise ProviderError('coinbase_snapshot_required')
        prev=(self.bids,self.asks)
        full_candidate=[{},{}] if snapshot else [dict(self._full_bids),dict(self._full_asks)]
        seen=set()
        if snapshot:
            updates=[]
            for i,name in enumerate(('bids','asks')):
                values=p.get(name)
                if type(values) is not list or len(values)>COINBASE_SNAPSHOT_MAX_LEVELS:raise ProviderError('coinbase_depth_budget')
                for pair in values:
                    if type(pair) is not list or len(pair)!=2:raise ProviderError('coinbase_level_fields')
                    updates.append((i,*pair))
        else:
            values=p.get('changes')
            if type(values) is not list or len(values)>COINBASE_UPDATE_MAX_CHANGES or source_ns is None:raise ProviderError('coinbase_update_fields')
            updates=[]
            for row in values:
                if type(row) is not list or len(row)!=3 or row[0] not in ('buy','sell'):raise ProviderError('coinbase_side')
                updates.append((0 if row[0]=='buy' else 1,row[1],row[2]))
        for side,pv,qv in updates:
            price,qty=self._unit(pv,True),self._unit(qv)
            price_int=int(price)
            if (side,price_int) in seen:raise ProviderError('coinbase_duplicate_level')
            seen.add((side,price_int))
            if qty=='0':
                if snapshot:raise ProviderError('coinbase_zero_snapshot')
                full_candidate[side].pop(price_int,None)
            else:full_candidate[side][price_int]=qty
        if any(len(s)>COINBASE_SNAPSHOT_MAX_LEVELS for s in full_candidate):
            raise ProviderError('coinbase_depth_budget')
        if full_candidate[0] and full_candidate[1] and max(full_candidate[0])>min(full_candidate[1]):
            raise ProviderError('coinbase_crossed')
        truncated=any(len(s)>self.limit for s in full_candidate)
        candidate=[
            _top_levels(full_candidate[0],self.limit,reverse=True),
            _top_levels(full_candidate[1],self.limit,reverse=False),
        ]
        changes=[[],[]]
        if snapshot:
            for side in (0,1):
                for price,qty in candidate[side].items():
                    changes[side].append({'price_ticks':price,'quantity':qty})
        else:
            for side in (0,1):
                for price in prev[side]:
                    if price not in candidate[side]:
                        changes[side].append({'price_ticks':price,'quantity':'0'})
                for price,qty in candidate[side].items():
                    if prev[side].get(price)!=qty:
                        changes[side].append({'price_ticks':price,'quantity':qty})
        receipt={'kind':'snapshot' if snapshot else 'update','source_sequence':sequence,'source_timestamp_ns':source_ns,
            'origin':self.origin,'native_event':{'snapshot':snapshot,'bids':changes[0],'asks':changes[1],'sequence':None}}
        counts=(self.snapshots+int(snapshot),self.updates+int(not snapshot))
        try:self.apply(**receipt['native_event'])
        except Exception as error:raise ProviderError('coinbase_native_rejected') from error
        self._full_bids,self._full_asks=full_candidate
        self.bids,self.asks=candidate;self.last_book_ns=now;self.state='CANDIDATE_READY';self.snapshots,self.updates=counts;self.snapshot_truncated=truncated
        return receipt
