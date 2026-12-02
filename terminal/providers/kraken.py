"""Provisional Kraken-v2 shaped profile, independently authored fixtures only.

Official book/checksum documentation is partially reviewed; full protocol/terms
qualification remains open. This implementation is NOT a verified
live protocol claim. Native callback owns financial state; cache here is bounded
wire-decimal text solely for candidate checksum validation. No inferred order IDs.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from collections import deque
import asyncio
import datetime as dt
import hashlib
import json
import re
import time
import zlib
from typing import Callable, AsyncIterator

BOOK_SESSION_PROFILE = 'BOOK_SESSION_V1'
BOOK_DEPTH_SESSION_PROFILE = 'BOOK_SESSION_DEPTH_V2'
BOOK_LARGE_DEPTH_PROFILE = 'BOOK_SESSION_LARGE_DEPTH_V3'
LARGE_DEPTHS = (500, 1000)
LARGE_BOOK_PAYLOAD = 256 * 1024
MAX_PAYLOAD = 65536
UINT64_MAX = 2**64 - 1
PRICE_MAX = 2**63 - 1
DECIMAL = re.compile(r'(?:0|[1-9][0-9]*)(?:\.[0-9]+)?\Z')
STAMP = re.compile(r'(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,9}))?Z\Z')


def _sanitize_key_name(key) -> str:
    if type(key) is not str:
        return f'<{type(key).__name__}>'
    return ''.join(ch if 32 <= ord(ch) <= 126 else '?' for ch in key[:64])


def structure_diagnostic(
    *,
    message_type: str,
    observed_keys=None,
    expected_keys=None,
    value_types: dict | None = None,
    extra: dict | None = None,
) -> dict:
    """Return strictly sanitized structural metadata with zero raw provider values."""
    diag: dict = {'message_type': message_type}
    if observed_keys is not None and expected_keys is not None:
        obs = set(observed_keys)
        exp = set(expected_keys)
        unexpected = sorted(_sanitize_key_name(k) for k in (obs - exp))[:16]
        missing = sorted(_sanitize_key_name(k) for k in (exp - obs))[:16]
        if unexpected:
            diag['unexpected_keys'] = unexpected
        if missing:
            diag['missing_keys'] = missing
    if value_types:
        diag['value_types'] = {
            _sanitize_key_name(k): str(v) for k, v in sorted(value_types.items())[:16]
        }
    if extra:
        diag.update(extra)
    return diag


class ProviderError(ValueError):
    def __init__(self, code: str, diagnostic: dict | None = None):
        self.code = code
        self.diagnostic = diagnostic
        super().__init__(code)


@dataclass(frozen=True)
class Permission:
    docs_reviewed: bool = False
    private_display_approved: bool = False
    cloud_processing_approved: bool = False
    recording_approved: bool = False
    evidence_reference: str = ''
    local_processing_approved: bool = False
    deployment_scope: str = 'cloud'

    def require_live(self) -> None:
        if self.deployment_scope not in ('cloud', 'local'):
            raise ProviderError('permission_or_current_protocol_unverified')
        processing_approved = (
            self.local_processing_approved
            if self.deployment_scope == 'local'
            else self.cloud_processing_approved
        )
        if not (self.docs_reviewed and self.private_display_approved and processing_approved and self.evidence_reference):
            raise ProviderError('permission_or_current_protocol_unverified')


def _pairs(items):
    out = {}
    for key, value in items:
        if key in out:
            raise ProviderError('duplicate_json_key')
        out[key] = value
    return out


def decode(raw: str) -> dict:
    return _decode_frame(raw, MAX_PAYLOAD)


def _decode_frame(raw: str, limit: int) -> dict:
    if type(raw) is not str or len(raw) > limit:
        raise ProviderError('payload_limit')
    try:
        size = len(raw.encode('utf-8'))
        if size > limit:
            raise ProviderError('payload_limit')
        value = json.loads(raw, parse_float=Decimal, parse_int=Decimal,
                           parse_constant=lambda _: (_ for _ in ()).throw(ProviderError('nonfinite_number')),
                           object_pairs_hook=_pairs)
    except (ValueError, RecursionError, InvalidOperation) as error:
        if isinstance(error, ProviderError):
            raise
        raise ProviderError('malformed_json') from error
    if type(value) is not dict:
        raise ProviderError('object_required')
    if size > MAX_PAYLOAD and value.get('channel') != 'book':
        raise ProviderError('payload_limit')
    return value


def decimal_wire(value, *, maximum: int, scale: int) -> tuple[str, str]:
    if type(value) not in (str, Decimal, int) or type(value) is bool:
        raise ProviderError('decimal_required')
    if type(value)is Decimal:
        if not value.is_finite():raise ProviderError('decimal_invalid')
        # JSON numbers may use scientific notation. Expand only after checking
        # its exact tuple size;format(...,'f') does not use Decimal precision.
        sign,digits,exponent=value.as_tuple()
        point=len(digits)+exponent
        length=(point if exponent>=0 else len(digits)+1 if point>0 else 2-point+len(digits))+sign
        if length>48:raise ProviderError('decimal_grammar')
        text=format(value,'f')
    else:text = str(value)
    if len(text) > 48 or not DECIMAL.fullmatch(text):
        raise ProviderError('decimal_grammar')
    try:
        x = Decimal(text)
        # Integer multiplication without Decimal's context-dependent rounding.
        sign, digits, exponent = x.as_tuple()
        coefficient = int(''.join(map(str, digits)))
        numerator = coefficient * scale * (10 ** max(exponent, 0))
        divisor = 10 ** max(-exponent, 0)
        result, remainder = divmod(numerator, divisor)
    except (InvalidOperation, ValueError) as error:
        raise ProviderError('decimal_invalid') from error
    if remainder:
        raise ProviderError('nonintegral_unit')
    if result > maximum:
        raise ProviderError('numeric_range')
    return str(result), text


def timestamp_ns(value: str) -> str:
    if type(value) is not str:
        raise ProviderError('timestamp_required')
    m = STAMP.fullmatch(value)
    if not m:
        raise ProviderError('timestamp_grammar')
    try:
        day = dt.date.fromisoformat(m[1])
        h, minute, second = map(int, m.group(2, 3, 4))
        if h > 23 or minute > 59 or second > 59:
            raise ValueError()
        seconds = (day - dt.date(1970, 1, 1)).days * 86400 + h * 3600 + minute * 60 + second
        ns = seconds * 10**9 + int((m[5] or '').ljust(9, '0'))
        if ns < 0 or ns > 2**63 - 1:
            raise ValueError()
        return str(ns)
    except ValueError as error:
        raise ProviderError('timestamp_range') from error


def bounded_integer(value, maximum, code):
    if type(value) not in (Decimal, int) or not 0 <= value <= maximum or value != int(value):
        raise ProviderError(code)
    return int(value)


def checksum(bids: dict[str, tuple[str, str]], asks: dict[str, tuple[str, str]]) -> int:
    # Candidate profile: asks ascending then bids descending, top ten each,
    # concatenated wire decimal digits stripped of '.' and leading zeros.
    def digits(text):
        return text.replace('.', '').lstrip('0')
    pieces = []
    for side, reverse in ((asks, False), (bids, True)):
        for key in sorted(side, key=int, reverse=reverse)[:10]:
            price, qty = side[key]
            pieces.extend((digits(price), digits(qty)))
    return zlib.crc32(''.join(pieces).encode('ascii')) & 0xffffffff


class KrakenBookAdapter:
    provider = 'kraken'
    capabilities = {
        'book_level': 'L2', 'order_ids': False, 'fifo': False,
        'exchange_sequence': False, 'candidate_crc32': True,
        'profile_verified': False, 'live_connectivity_verified': False,
        'recording': False, 'trades': True,
    }

    def __init__(self, apply_native: Callable, *, symbol='BTC/USD', price_scale=100,
                 quantity_scale=100000000, depth=10, stale_ns=10_000_000_000, origin='HISTORICAL_SYNTHETIC', ordered_updates=False,
                 book_session_profile=None, book_request_id=None):
        if book_session_profile == BOOK_LARGE_DEPTH_PROFILE:
            supported_depths = LARGE_DEPTHS
        else:
            supported_depths=(10,25,100) if book_session_profile==BOOK_DEPTH_SESSION_PROFILE else (10,)
        if (type(depth) is not int or depth not in supported_depths or type(price_scale) is not int or
                type(quantity_scale) is not int or not 1 <= price_scale <= 10**9 or
                not 1 <= quantity_scale <= 10**9 or type(stale_ns) is not int or
                not 1 <= stale_ns <= 60_000_000_000 or symbol not in ('BTC/USD', 'ETH/USD')):
            raise ProviderError('configuration')
        if type(ordered_updates)is not bool:raise ProviderError('configuration')
        self.ordered_updates=ordered_updates
        if book_session_profile not in(None,BOOK_SESSION_PROFILE,BOOK_DEPTH_SESSION_PROFILE,BOOK_LARGE_DEPTH_PROFILE):raise ProviderError('book_session_profile')
        if book_session_profile in (BOOK_DEPTH_SESSION_PROFILE, BOOK_LARGE_DEPTH_PROFILE) and not ordered_updates:raise ProviderError('book_depth_ordered_updates_required')
        if book_session_profile is None:
            if book_request_id is not None:raise ProviderError('book_session_profile')
        elif type(book_request_id)is not int or not 0<=book_request_id<=UINT64_MAX:
            raise ProviderError('book_request_id')
        self.frame_limit = LARGE_BOOK_PAYLOAD if book_session_profile == BOOK_LARGE_DEPTH_PROFILE else MAX_PAYLOAD
        self.snapshot_rows_per_side = depth if book_session_profile == BOOK_LARGE_DEPTH_PROFILE else 100
        # The subscription depth caps retained prices. An incremental frame
        # can update the same price repeatedly before retention and CRC checks.
        self.update_rows_per_side = 2 * depth if book_session_profile == BOOK_LARGE_DEPTH_PROFILE else 100
        self.book_session_profile=book_session_profile;self.book_request_id=book_request_id
        self._book_generation=0;self._book_acknowledged=False;self._book_unsubscribe_id=None
        if origin not in ('HISTORICAL_SYNTHETIC','LIVE_OBSERVED'):raise ProviderError('origin')
        self.origin=origin
        self.apply_native = apply_native
        self.symbol = symbol
        self.price_scale, self.quantity_scale = price_scale, quantity_scale
        self.depth, self.stale_ns = depth, stale_ns
        self.bids, self.asks = {}, {}
        self.state, self.reason = 'DISCONNECTED', 'not_connected'
        self.last_receive_ns = None
        self.last_book_receive_ns = None
        self.last_digest = None
        self.rejected = self.duplicates = self.snapshots = self.updates = 0
        self.trades = deque(maxlen=256)
        self.trade_ids = set()
        self._trade_identities = {}
        self.backoff_attempt = 0
        self.last_trade_snapshot = False

    def book_subscription_request(self):
        # Pure request construction;never opens a socket or changes permissions.
        result={'method':'subscribe','params':{'channel':'book','symbol':[self.symbol],'depth':self.depth,'snapshot':True}}
        if self.book_session_profile is not None:result['req_id']=self.book_request_id+self._book_generation
        return result

    def book_unsubscription_request(self,request_id=0):
        """Construct the Kraken v2 request and retire book publication immediately."""
        if self.book_session_profile is None or not self._book_acknowledged or self._book_unsubscribe_id is not None:
            raise ProviderError('book_unsubscription_not_active')
        if (type(request_id)is not int or not 0<=request_id<=UINT64_MAX
                or request_id==self.book_subscription_request()['req_id']):
            raise ProviderError('book_unsubscription_request_id')
        request={'method':'unsubscribe','params':{'channel':'book','symbol':[self.symbol],'depth':self.depth},
                 'req_id':request_id}
        self._book_unsubscribe_id=request_id
        self._book_acknowledged=False
        self.state,self.reason='UNSUBSCRIBING','book_unsubscription_requested'
        return request

    def connect(self):
        self._book_unsubscribe_id=None
        if self.book_session_profile is not None:
            generation=self._book_generation+1
            if self.book_request_id+generation>UINT64_MAX:raise ProviderError('book_request_id_exhausted')
            self._book_generation=generation;self._book_acknowledged=False
        self.state, self.reason = 'CONNECTING', 'awaiting_subscription'
        self.bids, self.asks = {}, {}
        self.last_digest, self.last_receive_ns, self.last_book_receive_ns = None, None, None
        self.trades.clear(); self.trade_ids.clear(); self._trade_identities.clear()
        self.last_trade_snapshot=False

    def disconnected(self):
        self._book_unsubscribe_id=None
        self._book_acknowledged=False
        self.state, self.reason = 'DISCONNECTED', 'transport_closed'
        self.bids, self.asks = {}, {}
        self.last_digest, self.last_receive_ns, self.last_book_receive_ns = None, None, None
        self.trades.clear(); self.trade_ids.clear(); self._trade_identities.clear()
        self.last_trade_snapshot=False

    def recovery_delay(self) -> int:
        delay = min(30, 2 ** min(self.backoff_attempt, 5))
        self.backoff_attempt = min(self.backoff_attempt + 1, 6)
        return delay

    def status(self, now_ns: int) -> dict:
        if self.last_book_receive_ns is not None and now_ns - self.last_book_receive_ns > self.stale_ns and self.state == 'LIVE':
            self.state, self.reason = 'STALE', 'depth_freshness_deadline'
        return {'state': self.state, 'reason': self.reason, 'provider': self.provider,
                'rejected': self.rejected, 'duplicates': self.duplicates,
                'snapshots': self.snapshots, 'updates': self.updates,
                'origin': self.origin, 'source_sequence': None, 'continuity': 'checksum_scoped_not_exchange_sequence',
                'capabilities': dict(self.capabilities)}

    def _level(self, item):
        if type(item) is not dict or set(item) - {'price', 'qty'} or set(item) != {'price', 'qty'}:
            raise ProviderError('level_fields')
        price, pt = decimal_wire(item['price'], maximum=PRICE_MAX, scale=self.price_scale)
        qty, qt = decimal_wire(item['qty'], maximum=UINT64_MAX, scale=self.quantity_scale)
        if price == '0':
            raise ProviderError('zero_price')
        return price, qty, pt, qt

    def feed(self, raw: str, now_ns: int) -> dict:
        return self._admit_frame(raw, now_ns)

    def _admit_frame(self, raw, now_ns, *, payload=None, source_sha256=None):
        if type(now_ns) is not int or now_ns < 0 or (self.last_receive_ns is not None and now_ns < self.last_receive_ns):
            if self.book_session_profile is not None:self._book_acknowledged=False
            self.rejected+=1
            self.state, self.reason = 'GAP_DETECTED', 'receive_clock_regression'
            raise ProviderError('receive_clock_regression')
        try:
            return self._feed(raw, now_ns, payload=payload, source_sha256=source_sha256)
        except (ProviderError, MemoryError):
            if self.book_session_profile is not None:self._book_acknowledged=False
            self.rejected += 1
            self.state, self.reason = 'GAP_DETECTED', 'invalid_or_uncommitted_payload'
            raise

    def _feed(self, raw: str, now_ns: int, *, payload=None, source_sha256=None) -> dict:
        if payload is None:
            payload = _decode_frame(raw, self.frame_limit)
        if payload.get('method')=='unsubscribe':
            return self._book_unsubscription_ack(payload,now_ns)
        if payload.get('method') == 'subscribe':
            if payload.get('success') is not True:
                raise ProviderError('subscription_rejected')
            result = payload.get('result')
            if type(result) is not dict or result.get('channel') not in ('book', 'trade') or result.get('symbol') != self.symbol:
                raise ProviderError('subscription_identity')
            if result['channel']=='book' and self.book_session_profile is not None:return self._book_ack(payload,result,now_ns)
            if result['channel']=='book' and self.state not in ('LIVE','STALE'):
                self.state, self.reason = 'SYNCHRONIZING', 'awaiting_valid_snapshot'
            return {'kind': 'acknowledgment', 'source_sequence': None}
        if payload.get('channel') == 'status':
            result=self._status(payload);self.last_receive_ns=now_ns;return result
        if payload.get('channel') == 'heartbeat':
            if set(payload)!={'channel'}:raise ProviderError('heartbeat_fields')
            self.last_receive_ns = now_ns
            return {'kind': 'heartbeat', 'source_sequence': None}
        if payload.get('channel') == 'trade':
            return self._trade(payload, now_ns)
        if payload.get('channel') != 'book' or payload.get('type') not in ('snapshot', 'update'):
            raise ProviderError('unsupported_message')
        if self.book_session_profile is not None:
            if set(payload)!={'channel','type','data'}:raise ProviderError('book_envelope_fields')
            if not self._book_acknowledged:raise ProviderError('book_acknowledgment_required')
        if type(payload.get('data')) is not list or len(payload['data']) != 1:
            raise ProviderError('one_symbol_batch_required')
        data = payload['data'][0]
        if type(data) is not dict or data.get('symbol') != self.symbol:
            raise ProviderError('symbol_mismatch')
        snapshot = payload['type'] == 'snapshot'
        if not snapshot and self.state not in ('LIVE', 'STALE'):
            raise ProviderError('snapshot_required')
        if not {'bids', 'asks', 'checksum'} <= set(data) or set(data) - {'symbol', 'bids', 'asks', 'checksum', 'timestamp'}:
            raise ProviderError('book_fields')
        source_time = data.get('timestamp')
        source_ns = None if source_time is None else timestamp_ns(source_time)
        wire_checksum = bounded_integer(data['checksum'], 2**32-1, 'checksum_field')
        digest = source_sha256 if source_sha256 is not None else hashlib.sha256(raw.encode()).hexdigest()
        if digest == self.last_digest and self.state == 'LIVE':
            self.duplicates += 1
            return {'kind': 'duplicate', 'source_sequence': None}
        candidate = [{}, {}] if snapshot else [self.bids.copy(), self.asks.copy()]
        row_limit = self.snapshot_rows_per_side if snapshot else self.update_rows_per_side
        for cache, side in zip(candidate, ('bids', 'asks')):
            levels = data[side]
            if type(levels) is not list or len(levels) > row_limit:
                raise ProviderError('update_budget')
            if snapshot and len(levels) > self.depth:
                raise ProviderError('snapshot_depth')
            seen = set()
            for item in levels:
                price, qty, pt, qt = self._level(item)
                if price in seen and (snapshot or not self.ordered_updates):
                    raise ProviderError('duplicate_level')
                seen.add(price)
                if snapshot and qty == '0':
                    raise ProviderError('zero_snapshot_level')
                if qty == '0':
                    cache.pop(price, None)
                else:
                    cache[price] = (pt, qt)
            # Retain only subscribed depth after all wire-ordered absolute updates.
            # The official CRC remains top ten even for the opt-in deeper profile.
            retained = sorted(cache, key=int, reverse=side == 'bids')[:self.depth]
            cache_copy = {k: cache[k] for k in retained}
            cache.clear(); cache.update(cache_copy)
        if candidate[0] and candidate[1] and max(map(int,candidate[0])) > min(map(int,candidate[1])):
            raise ProviderError('crossed_book')
        if checksum(*candidate) != wire_checksum:
            raise ProviderError('checksum_mismatch')
        # Project only the accepted bounded cache diff. Explicitly delete trimmed
        # old worst levels; never ask native to invent deeper liquidity.
        changes = []
        for before, after in zip((self.bids, self.asks), candidate):
            levels = [] if snapshot else [{'price_ticks': k, 'quantity': '0'} for k in before if k not in after]
            for k in after:
                qty, _ = decimal_wire(after[k][1], maximum=UINT64_MAX, scale=self.quantity_scale)
                if snapshot or before.get(k) != after[k]:
                    levels.append({'price_ticks': k, 'quantity': qty})
            changes.append(levels)
        # Prepare the owned receipt/counters before native commit: publication
        # allocation failure cannot strand native state ahead of accepted cache.
        receipt = {'native_event':{'snapshot':snapshot,'bids':changes[0],'asks':changes[1],'sequence':None},
                   'kind': 'snapshot' if snapshot else 'update', 'source_timestamp': source_time,
                   'source_timestamp_ns': source_ns, 'source_sequence': None,
                   'receive_monotonic_ns': str(now_ns), 'origin': self.origin,
                   'integration_profile': 'unverified_kraken_v2_authored_v1'}
        if self.book_session_profile in (BOOK_DEPTH_SESSION_PROFILE, BOOK_LARGE_DEPTH_PROFILE):
            receipt.update(book_session_profile=self.book_session_profile,subscribed_depth=self.depth,
                           checksum_depth=10,checksum_scope='top_10_per_side_only',
                           retained_levels={'bids':len(candidate[0]),'asks':len(candidate[1])})
        next_snapshots, next_updates = self.snapshots + int(snapshot), self.updates + int(not snapshot)
        try:
            self.apply_native(snapshot=snapshot, bids=changes[0], asks=changes[1], sequence=None)
        except Exception as error:
            raise ProviderError('native_rejected') from error
        self.bids, self.asks = candidate
        self.last_digest, self.last_receive_ns, self.last_book_receive_ns = digest, now_ns, now_ns
        self.state, self.reason = 'LIVE', 'authored_profile_validated_not_live_connectivity'
        self.backoff_attempt = 0
        self.snapshots, self.updates = next_snapshots, next_updates
        return receipt

    def _book_unsubscription_ack(self,payload,now_ns):
        # https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/book#unsubscribe
        if self._book_unsubscribe_id is None or self.state!='UNSUBSCRIBING':
            raise ProviderError('book_unsubscription_not_pending')
        if set(payload)-{'method','result','success','req_id','time_in','time_out','error'} or type(payload.get('success'))is not bool:
            raise ProviderError('book_unsubscription_ack_fields')
        request=bounded_integer(payload.get('req_id'),UINT64_MAX,'book_unsubscription_request_id')
        if request!=self._book_unsubscribe_id:raise ProviderError('book_unsubscription_request_id')
        times={name:timestamp_ns(payload[name])for name in ('time_in','time_out')if name in payload}
        if len(times)==2 and int(times['time_out'])<int(times['time_in']):raise ProviderError('book_ack_time_order')
        if not payload['success']:
            error=payload.get('error')
            if ('result'in payload or type(error)is not str or not 1<=len(error)<=512
                    or any(ord(char)<32 for char in error)):
                raise ProviderError('book_unsubscription_ack_fields')
            raise ProviderError('book_unsubscription_rejected')
        result=payload.get('result')
        if ('error'in payload or type(result)is not dict or set(result)!={'channel','symbol','depth'}
                or result['channel']!='book' or result['symbol']!=self.symbol
                or bounded_integer(result['depth'],1000,'book_unsubscription_depth')!=self.depth):
            raise ProviderError('book_unsubscription_ack_identity')
        self._book_unsubscribe_id=None
        self.bids={};self.asks={}
        self.last_digest=None;self.last_book_receive_ns=None;self.last_receive_ns=now_ns
        self.state,self.reason='UNSUBSCRIBED','book_unsubscription_acknowledged'
        return {'kind':'acknowledgment','method':'unsubscribe','channel':'book','request_id':str(request),
                'book_session_profile':self.book_session_profile,'depth':self.depth,
                'local_generation':str(self._book_generation),'source_times_ns':times,'source_sequence':None}

    def _book_ack(self,payload,result,now_ns):
        # Official response fields plus a deliberately restricted local negotiation.
        if self.state not in('CONNECTING','SYNCHRONIZING','LIVE','STALE'):raise ProviderError('book_session_not_connecting')
        if set(payload)-{'method','success','result','req_id','time_in','time_out'}:raise ProviderError('book_ack_fields')
        if set(result)-{'channel','symbol','depth','snapshot','warnings'}or not {'channel','symbol','depth','snapshot'}<=set(result):raise ProviderError('book_ack_fields')
        depth=bounded_integer(result['depth'],1000,'book_ack_depth')
        if depth!=self.depth or result['snapshot']is not True:raise ProviderError('book_ack_options')
        request=bounded_integer(payload.get('req_id'),UINT64_MAX,'book_ack_request_id')
        if request!=self.book_request_id+self._book_generation:raise ProviderError('book_ack_request_id')
        warnings=result.get('warnings',[])
        if type(warnings)is not list or len(warnings)>16 or any(type(w)is not str or len(w)>256 or any(ord(c)<32 for c in w)for w in warnings):raise ProviderError('book_ack_warnings')
        times={name:timestamp_ns(payload[name])for name in('time_in','time_out')if name in payload}
        if set(times)=={'time_in','time_out'}and int(times['time_out'])<int(times['time_in']):raise ProviderError('book_ack_time_order')
        receipt={'kind':'acknowledgment','source_sequence':None,'book_session_profile':self.book_session_profile,
                 'request_id':str(request),'depth':depth,'snapshot':True,'warnings':list(warnings),
                 'local_generation':str(self._book_generation),'source_times_ns':times}
        self._book_acknowledged=True;self.last_receive_ns=now_ns
        if self.state not in('LIVE','STALE'):self.state,self.reason='SYNCHRONIZING','awaiting_valid_snapshot'
        return receipt

    def _status(self,payload):
        # Official Kraken WebSocket v2 status channel:
        # https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/status
        if set(payload)!={'channel','type','data'} or payload.get('type')!='update' or type(payload.get('data')) is not list or len(payload['data'])!=1:
            raise ProviderError(
                'status_fields',
                structure_diagnostic(
                    message_type='status',
                    observed_keys=payload.keys(),
                    expected_keys={'channel','type','data'},
                    value_types={'type':type(payload.get('type')).__name__,'data':type(payload.get('data')).__name__},
                    extra={'data_len':len(payload['data']) if type(payload.get('data')) is list else None},
                ),
            )
        status=payload['data'][0]
        base={'api_version','connection_id','system','version'}
        extended=base|{'upcoming_maintenance','emergency'}
        if type(status) is not dict or set(status) not in (base,extended):
            observed=status.keys() if type(status) is dict else ()
            raise ProviderError(
                'status_fields',
                structure_diagnostic(
                    message_type='status.data[0]',
                    observed_keys=observed,
                    expected_keys=extended if ({'upcoming_maintenance','emergency'} & set(observed)) else base,
                    value_types={k:type(status[k]).__name__ for k in observed} if type(status) is dict else {'item':type(status).__name__},
                ),
            )
        if status['api_version']!='v2' or type(status['version']) is not str or not re.fullmatch(r'[A-Za-z0-9._-]{1,32}',status['version']):
            raise ProviderError('status_version')
        identity=str(bounded_integer(status['connection_id'],UINT64_MAX,'status_connection_id'))
        if status['system']!='online':raise ProviderError('provider_not_online')
        receipt={'kind':'status','api_version':'v2','connection_id':identity,'system':'online','version':status['version'],'source_sequence':None}
        if 'upcoming_maintenance' in status:
            from .kraken_public_session import _events
            receipt['upcoming_maintenance']=_events(status['upcoming_maintenance'],emergency=False)
            receipt['emergency']=_events(status['emergency'],emergency=True)
        return receipt

    def _trade(self, payload, now_ns):
        if set(payload)!={'channel','type','data'}:raise ProviderError('trade_fields')
        if payload.get('type') not in ('snapshot', 'update') or type(payload.get('data')) is not list or len(payload['data']) > 100:
            raise ProviderError('trade_batch')
        pending = []
        ids = set()
        for item in payload['data']:
            if type(item) is not dict or set(item)-{'symbol','side','price','qty','trade_id','timestamp','ord_type'}:raise ProviderError('trade_fields')
            if 'ord_type' in item and item['ord_type'] not in ('limit','market'):raise ProviderError('trade_order_type')
            if type(item) is not dict or item.get('symbol') != self.symbol or item.get('side') not in ('buy', 'sell'):
                raise ProviderError('trade_identity')
            tid = item.get('trade_id')
            key = str(bounded_integer(tid, UINT64_MAX, 'trade_id'))
            if key in ids:
                raise ProviderError('duplicate_trade_in_batch')
            ids.add(key)
            price, _ = decimal_wire(item.get('price'), maximum=PRICE_MAX, scale=self.price_scale)
            qty, _ = decimal_wire(item.get('qty'), maximum=UINT64_MAX, scale=self.quantity_scale)
            if price == '0' or qty == '0':
                raise ProviderError('zero_trade')
            ns = timestamp_ns(item.get('timestamp'))
            identity=(price,qty,item['side'],ns,item.get('ord_type'))
            if key in self._trade_identities:
                if identity!=self._trade_identities[key]:raise ProviderError('conflicting_trade_identity')
                continue
            trade={'trade_id':key,'price_ticks':price,'quantity':qty,
                   'side':item['side'],'source_timestamp':item['timestamp'],
                   'source_timestamp_ns':ns,'origin':self.origin}
            if 'ord_type' in item:trade['source_order_type']=item['ord_type']
            pending.append((trade,identity))
        next_trades, next_ids = self.trades.copy(), self.trade_ids.copy()
        next_identities=self._trade_identities.copy()
        for trade,identity in pending:
            if len(next_trades) == next_trades.maxlen:
                evicted=next_trades[0]['trade_id']
                next_ids.remove(evicted);next_identities.pop(evicted)
            next_trades.append(trade);next_ids.add(trade['trade_id']);next_identities[trade['trade_id']]=identity
        receipt = {'kind': 'trades', 'trades': [dict(trade) for trade,_ in pending],
                   'deduplication_window': '256', 'source_sequence': None}
        self.trades, self.trade_ids, self._trade_identities = next_trades, next_ids, next_identities
        self.last_trade_snapshot = payload['type']=='snapshot'
        self.last_receive_ns = now_ns
        return receipt


def transport_subscriptions(symbol, subscriptions=None, *, book_profile=None):
    """Bounded subscription intent only; no permission or provider qualification."""
    if symbol not in ('BTC/USD', 'ETH/USD'):raise ProviderError('configuration')
    if book_profile not in (None, BOOK_LARGE_DEPTH_PROFILE):
        raise ProviderError('transport_subscriptions')
    if subscriptions is None and book_profile is not None:
        raise ProviderError('transport_subscriptions')
    if subscriptions is None:
        return [{'method':'subscribe','params':{'channel':'book','symbol':[symbol],'depth':10,'snapshot':True}},
                {'method':'subscribe','params':{'channel':'trade','symbol':[symbol],'snapshot':False}}]
    if type(subscriptions)is not list or len(subscriptions)!=2:raise ProviderError('transport_subscriptions')
    from copy import deepcopy
    result=deepcopy(subscriptions)
    allowed_depths = LARGE_DEPTHS if book_profile == BOOK_LARGE_DEPTH_PROFILE else (10, 25, 100)
    for request,channel in zip(result,('book','trade')):
        if type(request)is not dict or set(request)!={'method','params','req_id'}:raise ProviderError('transport_subscriptions')
        params=request['params'];required={'channel','symbol','snapshot'}|({'depth'}if channel=='book'else set())
        if request['method']!='subscribe' or type(params)is not dict or set(params)!=required:raise ProviderError('transport_subscriptions')
        if params['channel']!=channel or params['symbol']!=[symbol] or type(params['snapshot'])is not bool:raise ProviderError('transport_subscriptions')
        if channel=='book' and (params['snapshot']is not True or type(params['depth'])is not int or params['depth']not in allowed_depths):raise ProviderError('transport_subscriptions')
        if type(request['req_id'])is not int or not 0<=request['req_id']<=UINT64_MAX:raise ProviderError('transport_subscriptions')
    if result[0]['req_id']==result[1]['req_id']:raise ProviderError('transport_subscriptions')
    return result


def application_pong(raw,request_id,sent_at_ns,received_at_ns):
    # Kraken Spot v2 ping uses an application request ID and provider timestamps.
    # Neither its latency nor its response establishes book liveness.
    payload=decode(raw)
    if (payload.get('method')!='pong' or payload.get('success') is not True or
        bounded_integer(payload.get('req_id'),2**31-1,'application_pong_request')!=request_id or
        set(payload)-{'method','success','req_id','time_in','time_out'} or
        ('time_in'in payload)!=('time_out'in payload)):
        raise ProviderError('application_pong_rejected')
    if type(sent_at_ns)is not int or type(received_at_ns)is not int or not 0<=sent_at_ns<=received_at_ns<=UINT64_MAX:
        raise ProviderError('application_pong_receive_clock')
    first=timestamp_ns(payload['time_in']) if 'time_in'in payload else None
    last=timestamp_ns(payload['time_out']) if 'time_out'in payload else None
    if first is not None and int(last)<int(first):raise ProviderError('application_pong_source_clock')
    return {'schema':'gig.kraken.application_pong.v1','request_id':str(request_id),
            'sent_monotonic_ns':str(sent_at_ns),'received_monotonic_ns':str(received_at_ns),
            'round_trip_ns':str(received_at_ns-sent_at_ns),'time_in_ns':first,'time_out_ns':last,
            'source_sha256':hashlib.sha256(raw.encode('utf-8')).hexdigest(),
            'market_data_freshness_established':False}


async def _close_websocket(ws, timeout: float = 1.0) -> None:
    """Deterministically close a WebSocket within a strict timeout, aborting transport on hang."""
    close = getattr(ws, 'close', None)
    if callable(close):
        try:
            await asyncio.wait_for(close(), timeout=timeout)
            return
        except (TimeoutError, asyncio.CancelledError, Exception):
            pass
    transport = getattr(ws, 'transport', None)
    abort = getattr(transport, 'abort', None)
    if callable(abort):
        abort()


async def live_messages(permission: Permission, *, stop: asyncio.Event, symbol='BTC/USD', subscriptions=None, book_profile=None, book_close_commands=None,
                        require_scope=None, application_probe=None) -> AsyncIterator[str]:
    """Explicit future opt-in transport; NEVER invoked by synthetic/default startup.

    Requires reviewed current protocol and legal evidence. Retains no market payload.
    No retries beyond caller-controlled lifecycle. ws client honors inherited proxy.
    """
    permission.require_live()
    if require_scope is not None:require_scope()
    if application_probe is not None and not callable(application_probe):raise ProviderError('application_probe_profile')
    requests=transport_subscriptions(symbol,subscriptions,book_profile=book_profile)
    import websockets.asyncio.client
    class FixedEndpoint(websockets.asyncio.client.connect):
        def process_redirect(self,error):
            # A provider redirect must not expand this explicit outbound allowlist.
            return error
    async with FixedEndpoint(
            'wss://ws.kraken.com/v2', max_size=LARGE_BOOK_PAYLOAD if book_profile == BOOK_LARGE_DEPTH_PROFILE else MAX_PAYLOAD, max_queue=4,
            open_timeout=10, close_timeout=1, ping_interval=20, ping_timeout=10) as ws:
        try:
            async def send(message):
                if stop.is_set():return False
                if require_scope is not None:require_scope()
                await asyncio.wait_for(ws.send(json.dumps(message)),timeout=1)
                if require_scope is not None:require_scope()
                return not stop.is_set()

            loop=asyncio.get_running_loop()
            counter=1_000_000_000
            reserved={0}
            for request in requests:
                reply=request.get('req_id')
                if reply is not None:reserved.update((reply,reply+1))
                if not await send(request):return
            probe_at=loop.time()+20
            pending=None
            while not stop.is_set():
                if require_scope is not None:require_scope()
                now=loop.time()
                if pending is not None and now>=pending[2]:raise ProviderError('application_pong_deadline')
                closing=book_close_commands is not None and not book_close_commands.empty()
                if application_probe is not None and not closing and pending is None and now>=probe_at:
                    while counter in reserved:counter+=1
                    if counter>2**31-1:raise ProviderError('application_ping_request_budget')
                    sent=time.monotonic_ns()
                    if not await send({'method':'ping','req_id':counter}):return
                    pending=(counter,sent,now+5)
                    counter+=1
                if book_close_commands is not None and not book_close_commands.empty():
                    command=book_close_commands.get_nowait()
                    expected={'method':'unsubscribe','req_id':0,'params':{
                        'channel':'book','symbol':[symbol],'depth':requests[0]['params']['depth']}}
                    if type(command) is tuple:
                        trade_request_id=requests[1].get('req_id')
                        if type(trade_request_id)is not int or trade_request_id>=UINT64_MAX:
                            raise ProviderError('transport_joint_unsubscription_scope')
                        trade={'method':'unsubscribe','req_id':trade_request_id+1,
                               'params':{'channel':'trade','symbol':[symbol]}}
                        if command!=(expected,trade):raise ProviderError('transport_joint_unsubscription_scope')
                        for item in command:
                            if not await send(item):return
                    else:
                        if command!=expected:raise ProviderError('transport_book_unsubscription_scope')
                        if not await send(command):return
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=0.5)
                except asyncio.TimeoutError:
                    continue
                if type(raw) is not str:
                    raise ProviderError('text_frame_required')
                if require_scope is not None:require_scope()
                if pending is not None and loop.time()>=pending[2]:
                    raise ProviderError('application_pong_deadline')
                if application_probe is not None and (pending is not None or '"pong"' in raw):
                    frame=_decode_frame(raw,LARGE_BOOK_PAYLOAD if book_profile==BOOK_LARGE_DEPTH_PROFILE else MAX_PAYLOAD)
                    if frame.get('method')=='pong':
                        if pending is None:raise ProviderError('application_pong_unsolicited')
                        application_probe(application_pong(raw,pending[0],pending[1],time.monotonic_ns()))
                        pending=None
                        probe_at=loop.time()+20
                        continue
                yield raw
        finally:
            await _close_websocket(ws, timeout=1.0)
