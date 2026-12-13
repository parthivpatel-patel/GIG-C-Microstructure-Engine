"""Local-first versioned API, one native owner, bounded latest-state WebSocket output."""
import asyncio
from contextlib import asynccontextmanager, suppress
import json
import os
import re
import ipaddress
from pathlib import Path
import time
from httpx import HTTPError
from urllib.parse import urlsplit

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.websockets import WebSocket, WebSocketDisconnect
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.routing import WebSocketRoute
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .engine import ControlError, NativeSession
from .config import launch_settings
from .connection import observation, origin_value
from .stream_tickets import StreamTickets, authorize_socket, PROTOCOL
from .market_events import MarketEvents
from .analysis import AnalysisGate
from .request_proofs import RequestProofs, bootstrap_context, authorize_mutation
import gig_microstructure as gig

MAX_BODY = 4096
SEC_BODY_LIMITS = {'/api/v2/sec-filings/acquire': 24*1024,
                   '/api/v2/sec-filings/analyze': 16*1024}
MAX_CLIENTS = 8
SEND_TIMEOUT = 2.0
ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / 'terminal' / 'web' / 'dist'
DEFAULT_ORIGINS = ('http://127.0.0.1:5173', 'http://localhost:5173',
                   'http://127.0.0.1:8787', 'http://localhost:8787')


def origins_from_environment():
    # Resolve here too: uvicorn terminal.server.app:app does not run __main__.
    _, configured, _ = launch_settings(os.environ)
    origins = tuple(x.strip() for x in (configured if configured is not None else ','.join(DEFAULT_ORIGINS)).split(',') if x.strip())
    if not origins or len(origins) > 8:
        raise RuntimeError('configure one to eight explicit GIG_TERMINAL_ALLOWED_ORIGINS')
    for origin in origins:
        u = urlsplit(origin)
        if any(ord(c) < 33 or ord(c) > 126 for c in origin):
            raise RuntimeError('origin must contain printable ASCII without whitespace')
        try:
            port = u.port
        except ValueError:
            raise RuntimeError('invalid origin port') from None
        if port is not None and not 1 <= port <= 65535:
            raise RuntimeError('invalid origin port')
        if u.scheme not in ('http', 'https') or not u.hostname or u.username or u.password or u.path or u.query or u.fragment or '*' in origin:
            raise RuntimeError('origins must be exact http(s) origins, without wildcard/credentials/path')
        host = u.hostname
        if not re.fullmatch(r'[A-Za-z0-9.-]+', host):
            try: ipaddress.ip_address(host)
            except ValueError: raise RuntimeError('invalid origin hostname') from None
    return origins


def content_security_policy(origins):
    # Explicit WS equivalents avoid browser differences in connect-src 'self'.
    connections = ["'self'"]
    for origin in origins:
        u = urlsplit(origin)
        connections.extend((origin, ('wss' if u.scheme == 'https' else 'ws') + '://' + u.netloc))
    return ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src " + ' '.join(dict.fromkeys(connections)) +
            "; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")


def error(code, message, status=400):
    return JSONResponse({'schema_version': '1', 'error': {'code': code, 'message': message}}, status_code=status)


def body_limit(request):
    return SEC_BODY_LIMITS.get(request.url.path,MAX_BODY)


async def bounded_json(request):
    if request.headers.get('content-type', '').split(';')[0] != 'application/json':
        raise ControlError('CONTENT_TYPE', 'application/json required')
    data = bytearray()
    limit=body_limit(request)
    try:
        async with asyncio.timeout(5):
            async for chunk in request.stream():
                if len(data) + len(chunk) > limit:
                    raise ControlError('BODY_LIMIT', f'request exceeds {limit} bytes')
                data.extend(chunk)
    except asyncio.TimeoutError:
        raise ControlError('BODY_TIMEOUT', 'request body deadline exceeded') from None
    from terminal.verification.artifacts import decode,EvidenceError
    try:
        return decode(data,numeric_policy='exact-integer') if request.url.path in SEC_BODY_LIMITS else decode(data)
    except EvidenceError as exc:
        message='JSON object required' if exc.code=='expected_json_object' else 'invalid JSON document'
        raise ControlError('INVALID_JSON',message)from None


def json_endpoint(function):
    # Uniform exact JSON transport; bodies remain hand-validated and bounded.
    async def endpoint(request):
        result = await function(request)
        return result if isinstance(result, Response) else JSONResponse(result)
    return endpoint


def create_app(stock_workspace=None, *, paper_workspace=None, historical_client=None, paper_provider=None):
    from terminal.verification.deployment import release_receipt
    application_release = release_receipt(ROOT)
    origins = origins_from_environment()
    _, _, expected_codespaces_origin = launch_settings(os.environ)
    connections = {'last_mutation': None, 'last_websocket': None, 'last_browser_bootstrap': None, 'last_authenticated_websocket': None, 'last_request_proof_bootstrap': None}
    stream_tickets = StreamTickets()
    request_proofs = RequestProofs()
    from terminal.itch_product import select_product_session
    native = select_product_session(os.environ)
    from terminal.providers.supervisor import FeedSupervisor
    feed = FeedSupervisor()
    native.live_feed = feed
    from terminal.stocks.live import LiveIEX
    stock_live_lock=asyncio.Lock()
    lock = asyncio.Lock()
    work_lock = asyncio.Lock()
    analysis = AnalysisGate()
    l2_directory=Path(os.environ.get('GIG_TERMINAL_L2_RECORDINGS',str(ROOT/'terminal'/'recordings'/'l2')))
    def observed_processing_scope():
        from terminal.providers.supervisor import configured_permission
        from terminal.providers.kraken import ProviderError
        try:
            permission=configured_permission(os.environ)
            permission.require_live()
            return permission.evidence_reference
        except ProviderError:return None
    def observed_processing_allowed():
        return observed_processing_scope() is not None
    # Aggregate operation rate bound, including all connected browser clients.
    last_actions = []

    async def replay_loop():
        while True:
            await asyncio.sleep(0.1)
            async with lock:
                native.tick()

    async def retention_loop():
        from terminal.l2_playback import prune_expired
        while True:
            # Expiry is enforced on every read;the bounded cleanup sweep need not
            # race the first operator mutation during application startup.
            await asyncio.sleep(60)
            historical.prune()
            if not work_lock.locked():
                async with work_lock:
                    try:
                        if stock_live.store:await asyncio.to_thread(stock_live.store.prune)
                        active=feed.capture.writer.stage if feed.capture and not feed.capture.task.done() else None
                        await asyncio.to_thread(prune_expired,l2_directory,active_stage=active)
                    except (ValueError,OSError):
                        native.notifications.append({'code':'RETENTION_CLEANUP_FAILED','message':'Bounded recording retention cleanup refused; inspect private storage locally.'})

    @asynccontextmanager
    async def lifespan(app):
        worker = asyncio.create_task(replay_loop())
        retention = asyncio.create_task(retention_loop())
        directory_worker=asyncio.create_task(stocks.directory.run())
        assets_worker=asyncio.create_task(stocks.asset_reference.run())
        try:
            yield
        finally:
            await analysis.close()
            assets_worker.cancel()
            with suppress(asyncio.CancelledError):await assets_worker
            directory_worker.cancel()
            with suppress(asyncio.CancelledError):await directory_worker
            market_events.closed=True
            await stock_live.close()
            await stocks.close()
            await feed.close()
            retention.cancel()
            with suppress(asyncio.CancelledError):await retention
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker

    app = Starlette(lifespan=lifespan)
    app.state.native = native
    app.state.analysis = analysis
    from terminal.stocks.service import StockWorkspace
    stocks=StockWorkspace() if stock_workspace is None else stock_workspace
    stock_live=LiveIEX(stocks)
    app.state.stocks=stocks
    app.state.stock_live=stock_live
    from terminal.paper.workspace import PaperWorkspace
    paper = PaperWorkspace(ROOT / '.gig-paper-demo') if paper_workspace is None else paper_workspace
    app.state.paper = paper
    from terminal.stocks.historical_v2 import HistoricalClient,HistoricalPermission,validate_plan as history_plan
    from terminal.alpaca_wire import HTTPWire,WireError
    from terminal.stocks.auth import credentials
    history_permission=HistoricalPermission.configured(stocks.environment)
    # No credential callback is evaluated at construction. Only explicit future
    # historical permission can select the HTTP transport;no startup acquisition.
    history_transport=None
    def require_history_transport():
        current=HistoricalPermission.configured(stocks.environment)
        if current!=history_permission:raise WireError('history_source_configuration_changed')
        current.require('iex' if 'iex' in current.feeds else 'sip')
    try:
        require_history_transport()
        history_transport=HTTPWire(require_history_transport,lambda:stocks.permission('alpaca'),history_plan)
    except ValueError:pass
    historical=historical_client or HistoricalClient(history_transport,permission=history_permission,identity=stocks.market_identity,schedule=stock_live.schedule,
        permission_source=lambda:HistoricalPermission.configured(stocks.environment),grant_source=lambda:stocks._market_grant('alpaca'))
    app.state.historical=historical
    from terminal.paper.provider_workspace import PaperProviderWorkspace
    def current_paper_reference(symbol):
        # Reading an already accepted quote does not enable or open a market feed.
        stocks.permission('alpaca');view=stock_live.view()
        row=next((r for r in view['observations'] if r['symbol']==symbol and r['kind']=='quote' and r['state']=='LIVE' and r['origin']=='OBSERVED_OFFICIAL_RESPONSE'),None)
        from terminal.paper.alpaca import exact_money
        from terminal.stocks.historical_v2 import ns
        import math
        # A recently received but old/crossed/wrong-feed observation is not a
        # fresh execution reference. Source and receipt clocks remain distinct.
        if not row or view.get('phase')!='SUBSCRIBED' or view.get('readiness',{}).get('ready')is not True or row.get('provider')!='alpaca' or row.get('feed')!='iex':raise ValueError('paper_fresh_authorized_iex_reference_required')
        age=row.get('receive_age_seconds');source_ns=ns(row.get('timestamp'));now_ns=time.time_ns()
        if type(age)not in(int,float) or not math.isfinite(age) or not 0<=age<=5 or str(source_ns)!=row.get('source_timestamp_ns') or not 0<=now_ns-source_ns<=5*10**9:raise ValueError('paper_source_and_receive_freshness_required')
        bid,ask=exact_money(row['data']['bid'],True),exact_money(row['data']['ask'],True)
        if bid>ask:raise ValueError('paper_ordered_best_quote_required')
        return {'symbol':symbol,'price_cents':ask,'at_ms':min(source_ns,now_ns-int(age*10**9))//10**6,'feed':'iex','origin':row['origin']}
    provider_paper=paper_provider or PaperProviderWorkspace(ROOT/'.gig-paper-provider',environment={k:v for k,v in os.environ.items() if k.startswith('GIG_PAPER_')},credential_headers=lambda:credentials(stocks.environment),reference=current_paper_reference)
    app.state.paper_provider=provider_paper

    market_events=MarketEvents(stock_live)
    app.state.market_events=market_events
    allowed_hosts = sorted({'127.0.0.1', 'localhost', '[::1]'} | {urlsplit(x).hostname for x in origins})
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    app.add_middleware(CORSMiddleware, allow_origins=list(origins), allow_methods=['GET', 'POST'],
                       allow_headers=['Content-Type'], allow_credentials=False)

    async def boundary(request, call_next):
        if request.method == 'POST':
            authorized_origin, decision = authorize_mutation(request.headers,request.url.path,origins,expected_codespaces_origin,request_proofs)
            connections['last_mutation'] = {**observation(request), 'decision':'allowed' if authorized_origin else 'rejected_origin',
                'authorization':decision,'authorized_browser_origin':authorized_origin,
                'failure_condition':None if authorized_origin else decision}
            if authorized_origin is None:
                native.rejected += 1
                return error('ORIGIN_DENIED', 'exact configured Origin or valid endpoint-bound same-origin proof required', 403)
            request.state.authorized_browser_origin = authorized_origin
        if request.method == 'POST':
            length=request.headers.getlist('content-length')
            if len(length)>1 or length and not re.fullmatch('[0-9]{1,10}',length[0]):
                return error('BODY_LIMIT', 'invalid content length', 413)
            limit=body_limit(request)
            if length and int(length[0])>limit:
                return error('BODY_LIMIT', f'request exceeds {limit} bytes', 413)
            now = time.monotonic()
            last_actions[:] = [x for x in last_actions if now - x < 1.0]
            if len(last_actions) >= 30:
                native.rejected += 1
                return error('RATE_LIMIT', 'maximum 30 mutations/second across session', 429)
            last_actions.append(now)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Content-Security-Policy'] = content_security_policy(origins)
        return response

    async def control_error(request, exc):
        native.rejected += 1
        return error(exc.code, str(exc), 413 if exc.code == 'BODY_LIMIT' else 400)

    async def native_error(request, exc):
        native.rejected += 1
        return error('NATIVE_REJECTION', f'{exc.code_name}: {exc.field}', 422)

    app.add_middleware(BaseHTTPMiddleware, dispatch=boundary)
    app.add_exception_handler(ControlError, control_error)
    app.add_exception_handler(gig.EngineError, native_error)

    def route(path, methods):
        def register(function):
            app.add_route(path, function, methods=methods)
            return function
        return register

    def websocket_route(path):
        def register(function):
            app.router.routes.append(WebSocketRoute(path, endpoint=function))
            return function
        return register

    @route('/api/v1/health', methods=['GET'])
    @json_endpoint
    async def health(request):
        healthy=bool(feed.adapter and feed.adapter.status(feed.clock())['state'] in ('LIVE','CANDIDATE_READY'))
        connected=feed.state=='LIVE_VERIFIED' and healthy
        recording=bool(feed.capture and feed.capture.state in ('RECORDING','FINALIZING'))
        task_active=feed.task is not None and not feed.task.done()
        observed_replay=bool(native.recorded_session and native.recorded_session.manifest['origin']=='LIVE_OBSERVED')
        from terminal.stocks.sec_config import enabled as sec_enabled
        safe=(os.environ.get('GIG_LIVE_ENABLED')!='1' and os.environ.get('GIG_COINBASE_ENABLED')!='1' and not sec_enabled(os.environ.get('GIG_SEC_ENABLED')) and os.environ.get('GIG_ALPACA_ENABLED')!='1' and not (stocks.origin=='OBSERVED_OFFICIAL_RESPONSE' and (stocks.cache or sec_enabled(stocks.environment.get('GIG_SEC_ENABLED')) or stocks.environment.get('GIG_ALPACA_ENABLED')=='1')) and not task_active and not recording and not observed_replay)
        safe=safe and type(historical.transport)is not HTTPWire and not provider_paper.readiness()['network_transport_active']
        return {'schema_version': '1', 'status': 'ok', 'native': True, 'engine': gig.native_build_info(),
                'live_connected':connected,'recording_enabled':recording,'maximum_clients':MAX_CLIENTS,'fixture_tests_safe':safe,
                'analytical_resources':analysis.status(),'browser_push_resources':market_events.status(),
                'application_release':application_release}

    @route('/api/v1/state', methods=['GET'])
    @json_endpoint
    async def state(request):
        async with lock:
            return native.state()

    @route('/api/v1/research/native-quote-flow',methods=['POST'])
    @json_endpoint
    async def native_quote_flow(request):
        from .engine import authored_quote_flow
        data=await bounded_json(request)
        options=('source_references','quote_coverage')
        if (not {'position'}<=data.keys()<={'position',*options} or type(data['position'])is not int
                or any(type(data.get(key,False))is not bool for key in options)):
            return error('NATIVE_FLOW_POSITION','Select an admitted authored replay position',422)
        async with lock:
            if (native.mode!='HISTORICAL_REPLAY' or native.dataset!='terminal-authored-v2' or
                data['position']>native.position):
                return error('NATIVE_FLOW_SOURCE','Current authored native replay source required',409)
        try:
            report=await analysis.run(authored_quote_flow,data['position'],*(data.get(key,False) for key in options))
            async with lock:
                if (native.mode!='HISTORICAL_REPLAY' or native.dataset!='terminal-authored-v2'
                        or data['position']>native.position):
                    return error('NATIVE_FLOW_SOURCE','Authored replay selection changed during analysis',409)
            return report
        except ControlError as exc:return error(exc.code,str(exc),422)
        except gig.EngineError:return error('NATIVE_FLOW_SOURCE','Native quote source or arithmetic unavailable',422)
        except ValueError:return error('NATIVE_FLOW_BUSY','Native analytics worker unavailable',409)

    @route('/api/v1/research/itch-executions', methods=['POST'])
    @json_endpoint
    async def itch_executions(request):
        data=await bounded_json(request)
        if (set(data)!={'capture','generation','position','book_index','before_record'} or
            type(data['capture']) is not str or not re.fullmatch('[!-~]{1,128}',data['capture']) or
            type(data['generation']) is not str or not re.fullmatch('0|[1-9][0-9]{0,19}',data['generation']) or
            type(data['book_index']) is not int or data['book_index'] not in (0,1) or
            any(type(data[key]) is not int for key in ('position','before_record')) or
            not 1<=data['before_record']<=data['position']<=100000):
            return error('ITCH_EXECUTION_SCOPE','Exact authored replay and source boundary required',422)
        async with lock:
            product=native.itch_session
            if (native.mode!='HISTORICAL_REPLAY' or native.playing or product is None or
                product.position!=data['position'] or product.selected_book!=data['book_index']):
                return error('ITCH_EXECUTION_SCOPE','Pause on the selected authored source and book',409)
            status=product._view_status()
            if (status['capture'],status['generation'])!=(data['capture'],data['generation']):
                return error('ITCH_EXECUTION_SCOPE','The selected source boundary changed',409)
            try:
                window=product.owner.recent_executions(product.selected_book,before_record=data['before_record'])
            except (ValueError,gig.EngineError):
                return error('ITCH_EXECUTIONS_UNAVAILABLE','Bounded original execution receipts unavailable',422)
            return {'schema':'gig.itch.execution_page.v1','origin':'HISTORICAL_SYNTHETIC',
                    'capture':status['capture'],'generation':status['generation'],
                    'book_index':product.selected_book,'complete_tape':False,**window}

    @route('/api/v2/research/concentration', methods=['GET'])
    @json_endpoint
    async def research_concentration(request):
        from .concentration import calculate
        try:
            if set(request.query_params)-{'side','depth'} or len(request.query_params.multi_items())!=len(request.query_params):
                raise ValueError('concentration_query')
            return calculate(native.state(),request.query_params.get('side','both'),int(request.query_params.get('depth','10')))
        except (ValueError,TypeError):
            return error('CONCENTRATION_INPUT','invalid bounded research selection',400)

    @route('/api/v1/schema', methods=['GET'])
    @json_endpoint
    async def schema(request):
        return json.loads((Path(__file__).resolve().parents[1] / 'contracts/state.schema.json').read_text())

    @route('/api/v1/connection', methods=['GET'])
    @json_endpoint
    async def connection_status(request):
        return {
            'schema_version': '1',
            'policy_version': 'codespaces-request-proof-v4',
            'expected_codespaces_origin': expected_codespaces_origin,
            'configured_origins': list(origins),
            'request': observation(request),
            'last_mutation': connections['last_mutation'],
            'last_websocket': connections['last_websocket'],
            'last_browser_bootstrap': connections['last_browser_bootstrap'],
            'last_request_proof_bootstrap': connections['last_request_proof_bootstrap'],
            'last_authenticated_websocket': connections['last_authenticated_websocket'],
            'connected_clients': native.clients,
            'maximum_clients': MAX_CLIENTS,
            'authority': 'Exact Origin or endpoint-bound same-origin proof;forwarded headers never grant authority',
            'privacy': 'Bounded connection/browser context and public attempt ID;no cookies,tickets,client IP or arbitrary headers',
        }

    @route('/api/v1/request-proof', methods=['GET'])
    @json_endpoint
    async def request_proof(request):
        context, decision = bootstrap_context(request.headers,origins,expected_codespaces_origin)
        connections['last_request_proof_bootstrap'] = {**observation(request),
            'reported_browser_origin':origin_value(request.headers.get('x-gig-browser-origin')),
            'browser_origin':context['origin'] if context else None,
            'target':context['target'] if context else None,'decision':decision,
            'fetch_site':request.headers.get('sec-fetch-site') if request.headers.get('sec-fetch-site') in ('same-origin','same-site','cross-site','none') else None}
        if context is None:return error('BOOTSTRAP_DENIED','same-origin non-simple read context required',403)
        try: proof = request_proofs.issue(context['origin'],context['target'])
        except ValueError:return error('BOOTSTRAP_BUSY','bounded request proof capacity reached',429)
        return JSONResponse({'schema_version':'1','proof':proof,'expires_in_seconds':30},
            headers={'Cache-Control':'no-store','Cross-Origin-Resource-Policy':'same-origin','X-Content-Type-Options':'nosniff'})

    @route('/api/v1/stream-ticket', methods=['POST'])
    @json_endpoint
    async def stream_ticket(request):
        # Boundary proves exact Origin or a one-use endpoint-scoped read capability.
        data = await bounded_json(request)
        origin = request.state.authorized_browser_origin
        expected_url = ('wss' if origin.startswith('https:') else 'ws') + origin[origin.index(':'):] + '/api/v1/stream'
        connections['last_browser_bootstrap'] = {**observation(request),
            'browser_origin': origin_value(data.get('browser_origin')) if type(data.get('browser_origin')) is str else '<invalid>',
            'websocket_url': expected_url if data.get('websocket_url') == expected_url else '<mismatch>',
            'authorized_browser_origin':origin,
            'attempt_id': data.get('attempt_id') if type(data.get('attempt_id')) is str and re.fullmatch(r'[a-f0-9-]{36}',data['attempt_id']) else '<invalid>',
            'decision':'rejected_context'}
        if (set(data) != {'browser_origin','websocket_url','attempt_id'}
                or data['browser_origin'] != origin or data['websocket_url'] != expected_url
                or type(data['attempt_id']) is not str
                or not re.fullmatch(r'[a-f0-9-]{36}',data['attempt_id'])):
            raise ControlError('INVALID_STREAM_BOOTSTRAP','browser context must match the exact configured HTTP Origin')
        try: ticket = stream_tickets.issue(origin,data['attempt_id'])
        except ValueError: return error('STREAM_BUSY','bounded stream proof capacity reached;retry after expiry',429)
        connections['last_browser_bootstrap'] = {**observation(request),
            'authorized_browser_origin':origin,'browser_origin':data['browser_origin'],'websocket_url':data['websocket_url'],
            'attempt_id':data['attempt_id'],'decision':'issued'}
        # Ticket is never logged/retained in diagnostics,URL,DOM or local storage.
        return {'schema_version':'1','ticket':ticket,'protocol':PROTOCOL,'expires_in_seconds':30}

    @route('/api/v1/catalog', methods=['GET'])
    @json_endpoint
    async def catalog(request):
        result=native.catalog()
        result['providers'].append({'id':'coinbase','instrument':'BTC/USD','capabilities':['L2_AGGREGATE','TRADES'],
            'status':'BLOCKED_UNVERIFIED','live_connected':False,'reason':'Current protocol and usage review required;separate provider gates;recording unsupported.'})
        for p in result['providers']:
            p.update(instruments=['BTC/USD','ETH/USD'],display_depth=10,**feed.catalog_state(p['id']))
        kraken=next(p for p in result['providers'] if p['id']=='kraken')
        result['recording']={'enabled':bool(kraken['live_connected'] and feed.capture and feed.capture.state=='RECORDING'),
            'observed_permission':bool(kraken['live_connected'] and feed.permission and feed.permission.recording_approved
                                       and feed.environment.get('GIG_LIVE_RECORDING_ENABLED')=='1')}
        return result

    @route('/api/v2/companies/{symbol}', methods=['GET'])
    @json_endpoint
    async def company_v2(request):
        from .backend_contract import company_contract
        try:return company_contract(stocks,request.path_params['symbol'])
        except ValueError:return error('COMPANY_V2_SYMBOL','unsupported or invalid company identity')

    @route('/api/v2/companies/{symbol}/ratio-history',methods=['GET'])
    @json_endpoint
    async def ratio_history(request):
        from terminal.stocks.ratio_history import reported_history
        if set(request.query_params)-{'period'}:return error('RATIO_HISTORY_QUERY','only bounded period accepted',422)
        try:
            view=stocks.view(request.path_params['symbol']);source=view['fundamentals'];normalized=source.get('financials',{'history':{},'as_of_filing_date':None})
            if analysis.busy:return error('RATIO_HISTORY_BUSY','one bounded analytical request at a time',429)
            history=await analysis.run(reported_history,normalized,request.query_params.get('period','annual'))
            return {**history,'instrument':view['instrument'],'data_origin':view['classification'],'observed_at':source.get('received_at'),'source_records':source.get('source_records',[])}
        except (ValueError,KeyError,TypeError,OverflowError):return error('RATIO_HISTORY_UNAVAILABLE','invalid query or accepted reported financial history unavailable',422)

    @route('/api/v1/stocks/dataset-analysis',methods=['POST'])
    @json_endpoint
    async def dataset_analysis(request):
        from terminal.stocks.datasets import analyze_revisions
        data=await bounded_json(request)
        if stocks.history_store is None:return error('DATASET_DISABLED','private history storage required',409)
        if set(data)!={'revisions','weights'}:return error('DATASET_QUERY','explicit revision aliases and weights required',422)
        if analysis.busy:return error('DATASET_ANALYSIS_BUSY','one bounded analytical request at a time',429)
        try:
            store=stocks.history_store
            result=await analysis.run(analyze_revisions,store,data['revisions'],data['weights'])
            if result['classification']=='HISTORICAL':store.require_observed()
            return result
        except (ValueError,KeyError,TypeError):return error('DATASET_INELIGIBLE','verified raw compatible revisions and20–64 exact matched intervals required',422)

    @route('/api/v1/stocks/garch-optimization',methods=['POST'])
    @json_endpoint
    async def garch_optimization(request):
        from terminal.stocks.advanced_models import optimize_garch
        data=await bounded_json(request)
        if set(data)!={'returns'}:return error('GARCH_QUERY','bounded ordered returns required',422)
        if analysis.busy:return error('MODELS_BUSY','one diagnostic fit at a time',429)
        try:
            return await analysis.run(optimize_garch,data['returns'])
        except (ValueError,TypeError,OverflowError):return error('GARCH_INVALID','invalid bounded returns',422)

    @route('/api/v2/companies/{symbol}/availability',methods=['GET'])
    @json_endpoint
    async def company_availability(request):
        if request.query_params:return error('COMPANY_AVAILABILITY_QUERY','no query parameters accepted',422)
        try:
            view=stocks.view(request.path_params['symbol']);source=view['fundamentals'];identity=view['instrument'];filings=source.get('filings',[]);facts=source.get('financials',{}).get('history',{});concepts=sorted(k for k,v in facts.items() if v)
            state='SOURCE_TEMPORARILY_UNAVAILABLE' if view['configuration']['sec']['last_error'] else 'IDENTITY_FOUND_CIK_UNVERIFIED' if identity['cik'] is None else 'CIK_PRESENT_FILINGS_UNAVAILABLE' if not filings else 'FILINGS_AVAILABLE_FACTS_UNAVAILABLE' if not concepts else 'SELECTED_REPORTED_FACTS_AVAILABLE'
            return {'schema':'gig.company.availability.v1','symbol':identity['symbol'],'state':state,'identity':identity,'financials':{'cached_filings':len(filings),'available_selected_concepts':concepts,'received_at':source.get('received_at'),'freshness':source.get('freshness'),'source_records':source.get('source_records',[]),'current_directory_reconciled':identity.get('identity_source')=='accepted_SEC_company_tickers_response' and identity.get('identity_source_record',{}).get('classification')=='OBSERVED_OFFICIAL_RESPONSE'},'market':{'prices_status':view['prices']['status'],'acquisition_authorized_by_configuration':view['capabilities']['iex_refresh'],'depth_authorized':False},'source_error_cache_preserved':bool(concepts),'limitations':['Listing discovery is independent of SEC coverage and feed entitlement','Selected reported concepts are not complete financial statements','CIK presence alone is not current official source reconciliation']}
        except ValueError:return error('COMPANY_IDENTITY_UNKNOWN','company not found in accepted identity sources',404)

    @route('/api/v2/securities',methods=['GET'])
    @json_endpoint
    async def securities(request):
        from terminal.stocks.discovery import search,DirectoryRevisionChanged
        q=request.query_params
        try:
            if set(q)-{'q','offset','limit','exchange','security_type','listing_status','revision'} or len(q.multi_items())!=len(q):
                raise ValueError('directory_query')
            offset=q.get('offset','0');limit=q.get('limit','20');revision=q.get('revision')
            if (not re.fullmatch(r'[0-9]{1,6}',offset) or not re.fullmatch(r'[0-9]{1,3}',limit)
                    or revision is not None and not re.fullmatch('[a-f0-9]{64}',revision)):
                raise ValueError('directory_query')
            filters={k:q[k] for k in ('exchange','security_type','listing_status') if k in q}
            return search(stocks,q.get('q',''),int(offset),int(limit),filters,expected_revision=revision)
        except DirectoryRevisionChanged:
            return error('DIRECTORY_REVISION_CHANGED','Listing sources changed; restart from the first results page',409)
        except ValueError:return error('DIRECTORY_QUERY','bounded ticker/name prefix,offset and limit required',422)

    @route('/api/v2/securities/status',methods=['GET'])
    @json_endpoint
    async def securities_status(request):return stocks.directory.view()

    @route('/api/v1/stocks/assets-refresh',methods=['POST'])
    @json_endpoint
    async def assets_refresh(request):
        if await bounded_json(request)!={}:return error('ASSET_REFERENCE_QUERY','empty object required',422)
        try:return await stocks.asset_reference.refresh()
        except (ValueError,TimeoutError):return error('ASSET_REFERENCE_BLOCKED','approved account configuration,source access,cooldown and complete asset response required',422)

    @route('/api/v2/market/history/readiness',methods=['GET'])
    @json_endpoint
    async def historical_readiness(request):return historical.readiness()

    @route('/api/v2/market/history',methods=['POST'])
    @json_endpoint
    async def historical_acquire(request):
        from terminal.alpaca_wire import WireError
        value=await bounded_json(request)
        try:return await historical.acquire(value)
        except WireError as e:return error('HISTORICAL_REJECTED',e.code,422)
        except (ValueError,TypeError,KeyError,TimeoutError):return error('HISTORICAL_REJECTED','historical_schema_resource_or_deadline',422)

    @route('/api/v2/market/research',methods=['POST'])
    @json_endpoint
    async def historical_research(request):
        from terminal.stocks.historical_research import analyze,compare,export
        from terminal.alpaca_wire import WireError
        value=await bounded_json(request)
        if ('export' in value and type(value['export'])is not bool) or set(value)-{'revisions','window','gap_policy','max_gap_seconds','export'} or type(value.get('revisions'))is not list or not 1<=len(value['revisions'])<=4:return error('RESEARCH_QUERY','1to4accepted revisions and bounded parameters required',422)
        try:
            parameters={k:value[k]for k in ('window','gap_policy','max_gap_seconds')if k in value}
            if value.get('export') is True:
                if len(value['revisions'])!=1:raise WireError('historical_export_single_revision')
                return export(historical,value['revisions'][0],**parameters)
            cores=[historical.accepted(revision)for revision in value['revisions']]
            analyses=await analysis.run(lambda:[analyze(core,**parameters)for core in cores])
            return {'schema':'gig.historical.research.workflow.v1','analyses':analyses,'comparison':compare(analyses)if len(analyses)>1 else None}
        except (ValueError,TypeError,KeyError,OverflowError)as e:return error('RESEARCH_REJECTED',e.code if isinstance(e,WireError)else 'historical_research_invalid_or_unavailable',422)

    @route('/api/v2/market/history/cache',methods=['POST'])
    @json_endpoint
    async def historical_delete(request):
        value=await bounded_json(request)
        if set(value)-{'revision'}:return error('CACHE_QUERY','optional accepted revision only',422)
        try:return historical.delete(value.get('revision'))
        except ValueError:return error('CACHE_QUERY','invalid revision',422)

    @route('/api/v2/paper/status',methods=['GET'])
    @json_endpoint
    async def paper_provider_status(request):
        from terminal.paper.contracts import PaperError
        try:return provider_paper.status()
        except (ValueError,OSError):return error('PAPER_PROVIDER_UNAVAILABLE','state failed integrity checks',422)

    @route('/api/v2/paper/control',methods=['POST'])
    @json_endpoint
    async def paper_provider_control(request):
        from terminal.paper.contracts import PaperError
        value=await bounded_json(request)
        try:
            async with asyncio.timeout(30):return await provider_paper.action(value)
        except PaperError as e:return error('PAPER_PROVIDER_REJECTED',e.code,422)
        except (ValueError,OSError,MemoryError,TimeoutError):return error('PAPER_PROVIDER_UNAVAILABLE','reconcile_before_further_admission',422)

    @route('/api/v1/stocks/market-history',methods=['POST'])
    @json_endpoint
    async def market_history(request):
        from terminal.stocks.alpaca_history import acquire,failure_code
        data=await bounded_json(request)
        if set(data)-{'symbol','kind','start','end','timeframe','max_pages'} or not {'symbol','kind','start','end'}<=set(data):return error('MARKET_HISTORY_QUERY','symbol,kind and bounded calendar dates required;no URLs,keys or paid feed selection',422)
        try:return await acquire(stocks,data['symbol'],data['kind'],data['start'],data['end'],data.get('timeframe','1Day'),data.get('max_pages',4))
        except (ValueError,KeyError,TypeError,OverflowError,TimeoutError,HTTPError)as exc:return error('MARKET_HISTORY_REJECTED',failure_code(exc),422)

    @route('/api/v1/stocks/directory-refresh',methods=['POST'])
    @json_endpoint
    async def directory_refresh(request):
        if await bounded_json(request)!={}:return error('DIRECTORY_QUERY','empty object required',422)
        try:return await stocks.directory.refresh()
        except ValueError:return error('DIRECTORY_BLOCKED','source permission,interval and valid complete official files required',422)

    @route('/api/v1/stocks/market-search', methods=['GET'])
    @json_endpoint
    async def market_search(request):
        if set(request.query_params)-{'q'}:return error('CATALOG_QUERY','only bounded q accepted',422)
        try:return stocks.market_search(request.query_params.get('q',''))
        except ValueError:return error('CATALOG_QUERY','invalid bounded query',422)

    @route('/api/v1/stocks/events', methods=['POST'])
    async def stock_events(request):
        data=await bounded_json(request)
        if data not in ({},{'profile':'delta-v1'}):return error('MARKET_STREAM_QUERY','empty object or supported profile required',422)
        if not market_events.reserve():return error('MARKET_STREAM_CAPACITY','bounded stock-stream capacity reached',429)
        return market_events.response(data.get('profile'))

    @route('/api/v1/stocks/live-health', methods=['GET'])
    @json_endpoint
    async def stock_live_health(request):
        if request.query_params:return error('LIVE_QUERY','no query parameters accepted',422)
        return stock_live.health()

    @route('/api/v1/stocks/live', methods=['GET','POST'])
    @json_endpoint
    async def stock_live_control(request):
        if request.method=='GET':
            if request.query_params:return error('LIVE_QUERY','no query parameters accepted',422)
            result=stock_live.view();result['browser_push']=market_events.status();return result
        data=await bounded_json(request)
        try:
            async with stock_live_lock:
                if data=={'action':'stop'}:await stock_live.close()
                elif {'action','symbols'}<=set(data)<= {'action','symbols','channels'} and data['action']=='start':await stock_live.start(data['symbols'],data.get('channels'))
                else:raise ValueError('live_action')
            return stock_live.view()
        except (ValueError,TypeError):return error('ALPACA_LIVE_BLOCKED','explicit permissions,live enable and bounded known market identities required',422)

    @route('/api/v1/stocks/live-backfill', methods=['GET','POST'])
    @json_endpoint
    async def stock_live_backfill(request):
        from terminal.alpaca_wire import WireError
        from terminal.stocks.iex_backfill import backfill,gaps
        if request.method=='GET':
            if request.query_params:return error('IEX_BACKFILL_QUERY','no query parameters accepted',422)
            try:stock_live.require()
            except ValueError:return {'schema':'gig.iex.backfill_candidates.v1','gaps':[]}
            return {'schema':'gig.iex.backfill_candidates.v1','gaps':gaps(stock_live)}
        data=await bounded_json(request)
        if not {'gap_id'}<=set(data)<= {'gap_id','max_pages','after_revision'}:
            return error('IEX_BACKFILL_QUERY','retained gap identity and optional page limit required',422)
        try:return await backfill(stock_live,historical,data['gap_id'],data.get('max_pages',4),
                                  after_revision=data.get('after_revision'))
        except WireError as exc:return error('IEX_BACKFILL_REJECTED',exc.code,422)
        except (ValueError,TypeError,TimeoutError):return error('IEX_BACKFILL_REJECTED','iex_backfill_unavailable',422)

    @route('/api/v1/stocks/history-ingest', methods=['POST'])
    @json_endpoint
    async def history_ingest(request):
        from terminal.stocks.acquisition import ingest
        from terminal.stocks.service import AccessError
        data=await bounded_json(request)
        if set(data)-{'symbol','start','end','timeframe','max_pages'} or not {'symbol','start','end'}<=set(data):return error('HISTORY_INGEST_QUERY','bounded symbol,date interval,timeframe and pages required',422)
        try:
            async with asyncio.timeout(25):return await ingest(stocks,data['symbol'],data['start'],data['end'],data.get('timeframe','1Day'),data.get('max_pages',4))
        except TimeoutError:return error('HISTORY_INGEST_TIME_LIMIT','acquisition time budget reached;inspect revision list before retry because a final storage worker may have committed',503)
        except AccessError as exc:
            if str(exc)=='upstream_refresh_busy':return error('HISTORY_INGEST_BUSY','Company source loading is in progress;wait for completion before explicitly retrying',409)
            return error('HISTORY_INGEST_BLOCKED','configuration,entitlement,source integrity or interval budget rejected;no partial revision published',422)
        except (ValueError,KeyError,TypeError):return error('HISTORY_INGEST_BLOCKED','configuration,entitlement,source integrity or interval budget rejected;no partial revision published',422)
        except Exception:return error('HISTORY_INGEST_UNAVAILABLE','bounded upstream acquisition failed;prior revisions preserved',503)

    @route('/api/v1/stocks/history-store', methods=['GET','POST'])
    @json_endpoint
    async def history_store(request):
        store=stocks.history_store
        if store is None:return error('HISTORY_STORAGE_DISABLED','owner-private storage is not configured',422)
        try:
            if request.method=='GET':
                if set(request.query_params)-{'revision'}:raise ValueError('history_query')
                revision=request.query_params.get('revision')
                if revision:
                    snapshot=await asyncio.to_thread(store.read,revision)
                    if snapshot['source']['origin']!='HISTORICAL_SYNTHETIC':store.require_observed()
                    from terminal.stocks.risk import analyze
                    from terminal.stocks.price_research import describe
                    return {'schema':'gig.history.store.v1','revision':revision,'storage_completeness':'bounded_snapshot_not_complete_market_history','snapshot':snapshot,'analysis':{'source_revision':revision,'descriptive':describe(snapshot['bars']),'risk':analyze(snapshot['bars'])}}
                return {'schema':'gig.history.store.v1','revisions':await asyncio.to_thread(store.list),'retention_seconds':604800,'maximum_snapshots':32}
            data=await bounded_json(request)
            if set(data)=={'action'} and data['action'] in ('backup','delete_backup'):
                from terminal.stocks.history_backup import backup,delete_backup
                return await asyncio.to_thread(backup if data['action']=='backup' else delete_backup,store)
            if set(data)=={'action','confirm'} and data['action']=='restore' and data['confirm']=='REPLACE_PRIVATE_REVISIONS':
                from terminal.stocks.history_backup import restore
                return await asyncio.to_thread(restore,store)
            if set(data)=={'action','symbol'} and data['action']=='save':
                from terminal.stocks.history import from_workspace
                return {'schema':'gig.history.store.v1',**await asyncio.to_thread(store.save,from_workspace(stocks,data['symbol']))}
            if set(data)=={'action','revision'} and data['action']=='delete':
                await asyncio.to_thread(store.delete,data['revision']);return {'schema':'gig.history.store.v1','deleted':True}
            raise ValueError('history_action')
        except (ValueError,KeyError,TypeError):return error('HISTORY_STORAGE_INVALID','invalid,expired,unapproved or inconsistent bounded history request',422)
        except Exception:return error('HISTORY_STORAGE_FAILURE','private storage unavailable;accepted native state unchanged',503)

    @route('/api/v2/companies/{symbol}/acceptance-view',methods=['GET'])
    @json_endpoint
    async def acceptance_view(request):
        from terminal.stocks.vintages import at_acceptance_time
        if set(request.query_params)!={'at'}:return error('ACCEPTANCE_QUERY','one explicit timezone-aware at required',422)
        try:
            view=stocks.view(request.path_params['symbol']);f=view['fundamentals']
            return {**at_acceptance_time(f.get('financials',{}),f.get('filings',[]),request.query_params['at'],strict_filing_metadata=True),'instrument':view['instrument'],'data_origin':view['classification']}
        except (ValueError,KeyError,TypeError,OverflowError):return error('ACCEPTANCE_UNAVAILABLE','retained acceptance-qualified cache unavailable',422)

    @route('/api/v2/companies/{symbol}/vintage',methods=['GET'])
    @json_endpoint
    async def company_vintage(request):
        from terminal.stocks.vintages import at_filing_date
        if set(request.query_params)!={'filing_date'}:return error('VINTAGE_QUERY','one filing_date required',422)
        try:
            view=stocks.view(request.path_params['symbol'])
            return {**at_filing_date(view['fundamentals'].get('financials',{}),request.query_params['filing_date']),'instrument':view['instrument'],'data_origin':view['classification']}
        except (ValueError,KeyError,TypeError):return error('VINTAGE_UNAVAILABLE','requested filing-date view unavailable from retained cache',422)

    @route('/api/v2/companies/{symbol}/accounting-checks', methods=['GET'])
    @json_endpoint
    async def accounting_checks(request):
        from terminal.stocks.accounting import checks
        if request.query_params:return error('ACCOUNTING_QUERY','cache-only endpoint accepts no query parameters')
        try:
            view=stocks.view(request.path_params['symbol']);financials=view['fundamentals'].get('financials',{})
            return {**checks(financials),'instrument':view['instrument'],'data_origin':view['classification'],'issuer_check':'ACCEPTED_SEC_CIK_MATCHES_CURATED_ROUTE' if financials else 'UNAVAILABLE','identity_limit':'Not an independent official directory reconciliation'}
        except (ValueError,KeyError,TypeError):return error('ACCOUNTING_INVALID','invalid identity or cached financial contract',422)

    @route('/api/v2/companies/{symbol}/statements', methods=['GET'])
    @json_endpoint
    async def statements_v2(request):
        from terminal.stocks.statements import aligned
        from terminal.stocks.accounting import checks
        q=request.query_params
        if set(q)-{'statement','period'}:return error('STATEMENT_QUERY','unsupported statement query')
        try:
            view=stocks.view(request.path_params['symbol']);source=view['fundamentals']
            return {**aligned(source.get('financials',{}),q.get('statement','income'),q.get('period','annual')),'selected_component_checks':checks(source.get('financials',{})),'instrument':view['instrument'],'data_origin':view['classification'],'source_records':source.get('source_records',[])}
        except (ValueError,KeyError,TypeError):return error('STATEMENT_INVALID','unsupported identity or reported period')

    @route('/api/v2/companies/{symbol}/xbrl-statements', methods=['GET'])
    @json_endpoint
    async def xbrl_statements_v2(request):
        from terminal.stocks.xbrl_product import company_contract
        q=request.query_params
        if 'at'not in q or set(q)-{'at','role','form','profile'} or len(q.multi_items())!=len(q):return error('XBRL_STATEMENT_QUERY','explicit acceptance cutoff and bounded unique role/form only',422)
        try:
            if analysis.busy:return error('XBRL_STATEMENT_BUSY','one bounded analytical request at a time',429)
            from functools import partial
            return await analysis.run(partial(company_contract,stocks,request.path_params['symbol'],q['at'],role=q.get('role'),form=q.get('form','10-K'),profile=q.get('profile','legacy-v1')))
        except (ValueError,KeyError,TypeError,OverflowError):return error('XBRL_STATEMENT_UNAVAILABLE','invalid identity,cutoff or supplied XBRL contract',422)

    @route('/api/v2/sec-filings/readiness', methods=['GET'])
    @json_endpoint
    async def sec_filing_readiness(request: Request):
        q=request.query_params
        if set(q)!={'symbol'} or len(q.multi_items())!=1:
            return error('SEC_FILING_QUERY','expected one explicit security symbol',422)
        try:
            result=stocks.sec_filing_readiness(q['symbol'])
            try:retention=bool(result['ready'] and stocks.sec_checkpoint_store())
            except (ValueError,OSError):retention=False
            return {**result,'checkpoint_retention_ready':retention}
        except (ValueError,KeyError):
            return error('SEC_FILING_QUERY','unknown security identity',422)

    @route('/api/v2/sec-filings/acquire', methods=['POST'])
    @json_endpoint
    async def sec_filing_acquire(request: Request):
        from terminal.stocks.sec_filing_ingest import IngestError
        value=await bounded_json(request)
        action=value.get('action')
        if action=='discover':
            required={'action','symbol','start','end'}
            optional={'max_shards','max_filings'}
        elif action in ('save-checkpoint','restore-checkpoint'):
            required={'action','symbol'}|({'revision_sha256'} if action=='restore-checkpoint' else set())
            optional=set()
        elif action=='ingest':
            required={'action','symbol','accession'}
            optional={'document','amends_accession','metadata_shard','inline_manifest','transformation_profile','numeric_profile','namespace_locations','target_name'}
        else:
            return error('SEC_FILING_QUERY','expected explicit discovery or filing acquisition',422)
        if not required<=value.keys()<=required|optional:
            return error('SEC_FILING_QUERY','unexpected or missing filing acquisition fields',422)
        try:
            symbol=value['symbol']
            if action in ('save-checkpoint','restore-checkpoint'):
                return await stocks.sec_filing_checkpoint(symbol,'save' if action=='save-checkpoint' else 'restore',
                                                          value.get('revision_sha256'))
            options={key:value[key] for key in optional if key in value}
            if action=='discover':
                coordinator=stocks.authorized_sec_filing_ingestor(symbol)
                return await coordinator.discover_filings(start=value['start'],end=value['end'],**options)
            receipt=await stocks.acquire_sec_filing(symbol,value['accession'],**options)
            return {**receipt,'installed':True,'accession':value['accession']}
        except IngestError as exc:
            return error('SEC_FILING_REJECTED',str(exc),429 if str(exc)=='sec_ingest_busy' else 422)
        except (ValueError,TypeError,KeyError,OverflowError,TimeoutError,OSError):
            return error('SEC_FILING_UNAVAILABLE','filing identity, source or processing authorization unavailable',422)

    @route('/api/v2/sec-filings/analyze', methods=['POST'])
    @json_endpoint
    async def sec_filing_analyze(request: Request):
        from functools import partial
        from terminal.stocks.xbrl_instance import canonical
        from terminal.stocks.financial_intelligence_product import admitted_filing_analysis
        value=await bounded_json(request)
        action=value.get('action')
        required={'symbol','as_of','form','action','collection_sha256'}
        optional=set()
        if action=='corpus':
            required={'symbol','action','collection_sha256','submissions_metadata'}
            optional={'form_family','start_date','end_date'}
        if action=='elr':
            optional.add('label_language')
        if action in ('accounting','comparison'):required.add('roles')
        if action=='comparison':
            required.add('previous_as_of')
            optional.add('previous_roles')
        if action=='calculation':required.update(('calculation_role','calculation_profile'))
        if (action not in ('accounting','inline','comparison','calculation','elr','corpus')
                or not (required <= value.keys() <= required | optional)
                or ('previous_roles' in value and type(value['previous_roles']) is not dict)):
            return error('SEC_FILING_ANALYSIS_QUERY','explicit cutoff, filing family and analysis selection required',422)
        if analysis.busy:return error('XBRL_STATEMENT_BUSY','one bounded analytical request at a time',429)
        try:
            symbol=value['symbol']
            if not stocks.sec_filing_readiness(symbol)['ready']:
                return error('SEC_FILING_ANALYSIS_UNAVAILABLE','private SEC processing is unavailable',422)
            digest=value['collection_sha256']
            if type(digest)is not str or not re.fullmatch('[0-9a-f]{64}',digest):
                return error('SEC_FILING_ANALYSIS_QUERY','exact accepted collection identity required',422)
            collection=stocks.visible_xbrl_collection(symbol)
            packet=await analysis.run(partial(admitted_filing_analysis,stocks,symbol,value.get('as_of'),
                                             value.get('form','10-K'),action,value.get('roles'),expected_collection_sha256=digest,
                                             previous_as_of=value.get('previous_as_of'),previous_role_binding=value.get('previous_roles'),
                                             calculation_role=value.get('calculation_role'),
                                             calculation_profile=value.get('calculation_profile'),
                                             label_language=value.get('label_language','en-US'),
                                             submissions_metadata=value.get('submissions_metadata'),
                                             form_family=value.get('form_family','10-K_AND_10-Q'),
                                             start_date=value.get('start_date'),
                                             end_date=value.get('end_date')))
            if not stocks.sec_filing_readiness(symbol)['ready'] or stocks.visible_xbrl_collection(symbol) is not collection:
                return error('SEC_FILING_ANALYSIS_UNAVAILABLE','source or authorization changed during analysis',409)
            if len(canonical(packet))>2*1024*1024:
                return error('SEC_FILING_ANALYSIS_BUDGET','bounded analysis response exceeds the browser limit',422)
            return packet
        except (ValueError,TypeError,KeyError,OverflowError):
            return error('SEC_FILING_ANALYSIS_UNAVAILABLE','accepted originals or exact report relationships unavailable',422)

    @route('/api/v2/companies/{symbol}/historical', methods=['GET'])
    @json_endpoint
    async def historical_v2(request):
        if request.query_params:return error('HISTORY_V2_QUERY','cache-only endpoint accepts no query parameters')
        from terminal.stocks.history import from_workspace
        try:return from_workspace(stocks,request.path_params['symbol'])
        except (ValueError,KeyError,TypeError):return error('HISTORY_V2_INVALID','invalid identity or accepted history contract')

    @route('/api/v2/companies/{symbol}/filings', methods=['GET'])
    @json_endpoint
    async def filings_v2(request):
        from terminal.stocks.sec import FORMS
        q=request.query_params
        if set(q)-{'form','offset','limit'}:return error('FILINGS_V2_QUERY','unknown filing query parameter')
        offset=q.get('offset','0');limit=q.get('limit','25');form=q.get('form')
        if not re.fullmatch(r'[0-9]{1,4}',offset) or not re.fullmatch(r'[0-9]{1,2}',limit) or not 1<=int(limit)<=50 or int(offset)>1024 or (form is not None and form not in FORMS):return error('FILINGS_V2_QUERY','bounded offset0..1024,limit1..50 and supported form required')
        try:view=stocks.view(request.path_params['symbol'])
        except ValueError:return error('FILINGS_V2_SYMBOL','unsupported or invalid company identity')
        source=view['fundamentals'];rows=[r for r in source.get('filings',[]) if form is None or r['form']==form];start=int(offset);end=start+int(limit)
        return {'schema':'gig.backend.filings.v2','instrument':view['instrument'],'data_origin':view['classification'],'observed_at':source.get('filings_received_at',source.get('received_at')),'status':source['status'],'records':rows[start:end],'total_cached_matching':len(rows),'next_offset':end if end<len(rows) else None,'source_coverage':source.get('integrity',{}),'pagination_scope':'bounded cached filings only;older shards require explicit authorized loading;no request on GET','limitations':['Filing acceptance time may be missing;no invented intraday availability','Amendments are distinct filings,not additive restatements']}

    @route('/api/v1/stocks/search', methods=['GET'])
    @json_endpoint
    async def stock_search(request):
        try:
            return stocks.search(request.query_params.get('q',''))
        except ValueError:return error('STOCK_QUERY','invalid bounded search query')

    @route('/api/v1/stocks/company', methods=['GET'])
    @json_endpoint
    async def stock_company(request):
        try:return stocks.view(request.query_params.get('symbol','AAPL'))
        except ValueError:return error('STOCK_SYMBOL','unsupported or invalid symbol')

    @route('/api/v1/stocks/load', methods=['POST'])
    @json_endpoint
    async def stock_load(request):
        data=await bounded_json(request)
        if set(data)-{'symbol','timeframe'} or type(data.get('symbol')) is not str:return error('STOCK_LOAD','supported symbol and timeframe required')
        try:return await stocks.start_load(data['symbol'],timeframe=data.get('timeframe','1Day'))
        except ValueError:return error('STOCK_LOAD','invalid bounded stock selection',422)

    @route('/api/v1/stocks/sec-directory',methods=['POST'])
    @json_endpoint
    async def sec_directory(request):
        if await bounded_json(request)!={}:return error('SEC_DIRECTORY_QUERY','empty object required',422)
        try:return await stocks.refresh_identities()
        except Exception:
            stocks.directory.sec_status='REFRESH_REJECTED_LAST_ACCEPTED' if stocks.issuer_source else 'UNAVAILABLE'
            return error('SEC_DIRECTORY_UNAVAILABLE','authorized bounded SEC directory response unavailable;accepted identities unchanged',422)

    @route('/api/v1/stocks/sec-history',methods=['POST'])
    @json_endpoint
    async def sec_history(request):
        from terminal.stocks.sec_history import load,admit_query
        data=await bounded_json(request)
        try:query=admit_query(data)
        except ValueError:return error('SEC_HISTORY_QUERY','symbol,max_shards and optional bound shard continuation required',422)
        try:return await load(stocks,**query)
        except Exception:return error('SEC_HISTORY_UNAVAILABLE','bounded advertised SEC history unavailable;accepted cache unchanged',422)

    @route('/api/v1/stocks/refresh', methods=['POST'])
    @json_endpoint
    async def stock_refresh(request):
        data=await bounded_json(request)
        if set(data)-{'symbol','provider','start','end','timeframe','option_continuation'} or type(data.get('symbol')) is not str or data.get('provider') not in ('sec','alpaca','options'):
            return error('STOCK_REFRESH','expected supported symbol/provider and optional bounded price dates')
        if data['provider']=='sec' and set(data)-{'symbol','provider'}:return error('STOCK_REFRESH','SEC refresh accepts only symbol and provider')
        if 'option_continuation'in data and (data['provider']!='options' or set(data)!={'symbol','provider','option_continuation'} or
                type(data['option_continuation'])is not str or not re.fullmatch('[a-f0-9]{64}',data['option_continuation'])):
            return error('STOCK_REFRESH','expected a pinned indicative option continuation',422)
        try:return await stocks.refresh(data['symbol'],data['provider'],start=data.get('start'),end=data.get('end'),timeframe=data.get('timeframe','1Day'),allow_cached=data['provider']=='sec',**({'option_continuation':data['option_continuation']} if 'option_continuation'in data else {}))
        except ValueError as exc:
            from terminal.stocks.service import AccessError
            return error('STOCK_REFRESH_BLOCKED',str(exc) if isinstance(exc,AccessError) else 'invalid stock refresh parameters',422)

    @route('/api/v1/stocks/options', methods=['POST'])
    @json_endpoint
    async def stock_options(request):
        from terminal.stocks.options import scenario
        data=await bounded_json(request)
        try:return scenario(data)
        except (ValueError,OverflowError,TypeError):return error('OPTION_MODEL','invalid bounded theoretical scenario',422)

    @route('/api/v1/stocks/portfolio', methods=['POST'])
    @json_endpoint
    async def stock_portfolio(request):
        from terminal.stocks.portfolio import analyze
        data=await bounded_json(request)
        try:return analyze(data)
        except (ValueError,TypeError,KeyError,OverflowError):return error('PORTFOLIO_INVALID','aligned explicit returns,weights and bounded scenarios required',422)

    @route('/api/v1/stocks/evaluation', methods=['POST'])
    @json_endpoint
    async def stock_evaluation(request):
        from terminal.stocks.evaluation import evaluate,walk_forward
        data=await bounded_json(request)
        rolling=set(data)=={'returns','walk_forward'} and data['walk_forward'] is True
        if not rolling and set(data)!={'returns','train_end','validation_end'}:return error('EVALUATION_QUERY','ordered returns and explicit chronological split boundaries or bounded walk-forward required',422)
        if analysis.busy:return error('MODELS_BUSY','one diagnostic fit at a time',429)
        try:
            return await analysis.run(walk_forward,data['returns']) if rolling else await analysis.run(evaluate,data['returns'],data['train_end'],data['validation_end'])
        except (ValueError,TypeError,KeyError,OverflowError):return error('EVALUATION_INVALID','invalid ordered data or holdout boundaries',422)

    @route('/api/v1/stocks/models', methods=['POST'])
    @json_endpoint
    async def stock_models(request):
        from terminal.stocks.models import fit
        from terminal.stocks.advanced_models import filter_after_training
        data=await bounded_json(request)
        following=set(data)=={'returns','filter_returns'}
        if not following and set(data)!={'returns'}:return error('MODELS_INPUT','bounded authored decimal returns required',422)
        if analysis.busy:return error('MODELS_BUSY','one diagnostic fit at a time',429)
        try:
            if following:return await analysis.run(filter_after_training,data['returns'],data['filter_returns'])
            return await analysis.run(fit,data['returns'])
        except (ValueError,OverflowError,TypeError):return error('MODELS_INVALID','invalid bounded diagnostic model input',422)

    @route('/api/v1/stocks/scenarios', methods=['POST'])
    @json_endpoint
    async def stock_scenarios(request):
        from terminal.stocks.risk import scenarios
        data=await bounded_json(request)
        if set(data)!={'quantity','price','shocks'}:return error('SCENARIO_INPUT','explicit authored quantity,price and shocks required',422)
        try:return scenarios(data['quantity'],data['price'],data['shocks'])
        except (ValueError,OverflowError,TypeError):return error('SCENARIO_INVALID','invalid bounded linear scenario',422)

    @route('/api/v2/companies/{symbol}/risk', methods=['GET'])
    @json_endpoint
    async def stock_risk(request):
        from terminal.stocks.history import from_workspace
        from terminal.stocks.risk import analyze
        query=request.query_params
        if query and (set(query)!={'source_sha256','received_at'} or len(query.multi_items())!=2
                      or not re.fullmatch('[a-f0-9]{64}',query['source_sha256']) or len(query['received_at'])>40):
            return error('RISK_QUERY','expected exact cached price source and receipt time')
        try:
            history=from_workspace(stocks,request.path_params['symbol'])
            sources=history.get('source_sha256',[])
            receipt=history.get('source',{}).get('received_at')
            if query and (sources!=[query['source_sha256']] or receipt!=query['received_at']):
                return error('RISK_SOURCE_CHANGED','accepted price source changed; refresh the company view',409)
            return {'schema':'gig.backend.risk.v2','symbol':history['symbol'],'data_state':history['state'],
                    'source_sha256':sources,'bar_source_received_at':receipt,
                    'normalized_history_sha256':history.get('canonical_sha256'),'risk':analyze(history['bars'])}
        except (ValueError,KeyError,TypeError):return error('RISK_INVALID','invalid symbol or accepted source history',422)

    @route('/api/v1/stocks/research', methods=['POST'])
    @json_endpoint
    async def stock_research(request):
        from terminal.stocks.research import analyze
        data=await bounded_json(request)
        if set(data)!={'returns'}:return error('RESEARCH_INPUT','expected authored returns only')
        try:return analyze(data['returns'])
        except (ValueError,OverflowError,TypeError,ZeroDivisionError):return error('RESEARCH_INPUT','invalid bounded return series',422)

    @route('/api/v1/control', methods=['POST'])
    @json_endpoint
    async def control(request: Request):
        data = await bounded_json(request)
        if set(data) - {'action', 'value'} or type(data.get('action')) is not str:
            raise ControlError('INVALID_CONTROL', 'expected action and optional value only')
        async with lock:
            action,value=data['action'],data.get('value')
            if action=='connect':
                if native.itch_session is not None:raise ControlError('ITCH_SESSION_CONTROL','Select a non-ITCH dataset before connecting any source')
                from terminal.providers.kraken import ProviderError
                if value in (None,'kraken'):value={'provider':'kraken','instrument':'BTC/USD','depth':10}
                allowed_depths=(10,25,100,500,1000) if isinstance(value,dict) and value.get('provider')=='kraken' else (10,)
                if (type(value) is not dict or set(value)!={'provider','instrument','depth'}
                        or value['provider'] not in ('kraken','coinbase') or value['instrument'] not in ('BTC/USD','ETH/USD')
                        or type(value['depth']) is not int or value['depth'] not in allowed_depths):
                    raise ControlError('INVALID_PROVIDER','expected configured Kraken/Coinbase BTC/USD or ETH/USD supported depth; no URLs')
                native.mode='LIVE';native.playing=False
                try:await feed.start(value['instrument'],provider=value['provider'])
                except ProviderError:
                    native.notifications.append({'code':'LIVE_BLOCKED','message':'Explicit server permission and current protocol review required; no connection started.'})
                return native.state()
            if action=='disconnect':
                await feed.close()
                return native.state()
            # Validate and commit synchronous control first; invalid input must not
            # disconnect an otherwise accepted feed. No task runs between these steps.
            native.control(action,value)
            if action in ('mode','dataset'):
                await feed.close()
            return native.state()

    @route('/api/v1/paper/status', methods=['GET'])
    @json_endpoint
    async def paper_status(request: Request):
        from terminal.paper.contracts import PaperError
        try:
            return paper.status()
        except (PaperError, OSError):
            return error('PAPER_STATE_UNAVAILABLE', 'Private fake state failed integrity or resource checks', 422)

    @route('/api/v1/paper/control', methods=['POST'])
    @json_endpoint
    async def paper_control(request: Request):
        from terminal.paper.contracts import PaperError
        data = await bounded_json(request)
        try:
            return await paper.action(data)
        except PaperError as exc:
            return error('PAPER_REJECTED', exc.code, 409 if exc.code == 'paper_workspace_busy' else 422)
        except (OSError, MemoryError):
            return error('PAPER_RESOURCE_UNAVAILABLE', 'Private fake state unavailable; reconcile before further admission', 422)

    @route('/api/v1/simulate', methods=['POST'])
    @json_endpoint
    async def simulate(request: Request):
        data = await bounded_json(request)
        if set(data) - {'algorithm', 'quantity', 'slices', 'side', 'available_liquidity', 'volume_profile', 'fee_ticks_per_lot'}:
            raise ControlError('INVALID_SIMULATION', 'unexpected simulation fields')
        if 'fee_ticks_per_lot'in data and type(data['fee_ticks_per_lot'])is not str:
            raise ControlError('INVALID_SIMULATION_FEE','fee must be an exact decimal string')
        async with lock:
            # Bounded native run; no await while native session is being accessed.
            return native.simulation(data.get('algorithm', 'TWAP'), data.get('quantity', '100'),
                                     data.get('slices', 5), data.get('side', 'buy'), data.get('available_liquidity'),
                                     data.get('volume_profile'),**{key:data[key] for key in ('fee_ticks_per_lot',) if key in data})

    @route('/api/v1/quant/almgren-chriss', methods=['POST'])
    @json_endpoint
    async def quant_almgren_chriss_endpoint(request: Request):
        data = await bounded_json(request)
        allowed = {'target_lots', 'bins', 'volatility', 'temporary_impact', 'permanent_impact',
                   'risk_aversion', 'half_spread', 'entry_latency_ns', 'drift_ticks'}
        if set(data) - allowed:
            raise ControlError('INVALID_QUANT_REQUEST', 'unexpected Almgren-Chriss fields')
        from gig_microstructure import _native
        try:
            res = _native.quant_almgren_chriss(
                int(data.get('target_lots', 1000)),
                int(data.get('bins', 10)),
                float(data.get('volatility', 2.0)),
                float(data.get('temporary_impact', 0.05)),
                float(data.get('permanent_impact', 0.01)),
                float(data.get('risk_aversion', 0.02)),
                float(data.get('half_spread', 0.0)),
                int(data.get('entry_latency_ns', 10000)),
                int(data.get('drift_ticks', 15)),
            )
        except (TypeError, ValueError):
            raise ControlError('INVALID_QUANT_REQUEST', 'invalid numeric Almgren-Chriss parameter')
        if not res.get('ok'):
            raise ControlError('QUANT_REJECTED', str(res.get('error', {}).get('field', 'invalid_parameters')))
        return res['value']

    @route('/api/v1/quant/microstructure', methods=['POST'])
    @json_endpoint
    async def quant_microstructure_endpoint(request: Request):
        data = await bounded_json(request)
        allowed = {'steps', 'seed', 'bucket_volume', 'vpin_window', 'ofi_depth'}
        if set(data) - allowed:
            raise ControlError('INVALID_QUANT_REQUEST', 'unexpected microstructure lab fields')
        from gig_microstructure import _native
        try:
            res = _native.quant_microstructure_lab(
                int(data.get('steps', 240)),
                int(data.get('seed', 42)),
                int(data.get('bucket_volume', 500)),
                int(data.get('vpin_window', 5)),
                int(data.get('ofi_depth', 5)),
            )
        except (TypeError, ValueError):
            raise ControlError('INVALID_QUANT_REQUEST', 'invalid numeric microstructure parameter')
        if not res.get('ok'):
            raise ControlError('QUANT_REJECTED', str(res.get('error', {}).get('field', 'invalid_parameters')))
        return res['value']

    from terminal.providers.macro_feeds import FinnhubService, FredService
    fred_service = FredService()
    finnhub_service = FinnhubService()

    @route('/api/v1/macro/fred', methods=['GET'])
    @json_endpoint
    async def macro_fred_endpoint(request: Request):
        refresh = request.query_params.get('refresh') == '1'
        return await asyncio.to_thread(fred_service.snapshot, refresh)

    @route('/api/v1/finnhub/snapshot', methods=['GET'])
    @json_endpoint
    async def finnhub_snapshot_endpoint(request: Request):
        symbol = request.query_params.get('symbol', 'AAPL')
        refresh = request.query_params.get('refresh') == '1'
        try:
            return await asyncio.to_thread(finnhub_service.snapshot, symbol, refresh)
        except ValueError as exc:
            raise ControlError('INVALID_SYMBOL', str(exc))

    from terminal.providers.multi_provider_feeds import (
        AlphaVantageService,
        NasdaqDataLinkService,
        PolygonService,
        TwelveDataService,
        provider_readiness_summary,
    )
    polygon_service = PolygonService()
    alphavantage_service = AlphaVantageService()
    twelvedata_service = TwelveDataService()
    nasdaq_service = NasdaqDataLinkService()

    @route('/api/v1/providers/status', methods=['GET'])
    @json_endpoint
    async def providers_status_endpoint(request: Request):
        return provider_readiness_summary()

    @route('/api/v1/providers/polygon', methods=['GET'])
    @json_endpoint
    async def polygon_endpoint(request: Request):
        symbol = request.query_params.get('symbol', 'AAPL')
        refresh = request.query_params.get('refresh') == '1'
        try:
            return await asyncio.to_thread(polygon_service.snapshot, symbol, refresh)
        except ValueError as exc:
            raise ControlError('INVALID_SYMBOL', str(exc))

    @route('/api/v1/providers/alphavantage', methods=['GET'])
    @json_endpoint
    async def alphavantage_endpoint(request: Request):
        symbol = request.query_params.get('symbol', 'AAPL')
        refresh = request.query_params.get('refresh') == '1'
        try:
            return await asyncio.to_thread(alphavantage_service.snapshot, symbol, refresh)
        except ValueError as exc:
            raise ControlError('INVALID_SYMBOL', str(exc))

    @route('/api/v1/providers/twelvedata', methods=['GET'])
    @json_endpoint
    async def twelvedata_endpoint(request: Request):
        symbol = request.query_params.get('symbol', 'AAPL')
        interval = request.query_params.get('interval', '1day')
        refresh = request.query_params.get('refresh') == '1'
        try:
            return await asyncio.to_thread(twelvedata_service.snapshot, symbol, interval, refresh)
        except ValueError as exc:
            raise ControlError('INVALID_SYMBOL', str(exc))

    @route('/api/v1/providers/nasdaq', methods=['GET'])
    @json_endpoint
    async def nasdaq_endpoint(request: Request):
        dataset = request.query_params.get('dataset', 'USTREASURY/YIELD')
        refresh = request.query_params.get('refresh') == '1'
        try:
            return await asyncio.to_thread(nasdaq_service.snapshot, dataset, refresh)
        except ValueError as exc:
            raise ControlError('INVALID_DATASET', str(exc))

    @route('/api/v1/validate', methods=['POST'])
    @json_endpoint
    async def validate(request: Request):
        data = await bounded_json(request)
        if set(data) != {'profile'} or data['profile'] not in ('itch', 'lobster'):
            raise ControlError('INVALID_VALIDATION', 'expected profile itch or lobster')
        if work_lock.locked():
            return error('BUSY', 'one authored validation may run at a time', 409)
        async with work_lock:
            from terminal.historical import run_authored_validation
            try:
                return await run_authored_validation(data['profile'])
            except (ValueError, OSError, asyncio.TimeoutError):
                return error('VALIDATION_UNAVAILABLE', 'Authored native diagnostic unavailable or failed its bounded contract', 422)

    @route('/api/v1/recordings', methods=['GET'])
    @json_endpoint
    async def sessions(request):
        from terminal.l2_playback import discover
        try:return {'schema_version':'1',**await asyncio.to_thread(discover,l2_directory,allow_observed=observed_processing_allowed())}
        except (ValueError,OSError):return error('RECORDING_REFUSED','Recording catalog unavailable or over budget',409)

    @route('/api/v1/recording', methods=['POST'])
    @json_endpoint
    async def recording(request: Request):
        data = await bounded_json(request)
        if data.get('action') in ('start_l2','stop_l2'):
            if set(data)!={'action'}:raise ControlError('INVALID_RECORDING','Capture takes no paths, permissions or URLs')
            if work_lock.locked():return error('BUSY','One recording operation may run at a time',409)
            async with work_lock:
                if data['action']=='stop_l2':
                    result=await feed.capture.stop() if feed.capture else {'state':'DISABLED'}
                    return {'schema_version':'1','recording':result}
                from terminal.providers.supervisor import configured_permission
                from terminal.l2_capture import Capture
                from terminal.providers.kraken import ProviderError
                import uuid
                try:
                    if feed.provider!='kraken':raise ValueError('provider_recording_profile_unavailable')
                    writer_type=feed.recording_writer_type()
                    permission=configured_permission(os.environ);permission.require_live()
                    if os.environ.get('GIG_LIVE_RECORDING_ENABLED')!='1' or not permission.recording_approved:
                        raise ValueError('retention_permission_required')
                    if feed.state!='LIVE_VERIFIED' or native.mode!='LIVE':raise ValueError('verified_production_feed_required')
                    if feed.capture and not feed.capture.task.done():raise ValueError('capture_busy')
                    capture_options={'depth':feed.subscribed_depth} if feed.session_profile else {}
                    recording_profile=feed.session_profile;recording_depth=feed.subscribed_depth
                    def publication_scope():
                        current=configured_permission(os.environ)
                        current.require_live()
                        if (current!=permission or os.environ.get('GIG_LIVE_ENABLED')!='1' or
                                os.environ.get('GIG_LIVE_RECORDING_ENABLED')!='1' or
                                os.environ.get('GIG_LIVE_KRAKEN_SESSION_PROFILE')!=recording_profile or
                                feed._configured_joint_depth(recording_profile)!=recording_depth):
                            raise ProviderError('recording_permission_changed')
                    capture=await Capture.create(l2_directory,'capture-'+uuid.uuid4().hex,enabled=True,
                        origin='LIVE_OBSERVED',permission=permission,symbol=feed.symbol,version=2,writer_type=writer_type,publication_scope=publication_scope,**capture_options)
                    try:
                        async with lock:
                            await feed.start(feed.symbol)  # Fresh observed source snapshot, never an invented seed.
                            feed.require_recording_profile(capture)
                            feed.capture=capture
                    except BaseException:await capture.abort('startup_failed');raise
                    return {'schema_version':'1','recording':capture.status()}
                except (ValueError,OSError,ProviderError):return error('RECORDING_REFUSED','Verified production source and separate retention approval required',409)
        if data.get('action') in ('save_l2_fixture','save_joint_l2_fixture','load_l2','delete_l2'):
            if set(data)-{'action','identity'}:raise ControlError('INVALID_RECORDING','Only recording identity is accepted; no paths')
            identity=data.get('identity','authored-l2-v2')
            if work_lock.locked():return error('BUSY','One recording operation may run at a time',409)
            async with work_lock:
                from terminal.l2_playback import save_fixture,open_recorded_session,delete_session
                try:
                    if data['action']=='save_l2_fixture':
                        result=await asyncio.to_thread(save_fixture,l2_directory,identity)
                    elif data['action']=='save_joint_l2_fixture':
                        from terminal.kraken_joint_recording import save_joint_fixture
                        result=await asyncio.to_thread(save_joint_fixture,l2_directory,identity)
                    elif data['action']=='delete_l2':
                        result={'deleted':await asyncio.to_thread(delete_session,l2_directory,identity)}
                    else:
                        permission=observed_processing_scope()
                        candidate=await asyncio.to_thread(open_recorded_session,l2_directory,identity,allow_observed=permission is not None)
                        observed=candidate.manifest['origin']=='LIVE_OBSERVED'
                        async with lock:
                            if observed and observed_processing_scope()!=permission:
                                raise ValueError('recording_processing_permission_changed')
                            await feed.close()
                            if observed and observed_processing_scope()!=permission:
                                raise ValueError('recording_processing_permission_changed')
                            native.itch_session=None;native.recorded_session=candidate;native.dataset='recorded-l2'
                            native.recorded_read_authorized=(lambda:observed_processing_scope()==permission) if observed else None
                            native.mode='HISTORICAL_REPLAY';native.position=0;native.playing=False
                        result={'identity':identity,'records':candidate.event_count,'cache_encoded_bytes':candidate.cache_bytes}
                except (ValueError,OSError,gig.EngineError):
                    return error('RECORDING_REFUSED','Recording failed integrity, permission, expiry or resource policy',409)
                return {'schema_version':'1','result':result}
        if set(data) - {'action', 'enabled'} or data.get('action') not in ('save', 'verify', 'load', 'delete'):
            raise ControlError('INVALID_RECORDING', 'expected save, verify or delete; no paths or observed data accepted')
        if work_lock.locked():
            return error('BUSY', 'one authored validation or recording may run at a time', 409)
        async with work_lock:
            from terminal.recording import save_authored, load_authored, delete_authored
            from .fixtures import EVENTS
            directory = ROOT / 'terminal' / 'recordings'
            try:
                if data['action'] == 'save':
                    result = await asyncio.to_thread(save_authored, directory, 'authored-v1', EVENTS,
                        origin='HISTORICAL_SYNTHETIC', enabled=data.get('enabled', False))
                elif data['action'] in ('verify', 'load'):
                    result, events = await asyncio.to_thread(load_authored, directory, 'authored-v1')
                    # Fresh native state proves deterministic event replay rather
                    # than trusting a saved browser snapshot as an L3 seed.
                    from .fixtures import rules, replay_config
                    replay = gig.Replay(rules(), replay_config(), limits={'max_orders':'128', 'max_levels':'32', 'max_snapshot_depth':'20'}, resource_budget_bytes='33554432')
                    accepted = replay.run(events)
                    import hashlib
                    result = {**result, 'native_accepted': str(accepted),
                        'native_canonical_sha256': hashlib.sha256(replay.canonical().encode()).hexdigest()}
                    if data['action'] == 'load':
                        async with lock:
                            native.control('dataset', 'terminal-authored-v2')
                else:
                    result = {'deleted': await asyncio.to_thread(delete_authored, directory, 'authored-v1')}
            except (ValueError, OSError):
                return error('RECORDING_REFUSED', 'Authored recording missing, expired, already present or refused by integrity/enablement policy', 409)
            return {'schema_version':'1', 'origin':'HISTORICAL_SYNTHETIC', 'observed_recording':False, 'result':result}

    @websocket_route('/api/v1/stream')
    async def stream(socket: WebSocket):
        accepted, decision, attempt, protocol = authorize_socket(
            socket.headers, socket.scope.get('subprotocols',[]),origins,expected_codespaces_origin,stream_tickets)
        if accepted and native.clients >= MAX_CLIENTS:
            accepted, decision = False, 'rejected_capacity'
        record = {**observation(socket),'has_application_protocol':PROTOCOL in socket.scope.get('subprotocols',[]),
                  'has_stream_proof':any(p.startswith('gig-ticket.') for p in socket.scope.get('subprotocols',[])),
                  'decision':'accepting' if accepted else decision,
                  'authorization':decision,'attempt_id':attempt,'upgrade_status':None if accepted else 403}
        connections['last_websocket'] = record
        if not accepted:
            await socket.close(code=1008)
            return
        native.clients += 1  # Reserve before first await;concurrent upgrades cannot exceed the cap.
        try:
            await socket.accept(subprotocol=protocol)
            record['decision'], record['upgrade_status'] = 'accepted', 101
            if attempt is not None:connections['last_authenticated_websocket'] = record
            while True:
                async with lock:
                    current = native.state()
                # No retained FIFO: latest state coalesces intermediate render frames, never source events.
                await asyncio.wait_for(socket.send_json(current), timeout=SEND_TIMEOUT)
                await asyncio.sleep(0.1)
        except asyncio.TimeoutError:
            native.stream_timeouts += 1
            with suppress(Exception):
                await socket.close(code=1013)
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass
        finally:
            native.clients -= 1

    @route('/{path:path}', methods=['GET'])
    @json_endpoint
    async def static(request):
        path = request.path_params['path']
        if path.startswith('api/'):
            return error('NOT_FOUND', 'unknown API endpoint', 404)
        candidate = (DIST / path).resolve()
        if not candidate.is_relative_to(DIST.resolve()):
            return error('NOT_FOUND', 'not found', 404)
        if candidate.is_file():
            return FileResponse(candidate)
        index = DIST / 'index.html'
        if index.is_file() and '.' not in path:
            return FileResponse(index)
        return error('FRONTEND_NOT_BUILT', 'build terminal/web before opening the browser', 404)

    return app


# Importing helpers must not construct an application or select a private file.
# Uvicorn's existing terminal.server.app:app lookup explicitly requests this export.
_application = None

def __getattr__(name):
    if name != 'app':
        raise AttributeError(name)
    global _application
    if _application is None:
        _application = create_app()
    return _application
