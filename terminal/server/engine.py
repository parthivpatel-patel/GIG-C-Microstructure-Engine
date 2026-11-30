"""Single-owner native research session. All financial calculations remain in C++."""
from collections import deque
from copy import deepcopy
from fractions import Fraction
import hashlib
import json
import re
import time

import gig_microstructure as gig

from .fixtures import EVENTS, FIXTURE_SHA256, benchmark, plan_config, replay_config, rules, sim_config


class ControlError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def exact_quantity(value):
    if type(value) is not str or not value.isascii() or not value.isdecimal() or value.startswith('0') or len(value) > 7:
        raise ControlError('INVALID_QUANTITY', 'quantity must be a canonical decimal string between 1 and 1000000')
    if not 1 <= int(value) <= 1_000_000:
        raise ControlError('INVALID_QUANTITY', 'quantity exceeds simulation budget')
    return value


def exact_simulation_fee(value):
    if type(value)is not str or not re.fullmatch(r'-?(?:0|[1-9][0-9]{0,3})(?:\.[0-9]{1,6})?',value):
        raise ControlError('INVALID_SIMULATION_FEE','enter signed ticks per lot with up to six decimal places')
    fee=Fraction(value)
    if abs(fee)>1000:
        raise ControlError('INVALID_SIMULATION_FEE','fees or rebates must be within 1000 ticks per lot')
    return {'numerator':str(fee.numerator),'denominator':str(fee.denominator)}


def _simulation_volumes(profile,algorithm,slices):
    if type(profile) is not dict or algorithm not in ('VWAP','POV'):
        raise ControlError('INVALID_VOLUME_PROFILE','an explicit volume profile requires VWAP or POV')
    key='weights' if algorithm=='VWAP' else 'lots_per_slice'
    fields={key} if algorithm=='VWAP' else {key,'numerator','denominator'}
    if set(profile)!=fields or type(profile[key]) is not list or len(profile[key])!=slices:
        raise ControlError('INVALID_VOLUME_PROFILE','one bounded volume value per requested slice is required')
    def volume(value):
        if type(value) is not str or not re.fullmatch(r'0|[1-9][0-9]{0,18}',value):
            raise ControlError('INVALID_VOLUME_PROFILE','volume parameters must be exact canonical decimal integers')
        return int(value)
    amounts=[volume(value) for value in profile[key]]
    if not any(amounts) or sum(amounts)>2**64-1:
        raise ControlError('INVALID_VOLUME_PROFILE','positive aggregate volume within the native bound is required')
    if algorithm=='POV':
        numerator,denominator=volume(profile['numerator']),volume(profile['denominator'])
        if not 0<numerator<=denominator:
            raise ControlError('INVALID_VOLUME_PROFILE','POV participation must be greater than zero and at most one')
    return {name:profile[name] for name in fields}


def authored_quote_flow(position, source_references=False, quote_coverage=False):
    if type(position)is not int or not 2<=position<=len(EVENTS):
        raise ControlError('NATIVE_FLOW_POSITION','At least two admitted authored observations are required')
    replay=gig.Replay(rules(),replay_config(),limits={'max_orders':'128','max_levels':'32','max_snapshot_depth':'20'},
                      resource_budget_bytes='33554432')
    interval=50_000_000
    clock='terminal-authored-replay-clock-v2'
    quotes=[]
    for index,event in enumerate(EVENTS[:position]):
        replay.apply(event)
        quotes.append(replay.quote_observation(str(index*interval),clock))
    window=min(20,position-1)*interval
    config={'utc_clock':clock,'window':str(window),'quote_lag':'0','horizon':'0',
            'max_quote_age':str(interval),'sampling_interval':str(interval),
            'continuity_complete':True,'complete_top_updates':True}
    as_of=str((position-1)*interval)
    sources=None
    if source_references:
        native=gig.flow_analytics_with_sources(quotes,[],config,as_of).to_dict()['data']
        sources=native['sources']
        result=native['flow']['data']['result']
    else:
        result=gig.flow_analytics(quotes,[],config,as_of).to_dict()['data']['result']
    summary=result['summary']
    report={'schema':'gig.terminal.authored_quote_flow.v1','origin':'HISTORICAL_SYNTHETIC',
            'dataset':'terminal-authored-v2','fixture_sha256':FIXTURE_SHA256,'position':position,
            'clock':'AUTHORED_LOGICAL_50MS','as_of_elapsed_ns':result['as_of'],'window_ns':str(window),
            'quote_scope':'One exact top-of-book observation per committed authored event.',
            'metrics':{key:summary[key]for key in ('ofi','quote_intensity','window_return','realized_variance')},
            'parents':result['parents'],
            'trade_observations_used':False,'provider_requested':False}
    if sources is not None:report['source_references']=sources
    if quote_coverage:report['quote_coverage']=gig.quote_coverage(quotes,config,as_of).to_dict()['data']
    return report


class NativeSession:
    """Mutated only on the ASGI event loop, never shared with a background thread."""
    def __init__(self):
        self._initialize()
        self.restart()

    def _initialize(self):
        """Fresh process-local controls;restoration never opens feeds or resumes play."""
        self._itch_selection = None
        self._itch_completion = None
        self._itch_partial = None
        self.itch_session = None
        self.live_feed = None
        self.recorded_session = None
        self.recorded_read_authorized = None
        self.mode = 'HISTORICAL_REPLAY'
        self.dataset = 'terminal-authored-v2'
        self.aggregate = None
        self.adapter = None
        self.playing = False
        self.speed = 1
        self.position = 0
        self.notifications = deque(maxlen=16)
        self.started = time.monotonic()
        self.clients = 0
        self.rejected = 0
        self.stream_timeouts = 0
        self.last_simulation = None
        self.replay = None

    def checkpoint(self,implementation_sha256):
        if self.itch_session is not None:
            from terminal.itch_product import implementation_identity,ItchProductError
            if implementation_sha256!=implementation_identity():raise ItchProductError('itch_product_current_code_required')
            return self.itch_session.capture()
        from terminal.session_recovery import capture
        return capture(self,implementation_sha256)

    @classmethod
    def restore_checkpoint(cls,payload,expected_sha256,implementation_sha256):
        if type(payload)is bytes:
            from terminal.itch_product import ItchProduct,implementation_identity,ItchProductError
            if implementation_sha256!=implementation_identity():raise ItchProductError('itch_product_current_code_required')
            candidate=ItchProduct.restore(payload,expected_sha256)
            session=cls.__new__(cls);session._initialize();session._itch_selection=(payload,expected_sha256);session.itch_session=candidate;session.dataset='itch-checkpoint-v1';session.position=candidate.position;session.speed=candidate.speed;return session
        from terminal.session_recovery import restore
        return restore(payload,expected_sha256,implementation_sha256,session_type=cls)

    def select_itch_checkpoint(self,raw,expected_sha256):
        from terminal.itch_product import ItchProduct
        if self.mode!='HISTORICAL_REPLAY' or self.live_feed is not None and getattr(self.live_feed,'task',None) is not None and not self.live_feed.task.done():raise ControlError('ITCH_SESSION_CONTROL','Stop the active source before selecting a checkpoint')
        candidate=ItchProduct.restore(raw,expected_sha256)
        self._itch_selection=(raw,expected_sha256);self.itch_session=candidate;self.recorded_session=None;self.replay=None;self.aggregate=None;self.adapter=None
        self.dataset='itch-checkpoint-v1';self.mode='HISTORICAL_REPLAY';self.playing=False;self.position=candidate.position;self.speed=candidate.speed

    def _select_pinned_itch(self,candidate,dataset):
        if candidate is None:
            raise ControlError('DATASET_UNAVAILABLE','An independently pinned ITCH source is required')
        if self.mode!='HISTORICAL_REPLAY' or self.live_feed is not None and getattr(self.live_feed,'task',None) is not None and not self.live_feed.task.done():
            raise ControlError('ITCH_SESSION_CONTROL','Stop the active source before changing the ITCH session')
        self.itch_session=candidate;self.recorded_session=None;self.replay=None;self.aggregate=None;self.adapter=None
        self.dataset=dataset;self.playing=False;self.position=candidate.position;self.speed=candidate.speed

    def select_itch_completion(self):
        from terminal.itch_completed_product import DATASET
        self._select_pinned_itch(self._itch_completion,DATASET)

    def select_itch_partial(self):
        from terminal.itch_completed_product import PARTIAL_DATASET
        self._select_pinned_itch(self._itch_partial,PARTIAL_DATASET)

    def reset_aggregate(self):
        from terminal.providers.kraken import KrakenBookAdapter
        aggregate = gig._native.AggregateDepth(32, 1048576)
        def apply(snapshot, bids, asks, sequence):
            return gig._checked((aggregate.snapshot if snapshot else aggregate.update)(bids, asks, sequence))
        self.aggregate = aggregate
        self.adapter = KrakenBookAdapter(apply)
        self.position = 0

    def _guard_recorded_access(self):
        if (self.recorded_session is not None and self.recorded_read_authorized is not None
                and not self.recorded_read_authorized()):
            self.recorded_session.invalidate_permission()
            self.position=0
            self.playing=False

    @property
    def source_events(self):
        if self.itch_session is not None:return range(self.itch_session.total)
        if self.recorded_session is not None:
            self._guard_recorded_access()
            return range(self.recorded_session.event_count)
        if self.dataset == 'kraken-authored-profile-v1':
            from terminal.providers.fixtures import EVENTS as profile_events
            return profile_events
        return EVENTS

    def restart(self):
        self.playing = False
        if self.itch_session is not None:
            self.itch_session.seek(self.itch_session.minimum);self.position=self.itch_session.position;return
        if self.recorded_session is not None:
            self.position=0;return
        if self.dataset == 'kraken-authored-profile-v1':
            self.reset_aggregate()
            self.step()
            return
        self.replay = gig.Replay(rules(), replay_config(), limits={
            'max_orders': '128', 'max_levels': '32', 'max_snapshot_depth': '20'},
            resource_budget_bytes='33554432')
        self.position = 0
        for _ in range(20):
            self.step()

    def step(self):
        if self.itch_session is not None:
            try:accepted=self.itch_session.step()
            except (gig.EngineError,ValueError):
                self.playing=False;self.itch_session.playing=False;raise
            self.position=self.itch_session.position
            if self.position==self.itch_session.total:self.playing=False
            self.itch_session.playing=self.playing
            return accepted
        if self.recorded_session is not None:
            self._guard_recorded_access()
            if self.position>=self.recorded_session.event_count:self.playing=False;return False
            self.position+=1
            if self.position==self.recorded_session.event_count:self.playing=False
            return True
        if self.position >= len(self.source_events):
            self.playing = False
            return False
        if self.dataset == 'kraken-authored-profile-v1':
            self.adapter.feed(self.source_events[self.position], self.position * 50_000_000)
        else:
            self.replay.apply(EVENTS[self.position])
        self.position += 1
        return True

    def tick(self):
        """One bounded replay-worker iteration;never lets a refused frame kill it."""
        if not self.playing or self.mode!='HISTORICAL_REPLAY':return 0
        accepted=0
        try:
            for _ in range(self.speed):
                if not self.step():break
                accepted+=1
        except (gig.EngineError,ValueError) as exc:
            self.playing=False
            if self.itch_session is not None:self.itch_session.playing=False
            message=f'{exc.code_name}: {exc.field}' if isinstance(exc,gig.EngineError) else 'Bounded replay source or resource admission refused;accepted checkpoint retained.'
            self.notifications.append({'code':'NATIVE_REPLAY_REJECTED','message':message})
        return accepted

    def control(self, action, value=None):
        if self.itch_session is not None and action!='dataset':
            from terminal.itch_product import ItchProductError
            try:self.itch_session.control(action,value)
            except ItchProductError as exc:raise ControlError('ITCH_SESSION_CONTROL',str(exc))from None
            self.position=self.itch_session.position;self.speed=self.itch_session.speed;self.playing=self.itch_session.playing;return
        if action == 'mode':
            if value not in ('HISTORICAL_REPLAY', 'SIMULATION', 'LIVE'):
                raise ControlError('INVALID_MODE', 'unknown operating mode')
            self.playing = False
            self.mode = value
        elif action == 'dataset':
            if value=='itch-completed-v1':
                self.select_itch_completion();return
            if value=='itch-partial-v1':
                self.select_itch_partial();return
            if value=='itch-checkpoint-v1' and self._itch_selection is not None:
                self.select_itch_checkpoint(*self._itch_selection);return
            from terminal.lobster_playback import DATASET as lobster_dataset
            if value==lobster_dataset:
                from terminal.lobster_playback import AuthoredLobsterPlayback
                if not hasattr(gig._native,'lobster_reference_pairs'):
                    raise ControlError('NATIVE_CAPABILITY_UNAVAILABLE','Native paired-reference playback is unavailable')
                candidate=AuthoredLobsterPlayback()
                self.itch_session=None;self.recorded_session=candidate;self.recorded_read_authorized=None
                self.replay=None;self.aggregate=None;self.adapter=None
                self.dataset=value;self.mode='HISTORICAL_REPLAY';self.position=0;self.playing=False
                return
            if value not in ('terminal-authored-v2', 'kraken-authored-profile-v1'):
                raise ControlError('DATASET_UNAVAILABLE', 'only authored native or provider-shaped fixtures may be selected')
            if value == 'kraken-authored-profile-v1' and not hasattr(gig._native, 'AggregateDepth'):
                raise ControlError('NATIVE_CAPABILITY_UNAVAILABLE', 'rebuild the native package with aggregate depth support')
            # Stage the new source before replacing the accepted session.
            candidate = NativeSession()
            candidate.dataset = value
            if value != 'terminal-authored-v2': candidate.restart()
            self.itch_session=None;self.recorded_session=None
            self.dataset, self.mode, self.playing = value, 'HISTORICAL_REPLAY', False
            self.replay, self.aggregate, self.adapter = candidate.replay, candidate.aggregate, candidate.adapter
            self.position = candidate.position
        elif action == 'speed':
            if type(value) is not int or value not in (1, 2, 4, 8):
                raise ControlError('INVALID_SPEED', 'speed must be one of 1, 2, 4, 8')
            self.speed = value
        elif action == 'seek':
            if self.mode != 'HISTORICAL_REPLAY' or type(value) is not int or not 0 <= value <= len(self.source_events):
                raise ControlError('INVALID_SEEK', 'seek requires authored replay position within the source boundary')
            if self.recorded_session is not None:
                self.position=value;self.playing=False;return
            if self.dataset == 'kraken-authored-profile-v1':
                self.reset_aggregate()
                for _ in range(value): self.step()
                self.playing = False
                return
            candidate = gig.Replay(rules(), replay_config(), limits={
                'max_orders':'128', 'max_levels':'32', 'max_snapshot_depth':'20'}, resource_budget_bytes='33554432')
            candidate.run(EVENTS[:value])
            self.replay, self.position, self.playing = candidate, value, False
        elif action in ('play', 'pause', 'step', 'restart'):
            if self.mode != 'HISTORICAL_REPLAY':
                raise ControlError('MODE_RESTRICTION', 'replay controls require Historical Replay mode')
            if action == 'play':
                self.playing = self.position < len(self.source_events)
            elif action == 'pause':
                self.playing = False
            elif action == 'step':
                self.playing = False
                self.step()
            else:
                self.restart()
        elif action == 'connect':
            if value not in (None, 'kraken'):
                raise ControlError('UNSUPPORTED_PROVIDER', 'only the provisional Kraken profile is available')
            self.mode = 'LIVE'
            self.playing = False
            self.notifications.append({'code': 'LIVE_BLOCKED', 'message': 'Live transport is disabled: official documentation and terms could not be verified through the environment proxy.'})
        else:
            raise ControlError('UNKNOWN_ACTION', 'unknown control action')

    def state(self):
        if self.itch_session is not None:return self.itch_session.view(self)
        live = self.mode == 'LIVE'
        simulation = self.mode == 'SIMULATION'
        origin = 'UNAVAILABLE' if live else 'SIMULATED' if simulation else 'HISTORICAL_SYNTHETIC'
        recorded = self.recorded_session is not None and not live and not simulation
        if recorded:self._guard_recorded_access()
        authored = not live and not simulation and not recorded
        book = self.replay.snapshot('10')['data']['book'] if authored and self.replay is not None else {'bids': [], 'asks': [], 'revision': '0'}
        profile = self.dataset == 'kraken-authored-profile-v1'
        metrics = {name: None for name in ('spread', 'midprice', 'microprice', 'imbalance', 'top_imbalance', 'bid_depth', 'ask_depth')}
        aggregate = gig._checked(self.aggregate.state()) if profile and self.aggregate is not None else None
        if profile and authored and aggregate is not None:
            book = {'bids':aggregate['bids'], 'asks':aggregate['asks'], 'revision':aggregate['revision']}
            for target, source in [('spread','spread'),('midprice','midpoint'),('microprice','microprice'),('imbalance','depth_imbalance'),('bid_depth','bid_depth'),('ask_depth','ask_depth')]:
                metrics[target] = aggregate['metrics'][source]
        elif authored and self.replay is not None:
            native = self.replay.metrics('10')['data']['result']['metrics']
            for target, source in [('spread', 'spread'), ('midprice', 'midpoint'), ('microprice', 'microprice'),
                                   ('imbalance', 'depth_imbalance'), ('top_imbalance', 'top_imbalance'),
                                   ('bid_depth', 'bid_depth'), ('ask_depth', 'ask_depth')]:
                metrics[target] = native[source]['value']
        from terminal.providers.fixtures import SHA256 as profile_sha
        result = {
            'schema_version': '1', 'mode': self.mode, 'origin': origin,
            'instrument': 'BTC/USD' if live or profile else 'SYNTH-USD', 'provider': 'kraken' if live else 'authored-kraken-profile' if profile else 'authored',
            'venue': 'Kraken' if live else 'AUTHORED', 'feed_type': 'L2_AGGREGATE' if live or profile else 'L3_AUTHORED',
            'price_scale': '100', 'quantity_scale': '100000000' if profile else '1',
            'book': {'bids': book['bids'], 'asks': book['asks']}, 'revision': book['revision'],
            'metrics': metrics, 'position': self.position if not live else 0, 'event_count': len(self.source_events) if not live else 0,
            'playing': self.playing, 'speed': self.speed,
            'source_timestamp_ns': None,
            'replay_time_ns': str((self.position - 1) * 50_000_000) if not live and not simulation else None,
            'received_at_ns': None,
            'feed': {'state': 'ERROR' if live else 'PAUSED' if not self.playing else 'REPLAYING',
                     'reason': 'Blocked: provider documentation, terms and connectivity unverified; no live data received.' if live else
                               'Independently authored provider-shaped L2 snapshot; current provider protocol is unverified.' if profile else 'Independently authored complete empty starting state; not historical observations.',
                     'real_time': False, 'sequence_complete': not live and not profile, 'capture_complete': not live, 'stale': live, 'gaps': 0},
            'provenance': {'category': origin, 'dataset': None if live else self.dataset,
                           'fixture_sha256': None if live else profile_sha if profile else FIXTURE_SHA256, 'generator_seed': None if live else '0',
                           'clock': None if live else 'simulation:authored-logical-clock', 'complete_initialization': not live and not profile, 'initialization_scope': 'authored subscribed L2 only' if profile else 'authored order-level empty boundary',
                           'recording_enabled': False, 'permission': 'unverified' if live else 'independently-authored'},
            'capabilities': {'itch_checkpoint_available':self._itch_selection is not None,'itch_completion_available':self._itch_completion is not None,'live': False, 'native_replay': True, 'aggregate_l2': hasattr(gig._native, 'AggregateDepth'),
                             'simulation': True, 'twap': True, 'vwap': True, 'pov': True, 'tca': True,
                             'recording': False, 'observed_lobster': False, 'observed_itch': False},
            'engine': {'native': True, **gig.native_build_info()},
            'diagnostics': {'connected_clients': self.clients, 'queue_capacity': 1, 'queue_occupancy': 0,
                            'stream_timeouts': self.stream_timeouts, 'rejected_requests': self.rejected,
                            'native_status': aggregate if profile else self.replay.status() if not recorded and self.replay is not None else None, 'uptime_seconds': round(time.monotonic() - self.started, 3)},
            'notifications': list(self.notifications), 'simulation': deepcopy(self.last_simulation) if simulation else None,
        }

        if self._itch_partial is not None:result['capabilities']['itch_partial_available']=True
        if hasattr(gig._native,'lobster_reference_pairs'):result['capabilities']['lobster_reference_available']=True
        if recorded:
            result.update(self.recorded_session.view(self.position,self.playing,self.speed))
            result['diagnostics']['native_status']={'recorded_native_prefix_cache':True,'prefixes':len(self.recorded_session.frames),'encoded_bytes':self.recorded_session.cache_bytes}
        if live and self.live_feed is not None:
            view=self.live_feed.view()
            exchange_status=view['feed'].get('exchange_status_receipt')
            if exchange_status and exchange_status['origin']!='LIVE_OBSERVED':
                view['feed'].pop('exchange_status_receipt')
            # Fixture-injected transports cannot be displayed as live observations.
            if view['origin']=='HISTORICAL_SYNTHETIC':
                view['origin']='UNAVAILABLE';view['book']={'bids':[],'asks':[]}
                view['metrics']={k:None for k in metrics};view['provenance']['category']='UNAVAILABLE'
                view['flow']={'trades':[],'classification':'UNAVAILABLE'}
                view['research']={'status':'UNAVAILABLE','reason':'fixture_transport_not_live'}
                view['native_core_status']={'scope':'fixture_transport_not_live','published':False}
            core=view.pop('native_core_status',{'scope':'unavailable','published':False})
            result.update(view)
            result['diagnostics']['native_status']=core
        from .concentration import calculate
        result['research_metrics']={'concentration':calculate(result)}
        return result

    def simulation(self, algorithm, quantity='100', slices=5, side='buy', available_liquidity=None, volume_profile=None, fee_ticks_per_lot=None):
        if self.mode != 'SIMULATION':
            raise ControlError('MODE_RESTRICTION', 'simulation requires Simulation mode')
        if algorithm not in ('TWAP', 'VWAP', 'POV'):
            raise ControlError('INVALID_ALGORITHM', 'algorithm must be TWAP, VWAP or POV')
        if type(side) is not str or side not in ('buy', 'sell'):
            raise ControlError('INVALID_SIMULATION_SIDE', 'side must be buy or sell')
        quantity = exact_quantity(quantity)
        if type(slices) is not int or not 1 <= slices <= 16 or slices > int(quantity):
            raise ControlError('INVALID_SLICES', 'slices must be between 1 and 16 and no greater than quantity')
        bounded_liquidity = available_liquidity is not None
        if bounded_liquidity:
            if available_liquidity != '0':
                available_liquidity = exact_quantity(available_liquidity)
            if int(available_liquidity) > int(quantity):
                raise ControlError('INVALID_SIMULATION_LIQUIDITY', 'available liquidity must not exceed target quantity')
        else:
            available_liquidity = quantity
        custom_volume=_simulation_volumes(volume_profile,algorithm,slices) if volume_profile is not None else None
        fee=exact_simulation_fee(fee_ticks_per_lot) if fee_ticks_per_lot is not None else {'numerator':'0','denominator':'1'}
        config = plan_config(quantity, slices)
        is_sell = side == 'sell'
        if is_sell:
            config.update(side='1', limit='9897', assumptions_id='authored-sell-limit-liquidity-v1')
        if algorithm == 'TWAP':
            schedule = gig.twap(config)
        elif algorithm == 'VWAP':
            weights=custom_volume['weights'] if custom_volume is not None else [str(i + 1) for i in range(slices)]
            profile_id='terminal-user-authored-vwap-v1' if custom_volume is not None else 'authored-volume-profile-v1'
            schedule = gig.vwap(config,weights,profile_id,'0')
        else:
            # These are authored causal volume observations, not observed market volume.
            amounts=custom_volume['lots_per_slice'] if custom_volume is not None else [str(int(quantity)*10)]*slices
            profile_id='terminal-user-authored-pov-v1' if custom_volume is not None else 'authored-volume-v1'
            observations=[{'available_at':str(i*1_000_000_000//slices),'lots':lots,
                           'source_artifact':profile_id,'ordinal':str(i+1)}
                          for i,lots in enumerate(amounts) if custom_volume is None or lots!='0']
            participation=(custom_volume['numerator'],custom_volume['denominator']) if custom_volume is not None else ('1','10')
            schedule=gig.pov(config,observations,*participation)
        liquidity = [{'id': '1', 'side': '0' if is_sell else '1',
                      'limit': '9899' if is_sell else '9903', 'quantity': available_liquidity,
                      'tif': '0', 'post_only': False}] if available_liquidity != '0' else []
        # An authored adverse move gives the unfilled component a deterministic mark.
        terminal_price = (9897 if is_sell else 9905) if bounded_liquidity else 9901
        run = gig.simulate_plan(schedule, sim_config(), liquidity, '1000000005')
        simulation = run.simulation.to_dict()
        plan = run.plan.to_dict()
        children = {child['order']['id']: child for child in plan['data']['children']}
        cost_fills = []
        for fill in simulation['data']['state']['exchange_fills']:
            child = children[fill['taker']]
            decision_time = child['decision_time']
            cost_fills.append({'fill': fill, 'child': fill['taker'], 'decision_time': decision_time,
                               'decision_benchmark': benchmark(9901, decision_time),
                               'fee_ticks_per_lot': fee})
        costs = gig.transaction_costs({'run_id': 'terminal-tca-v1', 'simulation_run_id': 'terminal-simulation-v1',
            'rules': rules(), 'side': config['side'], 'target': quantity, 'arrival': benchmark(9901),
            'terminal': benchmark(terminal_price, '1000000005'), 'as_of': '1000000005'}, cost_fills).to_dict()
        result = {'schema_version': '1', 'origin': 'SIMULATED', 'algorithm': algorithm,
                  'plan': plan, 'simulation': simulation, 'costs': costs,
                  'provenance': {'category': 'SIMULATED', 'scenario': 'authored-fixed-liquidity-v1',
                    'seed': '1729', 'provider': 'authored', 'benchmark': 'authored-benchmark-v1',
                    'assumptions': 'No observed market data; zero fees; fixed supplied liquidity; execution-report delay 5 logical ns.'}}
        if is_sell:
            result['provenance']['scenario'] = 'authored-fixed-sell-liquidity-v1'
        if bounded_liquidity:
            result['provenance'].update(
                scenario='authored-bounded-liquidity-v1',
                available_liquidity_lots=available_liquidity,
                terminal_midpoint_ticks=str(terminal_price),
                assumptions='Authored available lots and adverse terminal mark; zero fees; execution-report delay 5 logical ns.')
        if custom_volume is not None:
            result['provenance']['authored_volume_profile']=custom_volume
        if fee_ticks_per_lot is not None:
            result['provenance'].update(authored_fee_ticks_per_lot=fee,authored_fee_input=fee_ticks_per_lot,
                assumptions=result['provenance']['assumptions'].replace('zero fees','supplied fee or rebate on filled lots'))
        canonical = json.dumps(result, sort_keys=True, separators=(',', ':'))
        result['sha256'] = hashlib.sha256(canonical.encode()).hexdigest()
        self.last_simulation = result
        return deepcopy(result)

    @staticmethod
    def catalog():
        return {'schema_version': '1', 'datasets': [
            {'id': 'terminal-authored-v2', 'origin': 'HISTORICAL_SYNTHETIC', 'instrument': 'SYNTH-USD',
             'status': 'AVAILABLE', 'records': len(EVENTS), 'sha256': FIXTURE_SHA256,
             'initialization': 'authored complete empty state', 'format': 'gig.event/1.0'},
            {'id':'kraken-authored-profile-v1','origin':'HISTORICAL_SYNTHETIC','status':'AVAILABLE','format':'provisional provider-shaped L2;not observed','records':5},
            {'id':'lobster-authored-reference-v1','origin':'HISTORICAL_SYNTHETIC',
             'status':'AVAILABLE' if hasattr(gig._native,'lobster_reference_pairs') else 'NATIVE_CAPABILITY_UNAVAILABLE',
             'format':'Paired authored LOBSTER L2 reference rows','records':4},
            {'id': 'lobster-authored-fixtures', 'origin': 'HISTORICAL_SYNTHETIC', 'status': 'CLI_AVAILABLE',
             'format': 'LOBSTER 6/20-column authored CSV', 'reason': 'Validated offline adapter; not loaded into browser replay.'},
            {'id':'itch-checkpoint-v1','origin':'HISTORICAL_SYNTHETIC','status':'EXPLICIT_PRIVATE_CONFIGURATION','format':'gig.itch.product_session/1','reason':'Owner-pinned authored full ITCH checkpoints;no browser file paths,provider activation or raw upload.'},
            {'id':'itch-completed-v1','origin':'HISTORICAL_SYNTHETIC','status':'EXPLICIT_PRIVATE_CONFIGURATION','format':'GIGSCAP1','reason':'Independently pinned authored ITCH source at its read-only terminal boundary.'},
            {'id': 'itch-authored-fixtures', 'origin': 'HISTORICAL_SYNTHETIC', 'status': 'CLI_AVAILABLE',
             'format': 'BinaryFile/ITCH5.0', 'reason': 'Validated offline decoder/reconstruction;durable authored sessions supported;general raw browser import unavailable.'},
            {'id': 'lobster-aapl-private', 'origin': 'HISTORICAL_OBSERVED', 'status': 'BLOCKED_PERMISSION',
             'reason': 'Third-party cloud processing not authorized; no file is opened.'},
            {'id': 'nasdaq-itch-private', 'origin': 'HISTORICAL_OBSERVED', 'status': 'BLOCKED_ACQUISITION',
             'reason': 'Separate bounded resource/acquisition authorization required.'}],
            'providers': [{'id': 'kraken', 'instrument': 'BTC/USD', 'capabilities': ['L2_AGGREGATE', 'TRADES'],
                           'status': 'BLOCKED_UNVERIFIED', 'live_connected': False,
                           'reason': 'Official docs/legal access blocked by environment proxy; no live transport enabled.'}],
            'recording': {'enabled': False, 'observed_permission': False}}
