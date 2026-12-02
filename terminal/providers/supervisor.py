"""Single-event-loop, bounded feed lifecycle; production endpoint is fixed.

Injected transports are synthetic-only regardless of their Permission assertions.
No provider credentials, arbitrary URLs, raw payload logging or automatic startup.
"""
import asyncio
from contextlib import suppress
import os
import random
import math
import time
import gig_microstructure as gig
from .kraken import (BOOK_SESSION_PROFILE, BOOK_DEPTH_SESSION_PROFILE, BOOK_LARGE_DEPTH_PROFILE,
                     LARGE_DEPTHS, KrakenBookAdapter, Permission, ProviderError, live_messages)

from urllib.parse import urlparse

SYMBOLS=('BTC/USD','ETH/USD')
CLOUD_ENVIRONMENT_MARKERS=(
    'CODESPACES','GITHUB_ACTIONS','CI','KUBERNETES_SERVICE_HOST',
    'AWS_EXECUTION_ENV','AWS_LAMBDA_FUNCTION_NAME',
    'ECS_CONTAINER_METADATA_URI','ECS_CONTAINER_METADATA_URI_V4',
    'GOOGLE_CLOUD_PROJECT','GCLOUD_PROJECT','CLOUD_RUN_JOB','K_SERVICE',
    'WEBSITE_INSTANCE_ID','RENDER','FLY_APP_NAME','RAILWAY_ENVIRONMENT',
    'HEROKU_DYNO_ID','VERCEL',
)
LOCAL_LOOPBACK_HOSTS=('127.0.0.1','localhost','::1')
TERMINAL_PROTOCOL_ERRORS=frozenset({
    'session_record_budget',
    'provider_permission_changed',
    'cloud_processing_not_approved',
    'deployment_scope',
    'status_fields',
    'status_version',
    'subscription_rejected',
    'subscription_identity',
    'unsupported_message',
    'book_envelope_fields',
    'book_fields',
    'book_ack_fields',
    'book_ack_options',
    'trade_fields',
    'heartbeat_fields',
    'public_status_fields',
    'public_status_event_fields',
    'public_next_step_fields',
    'public_ack_fields',
    'coinbase_subscription',
    'coinbase_unsupported',
    'coinbase_unknown_fields',
    'coinbase_product',
    'coinbase_level_fields',
    'coinbase_update_fields',
})


def is_local_only_environment(environment) -> bool:
    for marker in CLOUD_ENVIRONMENT_MARKERS:
        raw=environment.get(marker)
        if raw is not None and str(raw).strip().lower() not in ('','0','false','no'):
            return False
    host=environment.get('GIG_HOST')
    if host is not None:
        normalized=str(host).strip().lower()
        if normalized and normalized not in LOCAL_LOOPBACK_HOSTS:
            return False
    origins=environment.get('GIG_ALLOWED_ORIGINS')
    if origins is not None and str(origins).strip():
        for entry in str(origins).split(','):
            token=entry.strip()
            if not token:
                continue
            parsed=urlparse(token)
            if parsed.scheme not in ('http','https') or (parsed.hostname or '').lower() not in LOCAL_LOOPBACK_HOSTS:
                return False
    return True


def configured_permission(environment,provider='kraken'):
    if provider not in ('kraken','coinbase'):raise ProviderError('configuration')
    prefix='GIG_LIVE_' if provider=='kraken' else 'GIG_COINBASE_'
    reference=environment.get(prefix+'PERMISSION_REFERENCE','')
    if type(reference)is not str or len(reference)>256 or any(not 32<=ord(x)<=126 for x in reference):
        raise ProviderError('permission_reference')
    scope=environment.get(prefix+'DEPLOYMENT_SCOPE','cloud')
    if type(scope)is not str or scope not in ('cloud','local'):
        raise ProviderError('deployment_scope')
    if scope=='local' and not is_local_only_environment(environment):
        raise ProviderError('cloud_processing_not_approved')
    return Permission(environment.get(prefix+'PROTOCOL_REVIEWED')=='1',
        environment.get(prefix+'PRIVATE_DISPLAY_APPROVED')=='1',
        environment.get(prefix+'CLOUD_PROCESSING_APPROVED')=='1',
        environment.get(prefix+'RECORDING_RETENTION_APPROVED')=='1',reference,
        local_processing_approved=environment.get(prefix+'LOCAL_PROCESSING_APPROVED')=='1',
        deployment_scope=scope)


class FeedSupervisor:
    def __init__(self,*,environment=None,transport=None,clock=time.monotonic_ns,
                 wall_clock=time.time_ns,sleep=asyncio.sleep,jitter=None,shutdown_seconds=3.):
        if type(shutdown_seconds)not in (int,float)or not math.isfinite(shutdown_seconds)or not .001<=shutdown_seconds<=5:raise ProviderError('shutdown_budget')
        self.command_lock=asyncio.Lock();self.retired=None;self.shutdown_seconds=shutdown_seconds;self.consecutive_failures=0;self.retry_budget=8
        self.environment=os.environ if environment is None else environment
        self.transport=live_messages if transport is None else transport
        self.provider='kraken'
        self.observed_transport=transport is None
        self.clock,self.wall_clock,self.sleep=clock,wall_clock,sleep
        self.jitter=jitter or random.SystemRandom().uniform
        self.task=None;self.stop_event=None
        self.symbol='BTC/USD';self.aggregate=None;self.adapter=None
        self.state='DISCONNECTED';self.reason='explicit_connection_required'
        self.reconnects=0;self.messages=0;self.failures=0;self.received_at_ns=None
        self.exchange_ns=None;self.kind=None;self.epoch=0;self.depth=10
        self.price_scale=100000000;self.quantity_scale=100000000
        self.permission=None;self.pending=False;self.capture=None
        self.subscribed_depth=10
        self.session_profile=None;self.coordinator=None;self.capture_token=None
        self.aggressor_side_reviewed=False
        self.application_ping_enabled=False
        self.coordinated_receipt=None;self.joint_research_ready=False;self.joint_sources={};self.joint_book_ordinal=None
        self.exchange_status_receipt=None
        self.application_probe_receipt=None
        self._book_close_commands=None
        self._book_close_ack=None
        self._close_pending_channels=set()
        self.last_book_unsubscription=None
        self.last_trade_unsubscription=None
        self.last_diagnostic=None

    def _configured_joint_depth(self, profile):
        token = self.environment.get('GIG_LIVE_KRAKEN_BOOK_DEPTH')
        if token is None:
            return 10
        if profile is None or token not in ('10', '25', '100', '500', '1000'):
            raise ProviderError('coordinator_depth_configuration')
        return int(token)

    def recording_writer_type(self):
        """Select a versioned writer before allocation; never reuse legacy receipts."""
        from terminal.l2_recording import L2Writer
        from terminal.kraken_joint_recording import JointL2Writer
        from .kraken_coordinator import PROFILE as JOINT_PROFILE
        profile=self.environment.get('GIG_LIVE_KRAKEN_SESSION_PROFILE')
        if self.provider!='kraken' or profile not in(None,JOINT_PROFILE):raise ProviderError('provider_recording_profile_unavailable')
        if self.session_profile != profile or self.subscribed_depth != self._configured_joint_depth(profile):
            raise ProviderError('provider_recording_profile_unavailable')
        return JointL2Writer if profile==JOINT_PROFILE else L2Writer

    def require_recording_profile(self,capture=None):
        from terminal.kraken_joint_recording import JointL2Writer
        joint=isinstance(getattr(capture,'writer',None),JointL2Writer)
        if self.session_profile is not None:
            from .kraken_coordinator import PROFILE as JOINT_PROFILE
            if self.session_profile!=JOINT_PROFILE or not joint or self.subscribed_depth != capture.writer.recording_depth:raise ProviderError('provider_recording_profile_unavailable')
        elif joint or self.environment.get('GIG_LIVE_KRAKEN_SESSION_PROFILE')is not None:
            raise ProviderError('provider_recording_profile_unavailable')

    def _new_book(self):
        if self.session_profile is not None:
            from .kraken_coordinator import KrakenSessionCoordinator
            if self.coordinator is None:
                if self.subscribed_depth in LARGE_DEPTHS:
                    book_profile = BOOK_LARGE_DEPTH_PROFILE
                elif self.subscribed_depth == 10:
                    book_profile = BOOK_SESSION_PROFILE
                else:
                    book_profile = BOOK_DEPTH_SESSION_PROFILE
                self.coordinator=KrakenSessionCoordinator(profile=self.session_profile,
                    depth=self.subscribed_depth,book_profile=book_profile,
                    native_capacity=max(256, 2 * self.subscribed_depth),
                    symbol=self.symbol,price_scale=self.price_scale,quantity_scale=self.quantity_scale,
                    origin='LIVE_OBSERVED' if self.observed_transport else 'HISTORICAL_SYNTHETIC')
            self.aggregate=None;self.adapter=self.coordinator._book
            self.capture_token=None;self.coordinated_receipt=None;self.joint_research_ready=False;self.joint_sources={};self.joint_book_ordinal=None
            self.exchange_ns=self.received_at_ns=None
            from terminal.l2_research import ResearchWindow
            self.research=ResearchWindow(aggressor_side_confirmed=self.aggressor_side_reviewed,
                                         require_trade_boundary=True)
            self.research_cache=None;self.research_cache_until=0
            return
        aggregate=gig._native.AggregateDepth(32 if self.provider=='kraken' else 256,1048576)
        def apply(**event):
            return gig._checked((aggregate.snapshot if event['snapshot'] else aggregate.update)(
                event['bids'],event['asks'],event['sequence']))
        origin='LIVE_OBSERVED' if self.observed_transport else 'HISTORICAL_SYNTHETIC'
        if self.provider=='kraken':
            adapter=KrakenBookAdapter(apply,symbol=self.symbol,price_scale=self.price_scale,quantity_scale=self.quantity_scale,origin=origin)
        else:
            from .coinbase_candidate import CoinbaseCandidate
            adapter=CoinbaseCandidate(apply,symbol=self.symbol.replace('/','-'),origin=origin)
        self.aggregate,self.adapter=aggregate,adapter
        self.exchange_ns=self.received_at_ns=None
        adapter.connect()
        from terminal.l2_research import ResearchWindow
        self.research=ResearchWindow(aggressor_side_confirmed=self.aggressor_side_reviewed,
                                     require_trade_boundary=True)
        self.research_cache=None;self.research_cache_until=0

    def cancel(self):
        """Invalidate publication synchronously before the next event-loop await."""
        self.epoch+=1
        if self.stop_event:self.stop_event.set()
        old=self.task;self.task=None
        if old is not None:self.retired=old
        old=self.retired
        if old and not old.done():old.cancel()
        self.state,self.reason='DISCONNECTED','operator_disconnected'
        if self.coordinator:self.coordinator.disconnected()
        self.capture_token=None
        self.application_probe_receipt=None
        if self.adapter:self.adapter.disconnected()
        self.received_at_ns=self.exchange_ns=None
        return old

    async def close(self):
        async with self.command_lock:await self._close()

    async def _unsubscribe_before_close(self):
        if (self._book_close_commands is None or self.coordinator is None or self.capture_token is None
                or self.task is None or self.task.done() or self.state!='LIVE_VERIFIED'
                or self.capture and self.capture.state in ('RECORDING','FINALIZING')):
            return
        try:
            self._require_active_permission()
            joint=self.environment.get('GIG_LIVE_KRAKEN_GRACEFUL_JOINT_UNSUBSCRIBE')=='1'
            if not joint and self.environment.get('GIG_LIVE_KRAKEN_GRACEFUL_UNSUBSCRIBE')!='1':
                return
            command=(tuple(self.coordinator.joint_unsubscription_requests(self.capture_token)) if joint
                     else self.coordinator.book_unsubscription_request(self.capture_token))
        except ProviderError:
            return
        acknowledged=asyncio.get_running_loop().create_future()
        self._book_close_ack=acknowledged
        pending={'book','trade'} if joint else {'book'}
        self._close_pending_channels=set(pending)
        self._book_close_commands.put_nowait(command)
        self.state,self.reason='DISCONNECTING','joint_unsubscription_pending' if joint else 'book_unsubscription_pending'
        self.received_at_ns=self.exchange_ns=None
        self.joint_sources={}
        try:
            await asyncio.wait_for(acknowledged,timeout=1.25)
        except TimeoutError:
            pass
        finally:
            self.last_book_unsubscription=('CLOSED_WITHOUT_ACK' if 'book'in self._close_pending_channels else 'ACKNOWLEDGED')
            if joint:
                self.last_trade_unsubscription=('CLOSED_WITHOUT_ACK' if 'trade'in self._close_pending_channels else 'ACKNOWLEDGED')
            else:
                self.last_trade_unsubscription=None
            self._close_pending_channels.clear()
            self._book_close_ack=None

    async def _close(self):
        try:
            await self._unsubscribe_before_close()
        finally:
            old=self.cancel()
        epoch=self.epoch
        if old:
            done,_=await asyncio.wait({old},timeout=self.shutdown_seconds)
            if not done:
                self.state,self.reason='ERROR','worker_shutdown_pending'
                raise ProviderError(self.reason)
            with suppress(asyncio.CancelledError,Exception):old.result()
            if self.retired is old:self.retired=None
        if self.capture is not None:await self.capture.stop()
        return epoch

    async def start(self,symbol='BTC/USD',*,provider='kraken'):
        async with self.command_lock:return await self._start(symbol,provider=provider)

    async def _start(self,symbol,*,provider):
        if symbol not in SYMBOLS or provider not in ('kraken','coinbase'):raise ProviderError('configuration')
        epoch=await self._close()
        if epoch!=self.epoch:raise ProviderError('control_command_superseded')
        if self.provider!=provider:self.capture=None
        self.provider=provider;self.symbol=symbol
        self.session_profile=None;self.coordinator=None;self.adapter=None;self.aggregate=None
        self.coordinated_receipt=None;self.exchange_status_receipt=None;self.application_probe_receipt=None;self.last_diagnostic=None
        self.joint_sources={}
        if self.observed_transport:
            if provider=='kraken':self.transport=live_messages
            else:
                from .coinbase_transport import live_messages as coinbase_messages
                self.transport=coinbase_messages
        self.permission=None
        # Gate before creating a task/socket or assigning observed provenance.
        enabled='GIG_LIVE_ENABLED' if provider=='kraken' else 'GIG_COINBASE_ENABLED'
        if self.environment.get(enabled)!='1':
            self.state,self.reason='ERROR','live_disabled_pending_protocol_and_usage_review'
            raise ProviderError(self.reason)
        try:
            permission=configured_permission(self.environment,provider);permission.require_live()
        except ProviderError as error:
            self.state='ERROR'
            self.reason=error.code if error.code in ('cloud_processing_not_approved','deployment_scope') else 'permission_or_current_protocol_unverified'
            raise
        self.symbol,self.permission=symbol,permission
        from .kraken_coordinator import PROFILE as JOINT_PROFILE
        profile=self.environment.get('GIG_LIVE_KRAKEN_SESSION_PROFILE') if provider=='kraken' else None
        if profile not in(None,JOINT_PROFILE):
            self.state,self.reason='ERROR','coordinator_profile';raise ProviderError(self.reason)
        try:
            self.subscribed_depth = self._configured_joint_depth(profile) if provider == 'kraken' else 10
        except ProviderError as error:
            self.state, self.reason = 'ERROR', error.code
            raise
        self.session_profile=profile;self.capture_token=None
        self.aggressor_side_reviewed=provider=='kraken' and self.environment.get('GIG_LIVE_AGGRESSOR_SIDE_REVIEWED')=='1'
        self.application_ping_enabled=provider=='kraken' and self.environment.get('GIG_LIVE_KRAKEN_APPLICATION_PING')=='1'
        if profile is not None:self.capture=None
        self.reconnects=self.messages=self.failures=self.consecutive_failures=0
        self._new_book();self.stop_event=asyncio.Event()
        self.state,self.reason='CONNECTING','awaiting_provider'
        epoch=self.epoch
        self.task=asyncio.create_task(self._run(epoch),name='gig-one-public-feed')

    def _require_active_permission(self):
        enabled='GIG_LIVE_ENABLED' if self.provider=='kraken' else 'GIG_COINBASE_ENABLED'
        try:
            current=configured_permission(self.environment,self.provider)
            current.require_live()
            if current!=self.permission or self.environment.get(enabled)!='1':raise ProviderError('provider_permission_changed')
            if self.provider=='kraken':
                profile=self.environment.get('GIG_LIVE_KRAKEN_SESSION_PROFILE')
                if (profile!=self.session_profile or self._configured_joint_depth(profile)!=self.subscribed_depth or
                    self.aggressor_side_reviewed!=(self.environment.get('GIG_LIVE_AGGRESSOR_SIDE_REVIEWED')=='1') or
                    self.application_ping_enabled!=(self.environment.get('GIG_LIVE_KRAKEN_APPLICATION_PING')=='1')):
                    raise ProviderError('provider_permission_changed')
        except ProviderError:
            raise ProviderError('provider_permission_changed')from None

    def catalog_state(self,provider):
        prefix='GIG_LIVE_' if provider=='kraken' else 'GIG_COINBASE_'
        try:
            permission=configured_permission(self.environment,provider)
            if self.environment.get(prefix+'ENABLED')!='1':raise ProviderError('source_disabled')
            permission.require_live()
            if provider=='kraken':
                from .kraken_coordinator import PROFILE
                profile=self.environment.get('GIG_LIVE_KRAKEN_SESSION_PROFILE')
                if profile not in (None,PROFILE):raise ProviderError('coordinator_profile')
                self._configured_joint_depth(profile)
        except ProviderError as exc:
            return {'status':'BLOCKED_UNVERIFIED','reason':exc.code,'live_connected':False}
        result={'status':'OPERATOR_CONFIGURED','reason':'Explicit connection required','live_connected':False}
        if provider==self.provider:
            result.update(runtime_state=self.state,depth=self.depth)
            if self.observed_transport and self.state=='LIVE_VERIFIED':
                try:
                    self._require_active_permission()
                    result['live_connected']=self.adapter is not None and self.adapter.status(self.clock())['state'] in ('LIVE','CANDIDATE_READY')
                except ProviderError:
                    result.update(runtime_state='ERROR',reason='provider_permission_changed')
        return result

    async def _run(self,epoch):
        attempt=0
        while epoch==self.epoch and not self.stop_event.is_set():
            self.pending=True
            try:
                self._require_active_permission()
                self._new_book()
                self.state,self.reason='SYNCHRONIZING','fresh_snapshot_required'
                deadline=self.clock()+15_000_000_000;stable_since=None
                token=None;options={}
                commands=None
                if self.coordinator:
                    token=self.coordinator.connect(f'kraken:{epoch}:{self.reconnects}')
                    self.capture_token=token;self.adapter=self.coordinator._book
                    options['subscriptions']=self.coordinator.subscription_requests(token)
                    if self.subscribed_depth in LARGE_DEPTHS:
                        options['book_profile'] = BOOK_LARGE_DEPTH_PROFILE
                    if self.observed_transport and (
                            self.environment.get('GIG_LIVE_KRAKEN_GRACEFUL_UNSUBSCRIBE')=='1' or
                            self.environment.get('GIG_LIVE_KRAKEN_GRACEFUL_JOINT_UNSUBSCRIBE')=='1'):
                        commands=asyncio.Queue(maxsize=1)
                        options['book_close_commands']=commands
                if self.observed_transport:
                    provider=self.provider
                    def scope():
                        if epoch!=self.epoch or self.stop_event.is_set() or provider!=self.provider:
                            raise ProviderError('provider_permission_changed')
                        self._require_active_permission()
                    options['require_scope']=scope
                    if self.application_ping_enabled:
                        segment=f'kraken:{epoch}:{self.reconnects}'
                        def admitted_probe(receipt):
                            scope()
                            self.application_probe_receipt={**receipt,'capture':segment,'origin':'LIVE_OBSERVED'}
                        options['application_probe']=admitted_probe
                self._book_close_commands=commands
                stream=self.transport(self.permission,stop=self.stop_event,symbol=self.symbol,**options)
                try:
                    async with asyncio.timeout(15):
                        # Includes connection establishment; subsequent receives each have a budget.
                        first=await anext(stream)
                    raw=first
                    while epoch==self.epoch and not self.stop_event.is_set():
                        self._require_active_permission()
                        self.pending=False
                        if self.messages>=1_000_000_000:raise ProviderError('session_record_budget')
                        now=self.clock();unix=str(self.wall_clock())
                        if self.coordinator:
                            receipt=self.coordinator.feed(raw,now,token=token)
                            self.coordinated_receipt=receipt
                            self.adapter=self.coordinator._book;self.aggregate=self.coordinator._native
                            joint=self.coordinator.view(now,depth=self.depth)
                            observed=receipt['source_receipt']
                            kind=observed['kind']
                            if kind=='status':
                                from copy import deepcopy
                                self.exchange_status_receipt={
                                    **{key:receipt[key] for key in ('capture','local_generation','connection_id','source_sha256','sha256','origin')},
                                    'schema':'gig.kraken.exchange_status_receipt.v1','received_at_ns':unix,
                                    'system':observed['system'],
                                    'upcoming_maintenance':deepcopy(observed.get('upcoming_maintenance')),
                                    'emergency':deepcopy(observed.get('emergency')),
                                }
                            if self._book_close_ack is not None:
                                if kind=='acknowledgment' and observed.get('method')=='unsubscribe':
                                    self._close_pending_channels.discard(observed.get('channel'))
                                if not self._close_pending_channels or joint['reconnect_required']:
                                    if not self._book_close_ack.done():self._book_close_ack.set_result(not self._close_pending_channels)
                                    return
                                raw=await asyncio.wait_for(anext(stream),timeout=2)
                                continue
                            source_channel=('book' if kind in ('snapshot','update') else 'trade' if kind=='trades' else
                                ('book_subscription' if 'book_session_profile' in observed else 'trade_subscription') if kind=='acknowledgment' else kind)
                            self.joint_sources[source_channel]={key:receipt[key] for key in ('sha256','source_sha256','capture','local_generation','connection_id','receive_monotonic_ns','kind','origin')}
                            if joint['reconnect_required']:raise ProviderError('coordinated_session_reconnect_required')
                            if kind in ('snapshot','update'):
                                self.received_at_ns=unix;self.exchange_ns=observed.get('source_timestamp_ns')
                                self.joint_book_ordinal=self.messages+1
                            if joint['book_eligible']:
                                self.state='LIVE_VERIFIED' if self.observed_transport else 'TESTED_WITH_FIXTURES'
                                self.reason='provisional_joint_L2_and_trade_not_full_market_or_L3'
                            if not joint['book_eligible'] and now>deadline:raise ProviderError('snapshot_deadline')
                            seeded_research=False
                            if joint['book_eligible'] and not self.joint_research_ready:
                                # The initial book can arrive before the trade subscription
                                # becomes eligible. Seed from its admitted state and receive
                                # boundary, independent of the frame that unlocked the joint view.
                                native=joint['book']
                                baseline={side:native[side][:self.depth] for side in ('bids','asks')}
                                self.research.observe({'kind':'snapshot'},baseline,
                                                      self.adapter.last_book_receive_ns,self.joint_book_ordinal)
                                self.research.open_trade_interval(now)
                                self.joint_research_ready=True
                                seeded_research=True
                        else:
                            seeded_research=False
                            receipt=self.adapter.feed(raw,now)
                            observed=receipt
                        if self.provider=='coinbase':
                            from .coinbase_transport import research_receipt
                            observed=research_receipt(receipt)
                        researchable=observed['kind'] in ('snapshot','update','trades')
                        if seeded_research and observed['kind'] in ('snapshot','update'):
                            researchable=False  # The same native state already seeded the window.
                        if researchable and (not self.coordinator or joint['book_eligible'] and self.joint_research_ready):
                            historical=observed.get('type')=='snapshot' if self.coordinator else getattr(self.adapter,'last_trade_snapshot',False)
                            research_event={**observed,'historical_snapshot':historical} if self.provider=='kraken' and observed['kind']=='trades' else observed
                            if not self.coordinator and research_event['kind']=='trades' and research_event.get('trades') and not research_event.get('historical_snapshot'):
                                self.research.open_trade_interval(now)
                            state=(joint['book'] if self.coordinator else gig._checked(self.aggregate.state())) if observed['kind']!='trades' else None
                            if state is not None:state={**state,'bids':state['bids'][:self.depth],'asks':state['asks'][:self.depth]}
                            self.research.observe(research_event,state,now,self.messages+1)
                        if self.capture is not None and self.capture.state in ('RECORDING','FINALIZING'):
                            self.require_recording_profile(self.capture)
                            self.capture.offer(raw,now,unix,receipt)
                        self.messages+=1;self.kind=receipt['kind']
                        if self.messages%64==0:await asyncio.sleep(0)
                        if receipt['kind'] in ('snapshot','update') and (not self.coordinator or joint['book_eligible']):
                            self.received_at_ns=unix
                            self.exchange_ns=(observed if self.coordinator else receipt).get('source_timestamp_ns')
                            self.state='LIVE_VERIFIED' if self.observed_transport else 'TESTED_WITH_FIXTURES'
                            self.reason='provisional_joint_L2_and_trade_not_full_market_or_L3' if self.coordinator else 'validated_subscribed_L2_not_full_market_or_L3'
                            if stable_since is None:stable_since=now
                            elif now-stable_since>=30_000_000_000:attempt=0;self.consecutive_failures=0
                        if self.adapter.state not in ('LIVE','CANDIDATE_READY') and self.clock()>deadline:
                            raise ProviderError('snapshot_deadline')
                        if self.adapter.status(self.clock())['state']=='STALE':
                            self.state='STALE';raise ProviderError('depth_freshness_deadline')
                        self.pending=True
                        raw=await asyncio.wait_for(anext(stream),timeout=10)
                finally:
                    if self._book_close_commands is commands:
                        self._book_close_commands=None
                    # Invalidate before fallible/awaiting close; no trusted publication window.
                    if epoch==self.epoch:
                        if self.reason!='provider_permission_changed':
                            self.state,self.reason='RESYNCING','stream_ended_snapshot_required'
                        self.received_at_ns=self.exchange_ns=None
                        self.joint_sources={}
                        if self.coordinator:self.coordinator.disconnected()
                        self.capture_token=None
                        self.application_probe_receipt=None
                        if self.capture is not None:await self.capture.abort('source_interrupted')
                    # Explicit generator closure closes socket even on parsing/native rejection.
                    if hasattr(stream,'aclose'):await stream.aclose()
                return
            except asyncio.CancelledError:
                raise
            except Exception as error:
                # Do not publish exception text: it may contain provider payload or URLs.
                if epoch!=self.epoch:return
                self.failures+=1;self.consecutive_failures+=1
                self.reason=error.code if isinstance(error,ProviderError) else 'provider_transport_or_integrity_failure'
                self.last_diagnostic=dict(error.diagnostic) if isinstance(error,ProviderError) and error.diagnostic else None
                terminal=isinstance(error,ProviderError) and error.code in TERMINAL_PROTOCOL_ERRORS
                self.state='ERROR' if terminal else 'RESYNCING'
                if self.adapter:self.adapter.disconnected()
                self.received_at_ns=self.exchange_ns=None
                if terminal:return
                if self.consecutive_failures>=self.retry_budget:
                    self.state,self.reason='ERROR','retry_budget_exhausted';return
            finally:self.pending=False
            if epoch!=self.epoch or self.stop_event.is_set():break
            self.reconnects+=1
            delay=min(30.0,2.0**min(attempt,5));attempt=min(attempt+1,5)
            jitter=self.jitter(.8,1.2)
            if type(jitter)not in (int,float)or not math.isfinite(jitter)or not .8<=jitter<=1.2:
                self.state,self.reason='ERROR','invalid_retry_jitter';return
            await self.sleep(delay*jitter)

    def view(self):
        now=self.clock()
        trusted=self.state in ('LIVE_VERIFIED','TESTED_WITH_FIXTURES')
        if (trusted or self.exchange_status_receipt is not None or self.application_probe_receipt is not None) and self.observed_transport:
            try:self._require_active_permission()
            except ProviderError:
                trusted=False
                self.state,self.reason='ERROR','provider_permission_changed'
                self.received_at_ns=self.exchange_ns=None
                self.joint_sources={}
                self.exchange_status_receipt=None
                self.application_probe_receipt=None
                if self.coordinator:self.coordinator.disconnected()
                if self.task and not self.task.done():self.task.cancel()
        joint=None
        if self.coordinator:
            try:joint=self.coordinator.view(now,depth=self.depth)
            except ProviderError as error:
                self.state,self.reason='ERROR',error.code;trusted=False
            if joint is not None and not joint['book_eligible']:
                if trusted:
                    self.state='STALE' if joint['reason']=='coordinator_book_stale' else 'RESYNCING'
                    self.reason=joint['reason']
                trusted=False
        elif trusted:
            status=self.adapter.status(now)
            if status['state'] not in ('LIVE','CANDIDATE_READY'):
                self.state='STALE' if status['state']=='STALE' else 'RESYNCING'
                self.reason=status['reason'];trusted=False
        native=(joint['book'] if self.coordinator else gig._checked(self.aggregate.state())) if trusted else None
        depth_counts={side:0 for side in ('bids','asks')}
        if native:
            full=native.get('full_depth_counts')
            depth_counts={side:int(full[side]) if full is not None else len(native[side]) for side in depth_counts}
        origin=('LIVE_OBSERVED' if self.observed_transport else 'HISTORICAL_SYNTHETIC') if native else 'UNAVAILABLE'
        metrics={name:None for name in ('spread','midprice','microprice','imbalance','bid_depth','ask_depth')}
        if native:
            for target,source in [('spread','spread'),('midprice','midpoint'),('microprice','microprice'),('imbalance','depth_imbalance'),('bid_depth','bid_depth'),('ask_depth','ask_depth')]:
                metrics[target]=native['metrics'][source]
        research={'status':'UNAVAILABLE','reason':'untrusted_or_stale_source'}
        if native and self.coordinator and not self.joint_research_ready:
            research['reason']='awaiting_jointly_eligible_book_snapshot'
        if native and (not self.coordinator or self.joint_research_ready):
            if self.research_cache is None or now>=self.research_cache_until:
                self.research_cache=self.research.view(now)
                self.research_cache['methodology']['depth_scope']='top '+str(self.depth)+' displayed levels per side;native depth totals may cover more admitted levels'
                self.research_cache_until=now+250_000_000
            from copy import deepcopy
            research=deepcopy(self.research_cache)
        age=None if not self.adapter or self.adapter.last_book_receive_ns is None else str(max(0,now-self.adapter.last_book_receive_ns))
        exchange_status=None
        if self.exchange_status_receipt is not None:
            from copy import deepcopy
            exchange_status=deepcopy(self.exchange_status_receipt)
            token=self.capture_token
            exchange_status['current_connection']=(token is not None and token.capture==exchange_status['capture']
                and str(token.generation)==exchange_status['local_generation'])
        return {'origin':origin,'instrument':self.symbol,'source_instrument':self.symbol if self.provider=='kraken' else self.symbol.replace('/','-'),'provider':self.provider,'venue':'Kraken' if self.provider=='kraken' else 'Coinbase Exchange',
            'feed_type':'L2_AGGREGATE','price_scale':str(self.price_scale),'quantity_scale':str(self.quantity_scale),
            'subscribed_depth':self.subscribed_depth if self.provider=='kraken' else None,
            'checksum_depth':10 if self.provider=='kraken' else None,
            'checksum_scope':'top_10_per_side_only' if self.provider=='kraken' else None,
            'book':{'bids':native['bids'][:self.depth] if native else [],'asks':native['asks'][:self.depth] if native else []},
            'revision':native['revision'] if native else '0','metrics':metrics,'source_timestamp_ns':self.exchange_ns,
            'received_at_ns':self.received_at_ns,'position':0,'event_count':0,'playing':False,
            'feed':{'state':self.state,'reason':self.reason,'real_time':bool(native and self.observed_transport),
                'sequence_complete':False,'capture_complete':False,'stale':not trusted,'data_age_ns':age,
                'reconnections':self.reconnects,'messages':self.messages,'failures':self.failures,'consecutive_failures':self.consecutive_failures,'retry_budget':self.retry_budget,'retry_reset_after_stable_seconds':30,'retired_worker_pending':bool(self.retired and not self.retired.done()),
                **({'book_unsubscription':self.last_book_unsubscription} if self.last_book_unsubscription else {}),
                **({'trade_unsubscription':self.last_trade_unsubscription} if self.last_trade_unsubscription else {}),
                **({'exchange_status_receipt':exchange_status} if exchange_status else {}),
                **({'application_pong':dict(self.application_probe_receipt)} if self.application_probe_receipt is not None else {}),
                **({'last_diagnostic':dict(self.last_diagnostic)} if self.last_diagnostic is not None else {}),
                'depth':self.depth,'native_depth_counts':depth_counts,'last_kind':self.kind,'pending_receive':self.pending,
                'snapshots':self.adapter.snapshots if self.adapter else 0,
                'updates':self.adapter.updates if self.adapter else 0,
                'trade_window_count':len(self.coordinator._public.trades if self.coordinator else self.adapter.trades) if trusted else 0,
                'joint_session':None if joint is None else {key:value for key,value in joint.items() if key!='book'},
                'integrity':'candidate_CRC32_scoped_no_exchange_sequence' if self.provider=='kraken' else 'ordered_capture_no_documented_L2_sequence_or_checksum_proof','protocol_review':'operator_attested' if self.permission else 'unverified'},
            'native_core_status':({'scope':self.provider+'_L2','initialized':native['initialized'],'revision':native['revision'],'sequence':native['sequence'],'pmr_live_bytes':native['pmr_live_bytes'],'pmr_peak_bytes':native['pmr_peak_bytes']} if native else {'scope':self.provider+'_L2','published':False,'state':self.state}),
            'research':research,
            'recording':self.capture.status() if self.capture else {'state':'DISABLED'},
            'flow':{'trades':([dict(t) for t in self.coordinator._public.trades] if self.coordinator else list(self.adapter.trades)) if trusted else [],'classification':'provider_reported_side_not_inferred_cancellations'},
            'provenance':{'category':origin,'dataset':None,'complete_initialization':False,
                'initialization_scope':'subscribed aggregate L2 only','recording_enabled':self.capture is not None and self.capture.state=='RECORDING',
                'clock':'receive:monotonic_ns;wall:unix_ns;exchange:optional_RFC3339',
                'native_metrics_scope':'all admitted native levels;display is top '+str(self.depth),
                'profile':self.session_profile or ('provisional_kraken_v2' if self.provider=='kraken' else 'provisional_coinbase_exchange'),'permission':'operator_attested' if self.permission else 'unverified',
                'deployment_scope':self.permission.deployment_scope if self.permission else None,
                'joint_source_receipts':{key:dict(value) for key,value in self.joint_sources.items()},
                'source_sequence':None,'session_segment':f'{self.provider}:{self.epoch}:{self.reconnects}',
                'session_segment_scope':'local_capture_boundary_not_exchange_session_or_sequence','redistribution_permitted':False},
            'capabilities':{'live':self.observed_transport and self.permission is not None,'aggregate_l2':True,
                'native_replay':True,'simulation':True,'recording':bool(self.observed_transport and self.provider=='kraken' and self.permission and self.permission.recording_approved and self.environment.get('GIG_LIVE_RECORDING_ENABLED')=='1'),'observed_lobster':False,
                'observed_itch':False,'order_ids':False,'fifo':False}}
