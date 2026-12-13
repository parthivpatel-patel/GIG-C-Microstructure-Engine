import {ObservedItchContext} from './ObservedItchContext';
import {ItchExecutions} from './ItchExecutions';
import {KrakenStatus,KrakenConnectionProbe} from './KrakenStatus';
import {NativeQuoteFlow} from './NativeQuoteFlow';
import {completedItchSource,decodedItchPrefix,itchBookChoices,partialItchCapsule,partialSourceTail,replayMinimum,replayProgress} from './itchSession';
import { ConcentrationPanel } from './ConcentrationPanel';
import { Navigation } from './Navigation';
import { TerminalHeader } from './TerminalHeader';
import {createSearchRequestGuard,runSearchRequest,runSearchSelection} from './searchRequestGuard';
import { OrderBook } from './OrderBook';
import { WorkspaceLaunchpad } from './WorkspaceLaunchpad';
import { WorkspaceHeading } from './WorkspaceHeading';
import { workspaces } from './workstation';
import { OptionalBoundary } from './OptionalBoundary';
import { CommandPalette } from './CommandPalette';
import { DockWorkspace } from './DockWorkspace';
import type { TerminalAction } from './commandPalette';
import { DEFAULT_DOCK_LAYOUTS, sanitizeDockLayout, type DockLayoutState } from './dockLayout';
import { AlmgrenChrissPanel, MicrostructureLabPanel } from './QuantResearchLab';
import { FinnhubPanel, MacroPanel } from './MacroFinnhubPanel';
import { MultiProviderPanel } from './MultiProviderPanel';
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import type { TerminalState, Mode, Fraction } from './contracts';
import { validateState, syntheticExportAllowed } from './contracts';
import { getState, request } from './api';
import { browserStream } from './stream';
import {parseTerminalStateJson} from './offlineJson';
import { price, rational, percent, fractionTitle, pretty, researchFraction } from './format';
import { formatAgeNs, formatTimestamp } from './axisFormat';
import { Landscape, DepthChart } from './Landscape';
import { SimulationSummary } from './ResearchSummary';
const PaperProvider = lazy(() => import('./PaperProvider'));
const PaperSandbox = lazy(() => import('./PaperSandbox'));
const ResearchLab = lazy(() => import('./ResearchLab'));
const UniverseWorkspace = lazy(() => import('./UniverseWorkspace'));
const ModelSurface = lazy(() => import('./ModelSurface'));
const ResearchDesk = lazy(() => import('./ResearchDesk'));
const LiveMarket = lazy(() => import('./LiveMarket'));
const MarketHealth = lazy(() => import('./MarketHealth'));
const StockIntelligence = lazy(() => import('./StockIntelligence'));
const sections = ['Command Center', 'Order Book', 'Market Depth', 'Order Flow', 'Historical Replay', 'Execution Simulator', 'Research & Validation', 'Operations', 'Stock Intelligence', 'Securities Universe', 'Live Markets', 'Multi-Stock Comparison'] as const;

const modeNames: Record<Mode, string> = { HISTORICAL_REPLAY: 'Historical Replay', SIMULATION: 'Simulation', LIVE: 'Live Market Data' };
function Status({ value }: {
    value: string;
}) { return <span className={'status ' + (['LIVE', 'LIVE_VERIFIED', 'CONNECTED', 'REPLAY_READY'].includes(value) ? 'healthy' : value.includes('ERROR') || value.includes('GAP') ? 'danger' : 'neutral')}><i />{value.replaceAll('_', ' ')}</span>; }
function JsonView({ value, label }: {
    value: unknown;
    label: string;
}) { const [open, setOpen] = useState(false); return <details className="json-view" onToggle={e => setOpen(e.currentTarget.open)}><summary>{label}</summary>{open && <pre>{pretty(value)}</pre>}</details>; }
function download(value: unknown, name: string) { const a = document.createElement('a'), url = URL.createObjectURL(new Blob([pretty(value)], { type: 'application/json' })); a.href = url; a.download = name; a.click(); URL.revokeObjectURL(url); }
export default function App() {
    const [section, setSection] = useState<typeof sections[number]>('Command Center'), [sourceState, setState] = useState<TerminalState | null>(null), [snapshots, setHistory] = useState<TerminalState[]>([]), [transport, setTransport] = useState('CONNECTING'), [error, setError] = useState(''), [busy, setBusy] = useState(false), [catalog, setCatalog] = useState<unknown>(null), [health, setHealth] = useState<unknown>(null), [simulation, setSimulation] = useState<unknown>(null), [algorithm, setAlgorithm] = useState('TWAP'), [simulationSide, setSimulationSide] = useState('buy'), [simulationLiquidity, setSimulationLiquidity] = useState(''), [quantity, setQuantity] = useState('100'), [slices, setSlices] = useState(5), [fallback, setFallback] = useState(false), [diagnostic, setDiagnostic] = useState<unknown>(null), [instrument, setInstrument] = useState('BTC/USD'), [provider, setProvider] = useState('kraken'), [visualPaused, setVisualPaused] = useState(false), [sessions, setSessions] = useState<{
        identity: string;
        origin: string;
        status: string;
        instrument: string;
        subscribed_depth?: number;
    }[]>([]), [selectedSession, setSelectedSession] = useState('');
    const [theme, setTheme] = useState(() => { try {
        return localStorage.getItem('gig.atlas.theme') === 'light' ? 'light' : 'dark';
    }
    catch {
        return 'dark';
    } }), [globalQuery, setGlobalQuery] = useState(''), [searchMessage, setSearchMessage] = useState(''), [searchResults, setSearchResults] = useState<{
        symbol: string;
        company_name: string;
    }[]>([]), [stockSymbol, setStockSymbol] = useState('AAPL'), [stockSelectionRevision, setStockSelectionRevision] = useState(0);
    const equityWorkspace = ['Stock Intelligence', 'Securities Universe', 'Live Markets', 'Multi-Stock Comparison'].includes(section);
    const [marketFocus, setMarketFocus] = useState<{
        symbol: string;
        revision: number;
    }>({ symbol: 'AAPL', revision: 0 });
    const [bootstrapErrors, setBootstrapErrors] = useState<string[]>([]);
    const searchGuard=useRef<ReturnType<typeof createSearchRequestGuard>|null>(null);
    const searchLifetime=searchGuard.current??=createSearchRequestGuard(globalQuery),searchContext=searchLifetime.context();
    useEffect(()=>{searchLifetime.activate();return()=>searchLifetime.close()},[searchLifetime]);
    const changeSearchQuery=(value:string)=>{if(!searchLifetime.matchesContext(searchContext))return;searchLifetime.changeQuery(value);setGlobalQuery(value);setSearchResults([]);setSearchMessage('')};
    const searchCompanies=()=>void runSearchRequest(searchLifetime,searchContext,query=>{
        setSearchResults([]);setSearchMessage('');
        return request<{results:{symbol:string;company_name:string}[]}>('/stocks/search?q='+encodeURIComponent(query));
    },value=>{setSearchResults(value.results);setSearchMessage(value.results.length?'':'No matches in the configured market directory.')},failure=>setError(failure instanceof Error?failure.message:'Company search unavailable.'));
    const heading=useRef<HTMLHeadingElement>(null);
    const focusWorkspace=useRef<typeof section|null>(null);
    useEffect(()=>{
        const target=focusWorkspace.current;
        focusWorkspace.current=null;
        if(target===section)heading.current?.focus();
    },[section,stockSelectionRevision]);
    const chooseWorkspace=(name:typeof section,focusHeading:boolean)=>{
        setDockMode(false);
        if(focusHeading&&name===section){heading.current?.focus();return}
        focusWorkspace.current=focusHeading?name:null;
        setSection(name);
    };
    const openCompany = (s: string) => { setDockMode(false); focusWorkspace.current='Stock Intelligence'; searchLifetime.invalidate();setSearchResults([]);setSearchMessage('');setStockSymbol(s); setMarketFocus(v => ({ symbol: s, revision: v.revision + 1 })); setStockSelectionRevision(v => v + 1); setSection('Stock Intelligence'); };
    const [paletteOpen, setPaletteOpen] = useState(false);
    const [dockMode, setDockMode] = useState(false);
    const [dockLayout, setDockLayout] = useState<DockLayoutState>(() => {
        try {
            const raw = localStorage.getItem('gig.atlas.dockLayout');
            return raw ? sanitizeDockLayout(JSON.parse(raw)) : { ...DEFAULT_DOCK_LAYOUTS.microstructure };
        } catch {
            return { ...DEFAULT_DOCK_LAYOUTS.microstructure };
        }
    });
    useEffect(() => {
        try { localStorage.setItem('gig.atlas.dockLayout', JSON.stringify(dockLayout)); } catch { }
    }, [dockLayout]);
    const executeTerminalAction = (action: TerminalAction) => {
        if (action.kind === 'toggle_dock') {
            if (action.preset) {
                setDockLayout(prev => ({ ...DEFAULT_DOCK_LAYOUTS[action.preset!], splitX: prev.splitX, splitY: prev.splitY }));
                setDockMode(true);
            } else {
                setDockMode(v => !v);
            }
            return;
        }
        if (action.kind === 'workspace') {
            chooseWorkspace(action.workspace, true);
            return;
        }
        if (action.kind === 'symbol_workspace') {
            setDockMode(false);
            setStockSymbol(action.symbol);
            setMarketFocus(v => ({ symbol: action.symbol, revision: v.revision + 1 }));
            setStockSelectionRevision(v => v + 1);
            chooseWorkspace(action.workspace, true);
        }
    };
    useEffect(() => {
        const wsOrder = Object.keys(workspaces) as (typeof section)[];
        const onKey = (e: KeyboardEvent) => {
            if (e.isComposing || document.querySelector('dialog[open]')) return;
            if ((e.altKey && e.key.toLowerCase() === 'k') || ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === 'p')) {
                e.preventDefault();
                setPaletteOpen(v => !v);
                return;
            }
            if (e.altKey && e.key.toLowerCase() === 'd') {
                e.preventDefault();
                setDockMode(v => !v);
                return;
            }
            const editing = e.target instanceof HTMLElement && (e.target.isContentEditable || !!e.target.closest('input,textarea,select'));
            if (!editing && !e.ctrlKey && !e.metaKey && !e.altKey && /^[1-9]$/.test(e.key)) {
                const idx = Number(e.key) - 1;
                if (wsOrder[idx]) {
                    e.preventDefault();
                    chooseWorkspace(wsOrder[idx], true);
                }
            }
        };
        document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, []);
    const help = useRef<HTMLDialogElement>(null);
    useEffect(() => { document.documentElement.dataset.theme = theme; try {
        localStorage.setItem('gig.atlas.theme', theme);
    }
    catch { } }, [theme]);
    const lastKey=useRef(''),clock=useRef(0),visualPausedRef=useRef(false);
    const [observedCurrent,setObservedCurrent]=useState(false);
    const publication=useRef(0),pendingSnapshot=useRef<AbortController|null>(null);
    const scope=(next:TerminalState)=>JSON.stringify([
        next.mode,next.origin,next.provider,next.instrument,next.feed_type,
        next.provenance.session_segment??null,next.provenance.dataset??null,
        next.provenance.recording_sha256??null,
    ]);
    const accept=useCallback((incoming:TerminalState)=>{
        publication.current++;
        setState(incoming);
        const boundary=scope(incoming);
        const key=JSON.stringify([boundary,incoming.position,incoming.revision]);
        if(key!==lastKey.current){
            lastKey.current=key;
            setHistory(old=>{
                const last=old.at(-1);
                const liveRegressed=incoming.mode==='LIVE'&&!!last&&BigInt(String(incoming.revision??'0'))<BigInt(String(last.revision??'0'));
                const reset=!last||scope(last)!==boundary||incoming.position<last.position||liveRegressed;
                return !reset&&visualPausedRef.current?old:[...(reset?[]:old),incoming].slice(-96);
            });
        }
        clock.current=performance.now();
        setObservedCurrent(true);
    },[]);
    const refreshSnapshot=useCallback(async()=>{
        pendingSnapshot.current?.abort();
        const controller=new AbortController(),baseline=publication.current;
        pendingSnapshot.current=controller;
        try{
            const snapshot=await getState(controller.signal);
            if(!controller.signal.aborted&&baseline===publication.current)accept(snapshot);
        }catch(error){
            if(!controller.signal.aborted&&baseline===publication.current)throw error;
        }finally{
            if(pendingSnapshot.current===controller)pendingSnapshot.current=null;
        }
    },[accept]);
    useEffect(() => {
        let closed = false, socket: WebSocket | undefined, retry: ReturnType<typeof setTimeout> | undefined, attempt = 0;
        const refresh = () => refreshSnapshot().catch(e => { if (!closed) setError(String(e.message)); });
        void refresh();
        const failed = (name: string) => (e: Error) => { if (!closed)
            setBootstrapErrors(old => Array.from(new Set([...old, name + ': ' + e.message])).slice(-3)); };
        void request('/catalog').then(setCatalog).catch(failed('Catalog'));
        void request('/health').then(setHealth).catch(failed('Health'));
        void request<{
            sessions: typeof sessions;
        }>('/recordings').then(x => setSessions(x.sessions)).catch(failed('Recordings'));
        const connect = async () => { if (closed)
            return; setTransport('CONNECTING'); try {
            socket = await browserStream(location.origin, location.host, location.protocol);
            if (closed) {
                socket.close();
                return;
            }
        }
        catch (err) {
            if (!closed) {
                setTransport('DISCONNECTED');
                setError(String((err as Error).message));
                retry = setTimeout(() => void connect(), Math.min(1000 * 2 ** attempt++, 15000));
            }
            return;
        }
        const currentSocket=socket;
        if(!currentSocket)return;
        const active=()=>!closed&&socket===currentSocket;
        currentSocket.onopen = () => { if(active()){attempt = 0;setTransport('CONNECTED');setError('')} };
        currentSocket.onmessage = e => { if(!active())return;try {
            if (typeof e.data !== 'string' || e.data.length > 2 * 1024 * 1024)
                throw new Error('Streaming message exceeds budget');
            const body = parseTerminalStateJson(e.data);
            const snapshot=body!==null&&typeof body==='object'&&'state' in body?body.state:body;
            accept(validateState(snapshot));
        }
        catch (err) {
            setError(String((err as Error).message));
            setTransport('ERROR');
            setObservedCurrent(false);
            currentSocket.close(1008);
        } };
        currentSocket.onerror = () => {if(active()){setObservedCurrent(false);setTransport('DISCONNECTED')}};
        currentSocket.onclose = () => { if(active()){
            setObservedCurrent(false);
            setTransport('DISCONNECTED');
            void refresh();
            retry = setTimeout(connect, Math.min(1000 * 2 ** attempt++, 15000));
        } }; };
        connect();
        const poll = setInterval(() => { if (!closed && performance.now() - clock.current >= 5000) {
            setObservedCurrent(false);
            setTransport('STALE');
            void refresh();
        } }, 5000);
        return () => { closed = true; if (retry)
            clearTimeout(retry); clearInterval(poll); pendingSnapshot.current?.abort(); socket?.close(); };
    }, [refreshSnapshot,accept]);
    const control = async (action: string, value?: unknown) => { setBusy(true); setError(''); try {
        await request('/control', { action, ...(value === undefined ? {} : { value }) });
        await refreshSnapshot();
    }
    catch (e) {
        setError((e as Error).message);
    }
    finally {
        setBusy(false);
    } };
    const recorded = async (action: string) => { setBusy(true); setError(''); try {
        await request('/recording', { action, ...(['load_l2', 'delete_l2'].includes(action) ? { identity: selectedSession } : {}) });
        const result = await request<{
            sessions: typeof sessions;
        }>('/recordings');
        setSessions(result.sessions);
        if (action === 'save_l2_fixture')
            setSelectedSession('authored-l2-v2');
        await refreshSnapshot();
    }
    catch (e) {
        setError((e as Error).message);
    }
    finally {
        setBusy(false);
    } };
    const [simulationVolumes,setSimulationVolumes]=useState('');
    const [simulationFee,setSimulationFee]=useState('');
    const [participationNumerator,setParticipationNumerator]=useState('1');
    const [participationDenominator,setParticipationDenominator]=useState('10');
    const runSimulation = async () => { if (!/^[1-9][0-9]{0,6}$/.test(quantity) || Number(quantity) > 1_000_000) {
        setError('Quantity must be between 1 and 1,000,000 whole lots.');
        return;
    }
    if (simulationLiquidity && (!/^(?:0|[1-9][0-9]{0,6})$/.test(simulationLiquidity) || Number(simulationLiquidity) > Number(quantity))) {
        setError('Available simulated liquidity must be a whole lot count between zero and the target quantity.');
        return;
    }
    if(!Number.isInteger(slices)||slices<1||slices>16||slices>Number(quantity)){
        setError('Choose one to sixteen slices, up to the target lot count.');
        return;
    }
    const fee=simulationFee.trim();
    if(fee&&(!/^-?(?:0|[1-9][0-9]{0,3})(?:\.[0-9]{1,6})?$/.test(fee)||Math.abs(Number(fee))>1000)){
        setError('Enter a fee or rebate within 1000 ticks per lot, with up to six decimal places.');
        return;
    }
    const configured=algorithm!=='TWAP'&&simulationVolumes.trim()!=='';
    const values=configured?simulationVolumes.split(',').map(value=>value.trim()):[];
    const integer=(value:string)=>/^(0|[1-9][0-9]{0,18})$/.test(value);
    if(configured&&(values.length!==slices||values.some(value=>!integer(value))||values.every(value=>value==='0'))){
        setError('Supply one exact nonnegative volume per slice with at least one positive value.');
        return;
    }
    if(configured&&algorithm==='POV'&&(!integer(participationNumerator)||!integer(participationDenominator)||
        participationNumerator==='0'||BigInt(participationNumerator)>BigInt(participationDenominator))){
        setError('Participation must be an exact positive fraction no greater than one.');
        return;
    }
    const volume_profile=!configured?undefined:algorithm==='VWAP'?{weights:values}:
        {lots_per_slice:values,numerator:participationNumerator,denominator:participationDenominator};
    setBusy(true); setError(''); try {
        setSimulation(await request('/simulate', { algorithm, quantity, slices, side:simulationSide,
            ...(simulationLiquidity ? {available_liquidity:simulationLiquidity} : {}), ...(volume_profile?{volume_profile}:{}),
            ...(fee?{fee_ticks_per_lot:fee}:{}) }));
        await refreshSnapshot();
    }
    catch (e) {
        setError((e as Error).message);
    }
    finally {
        setBusy(false);
    } };
    const runDiagnostic = async (profile: string) => { setBusy(true); setError(''); try {
        setDiagnostic(await request('/validate', { profile }));
    }
    catch (e) {
        setError((e as Error).message);
    }
    finally {
        setBusy(false);
    } };
    const recording = async (action: string) => { setBusy(true); setError(''); try {
        setDiagnostic(await request('/recording', { action, ...(action === 'save' ? { enabled: true } : {}) }));
    }
    catch (e) {
        setError((e as Error).message);
    }
    finally {
        setBusy(false);
    } };
    const [navCollapsed, setNavCollapsed] = useState(false);
    const [executionView,setExecutionView]=useState('Native simulator'),[researchView,setResearchView]=useState('Model scenarios');
    const observed=sourceState&&['LIVE_OBSERVED','LIVE_DELAYED','HISTORICAL_OBSERVED'].includes(sourceState.origin);
    const state:TerminalState|null=sourceState&&observed&&!observedCurrent?{
        ...sourceState,origin:'UNAVAILABLE',book:{bids:[],asks:[]},
        metrics:{spread:null,midprice:null,microprice:null,imbalance:null},
        source_timestamp_ns:null,received_at_ns:null,playing:false,
        feed:{state:'STALE',reason:'Awaiting a current backend receipt for observed data'},
        provenance:{category:'UNAVAILABLE',dataset:sourceState.provenance.dataset},
        flow:undefined,last_event:undefined,research:undefined,research_metrics:undefined,
    }:sourceState;
    const history=observed&&!observedCurrent?[]:snapshots;
    const providerRows=(catalog as {providers?:unknown}|null)?.providers;
    const selectedProvider=Array.isArray(providerRows)?providerRows.find((row:unknown)=>{
        if(!row||typeof row!=='object')return false;
        const value=row as {id?:unknown;status?:unknown};
        return value.id===provider&&['OPERATOR_CONFIGURED','BLOCKED_UNVERIFIED'].includes(String(value.status));
    }) as {status:string;reason?:unknown}|undefined:undefined;
    const providerReason=typeof selectedProvider?.reason==='string'&&selectedProvider.reason.length<=160
        ?selectedProvider.reason.replaceAll('_',' '):'Source configuration status unavailable';

    const metrics = state?.metrics, scale = state?.price_scale || '100', live = state?.mode === 'LIVE', hasData = !!state && (state.book.bids.length + state.book.asks.length > 0), bookTitle = state?.feed_type === 'L2_AGGREGATE' ? 'Aggregate L2 depth' : 'Native L3 → displayed depth';
    return <div className={"terminal-shell atlas-shell gig-workstation" + (navCollapsed ? " atlas-nav-collapsed" : "")}><dialog ref={help} className="atlas-dialog" aria-labelledby="atlas-help-title"><h2 id="atlas-help-title">Research with explicit evidence</h2><p>Stock Intelligence separates reported financial facts, cached source responses and theoretical models. Missing values remain unavailable. Synthetic replay and simulated fills are labelled; they do not establish observed-market accuracy.</p><p>Keep your Codespaces port private. Provider configuration does not grant data rights. No live order submission is supported.</p><form method="dialog"><button>Close help</button></form></dialog><a className="atlas-skip" href="#workspace-main">Skip to workspace</a>
  <Navigation selected={section} onSelect={chooseWorkspace}/>
  <main id="workspace-main" tabIndex={-1}>
   <TerminalHeader section={section} collapsed={navCollapsed} onCollapse={() => setNavCollapsed(v => !v)} theme={theme} onTheme={() => setTheme(theme === 'dark' ? 'light' : 'dark')} onHelp={() => help.current?.showModal()} transport={transport} query={globalQuery} message={searchMessage} results={searchResults} onQuery={changeSearchQuery} onSelect={symbol => runSearchSelection(searchLifetime,searchContext,symbol,openCompany)} onSearch={searchCompanies} dockMode={dockMode} onToggleDock={() => setDockMode(v => !v)} onOpenPalette={() => setPaletteOpen(true)}/>
   <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} onExecute={executeTerminalAction}/>
   {dockMode ? <div className="page-content dock-page-content"><DockWorkspace layout={dockLayout} onChange={setDockLayout} onExit={() => setDockMode(false)} panes={dockLayout.preset === 'equity' ? {
       left: { id: 'live-markets', title: 'Live Markets & 3D Studio', badge: stockSymbol, content: <OptionalBoundary><Suspense fallback={<p role="status">Loading live markets…</p>}><LiveMarket comparison={false} focus={marketFocus} onSymbolFocus={symbol => setStockSymbol(symbol)}/></Suspense></OptionalBoundary> },
       topRight: { id: 'stock-intel', title: 'Stock Intelligence', badge: stockSymbol, content: <OptionalBoundary><Suspense fallback={<p role="status">Loading Stock Intelligence…</p>}><StockIntelligence selectedSymbol={stockSymbol} selectionRevision={stockSelectionRevision} onMarketResearch={symbol => { setMarketFocus(v => ({ symbol, revision: v.revision + 1 })); }}/></Suspense></OptionalBoundary> },
     } : dockLayout.preset === 'quant3d' ? {
       left: { id: 'order-book', title: 'Order Book', badge: state?.instrument || 'L3', content: state ? <OrderBook state={state} compact defaultView="dom"/> : <div className="empty-state">Connecting to engine…</div> },
       topRight: { id: 'studio-3d', title: 'Quantitative 3D Studio', badge: state?.origin || 'READY', content: <OptionalBoundary><Suspense fallback={<p role="status">Loading 3D studio…</p>}><ResearchLab history={history} defaultOpen sourceStatus={visualPaused ? 'PARENT_DISPLAY_PAUSED' : transport === 'CONNECTED' ? state?.feed.state : transport}/></Suspense></OptionalBoundary> },
     } : {
       left: { id: 'order-book', title: 'DOM Order Book', badge: state?.instrument || 'L3', content: state ? <OrderBook state={state} compact defaultView="dom"/> : <div className="empty-state">Connecting to engine…</div> },
       topRight: { id: 'heatmap', title: 'Liquidity Heatmap & Depth', badge: state?.origin || 'LIVE', content: <Landscape history={history} fallback={fallback}/> },
       bottomRight: { id: 'tape', title: 'Observation Tape & Depth Profile', badge: `${history.length}/96`, content: state ? <div className="dock-subgrid"><EventTape history={history}/><Panel title="Cumulative depth" eyebrow="DEPTH"><DepthChart state={state}/></Panel></div> : <div className="empty-state">Waiting for observations…</div> },
     }}/></div> : <div className="page-content"><WorkspaceHeading section={section} onNavigate={chooseWorkspace} headingRef={heading}>{equityWorkspace || section === 'Command Center' ? null : <label className="mode-selector">Mode<select aria-label="Operating mode" value={state?.mode || 'HISTORICAL_REPLAY'} onChange={e => void control('mode', e.target.value)} disabled={busy || !state || equityWorkspace}>{Object.entries(modeNames).map(([key, value]) => <option key={key} value={key}>{value}</option>)}</select></label>}</WorkspaceHeading>
   {!equityWorkspace && section !== 'Command Center' && <div className="source-strip"><div className="instrument"><span className="instrument-icon">{live ? '₿' : 'Σ'}</span><div><b>{state?.instrument || 'Awaiting engine'}</b><span>{state?.provider || 'UNAVAILABLE'}{state?.venue ? ` · ${state.venue}` : ''}</span></div></div><div className="source-mode"><span className={'origin ' + (live ? 'live-origin' : 'synthetic-origin')} data-testid="origin-label">{state?.origin || 'UNAVAILABLE'}</span><span className="muted">{bookTitle}</span></div><div className="feed-status"><Status value={state?.feed.state || 'DISCONNECTED'}/><span className="muted">{state?.feed.reason?.replaceAll('_',' ') || 'Waiting for backend'}</span></div></div>}
   {bootstrapErrors.length > 0 && <aside className="notice" role="alert" aria-label="Startup source diagnostics"><strong>Source metadata unavailable</strong>{bootstrapErrors.map(message => <p key={message}>{message}</p>)}<button onClick={() => setBootstrapErrors([])}>Dismiss</button></aside>}
   {error && <div className="error-banner" role="alert"><b>Notice</b><span>{error}</span><button onClick={() => setError('')} aria-label="Dismiss error">×</button></div>}
   {transport !== 'CONNECTED' && state && <div className="notice" role="status">Transport {transport.toLowerCase()}. Displaying last received state.</div>}
   {live && state?.origin === 'UNAVAILABLE' && <div className="notice">Live feed disconnected or awaiting authorization.</div>}
   <div className={`workspace-stage stage-${workspaces[section].layout}`} data-workspace={section}>
   {section === 'Stock Intelligence' && <OptionalBoundary><Suspense fallback={<div role="status" className="loading-panel">Loading Stock Intelligence…</div>}><StockIntelligence selectedSymbol={stockSymbol} selectionRevision={stockSelectionRevision} onMarketResearch={symbol => { setMarketFocus(v => ({ symbol, revision: v.revision + 1 })); chooseWorkspace('Live Markets',true); }}/></Suspense></OptionalBoundary>}
   {section === 'Stock Intelligence' && <OptionalBoundary><FinnhubPanel symbol={stockSymbol}/></OptionalBoundary>}
   {section === 'Stock Intelligence' && <OptionalBoundary><MultiProviderPanel symbol={stockSymbol}/></OptionalBoundary>}
   {section === 'Command Center' && <WorkspaceLaunchpad state={state} onNavigate={name=>chooseWorkspace(name,true)}/>}
   {section === 'Command Center' && <OptionalBoundary><MacroPanel/></OptionalBoundary>}
   {section === 'Command Center' && <OptionalBoundary><Suspense fallback={<p role="status">Loading research desk…</p>}><ResearchDesk nativeOrigin={state?.origin || 'UNAVAILABLE'} selected={stockSymbol} onOpen={openCompany} onNavigate={name=>chooseWorkspace(name,true)}/></Suspense></OptionalBoundary>}
   {section === 'Securities Universe' && <OptionalBoundary><Suspense fallback={<p role="status">Loading security master…</p>}><UniverseWorkspace onOpen={openCompany}/></Suspense></OptionalBoundary>}
   {(section === 'Live Markets' || section === 'Multi-Stock Comparison') && <OptionalBoundary><Suspense fallback={<p role="status">Loading market workspace…</p>}><LiveMarket comparison={section === 'Multi-Stock Comparison'} focus={marketFocus} onSymbolFocus={symbol => setStockSymbol(symbol)}/></Suspense></OptionalBoundary>}
   {section==='Execution Simulator'&&<div className="workbench-view-switch" role="group" aria-label="Execution workspace view">{['Native simulator','Almgren-Chriss & L3 TCA','Offline paper sandbox','Disabled paper boundary'].map(view=><button key={view} aria-pressed={executionView===view} onClick={()=>setExecutionView(view)}>{view}</button>)}</div>}
   {section==='Research & Validation'&&<div className="workbench-view-switch" role="group" aria-label="Research workspace view">{['Model scenarios','Microstructure Lab','3D laboratory','Validation & evidence'].map(view=><button key={view} aria-pressed={researchView===view} onClick={()=>setResearchView(view)}>{view}</button>)}</div>}
   {equityWorkspace || section === 'Command Center' ? null : !state ? <div className="loading-panel"><div className="loading-mark">G</div><h2>Connecting to engine</h2><p>Start the local backend at 127.0.0.1:8787.</p></div> : <>
   {!['Order Book', 'Execution Simulator', 'Research & Validation', 'Operations'].includes(section) && <div className="metric-grid"><Metric label="Best Bid" value={price(state.book.bids[0]?.price_ticks, scale)} tone="bid" note={state.book.bids[0] ? price(state.book.bids[0].quantity, String(state.quantity_scale || '1')) : '—'}/><Metric label="Best Ask" value={price(state.book.asks[0]?.price_ticks, scale)} tone="ask" note={state.book.asks[0] ? price(state.book.asks[0].quantity, String(state.quantity_scale || '1')) : '—'}/><Metric label="Spread" value={rational(metrics?.spread, scale)} exact={metrics?.spread} scale={scale} note="Exact"/><Metric label="Midprice" value={rational(metrics?.midprice, scale)} exact={metrics?.midprice} scale={scale} note="Exact"/><Metric label="Imbalance" value={researchFraction(metrics?.imbalance, 'return')} exact={metrics?.imbalance} note={state.provider === 'coinbase' || (state.subscribed_depth??0)>10 ? 'Admitted depth' : 'Displayed depth'}/></div>}
   {!['Execution Simulator', 'Research & Validation', 'Operations'].includes(section) && <>
   {live && <div className="source-picker"><label>Provider <select aria-label="Live provider" value={provider} onChange={e => setProvider(e.target.value)} disabled={busy}><option value="kraken">Kraken</option><option value="coinbase">Coinbase Exchange</option></select></label><label>Instrument <select aria-label="Live instrument" value={instrument} disabled={busy} onChange={e => setInstrument(e.target.value)}><option>BTC/USD</option><option>ETH/USD</option></select></label><button className="primary-button" disabled={busy} onClick={() => void control('connect', { provider, instrument, depth: 10 })}>Connect</button><button disabled={busy} onClick={() => void control('disconnect')}>Disconnect</button><span role="status" className="muted" title={providerReason}>{selectedProvider?.status==='OPERATOR_CONFIGURED'?'Configured':selectedProvider?'Blocked':'Status unavailable'}</span><button disabled={busy} onClick={()=>void request('/catalog').then(setCatalog).catch(()=>setCatalog(null))}>Refresh</button></div>}
   <div className="micro-controls-row"><ReplayBar state={state} control={control} busy={busy}/><details className="source-controls" open={section==='Historical Replay'}><summary>Session &amp; dataset</summary><div className="source-picker"><label>Dataset <select aria-label="Replay source" value={state.provenance.playback ? 'recorded-l2' : String(state.provenance.dataset || 'terminal-authored-v2')} disabled={busy || state.mode !== 'HISTORICAL_REPLAY'} onChange={e => void control('dataset', e.target.value)}>{!!state.provenance.playback && <option value="recorded-l2">Recorded L2 session</option>}{state.capabilities?.itch_checkpoint_available===true&&<option value="itch-checkpoint-v1">ITCH checkpoint</option>}{state.capabilities?.itch_completion_available===true&&<option value="itch-completed-v1">ITCH completed</option>}{state.capabilities?.itch_partial_available===true&&<option value="itch-partial-v1">ITCH partial</option>}<option value="terminal-authored-v2">Native L3 scenario</option><option value="kraken-authored-profile-v1">Aggregate L2 fixture</option>{state.capabilities?.lobster_reference_available===true&&<option value="lobster-authored-reference-v1">LOBSTER paired depth</option>}</select></label></div><div className="source-picker"><label>Recorded L2 <select aria-label="Recorded L2 session" value={selectedSession} disabled={busy || live} onChange={e => setSelectedSession(e.target.value)}><option value="">Select session</option>{sessions.map(s => <option key={s.identity} value={s.identity} disabled={s.status !== 'AVAILABLE'}>{s.identity} · {s.instrument} · {s.origin}{s.subscribed_depth?` · d${s.subscribed_depth}`:''}</option>)}</select></label><button disabled={busy || live} onClick={() => void recorded('save_l2_fixture')}>Save fixture</button><button disabled={busy || live || !selectedSession} onClick={() => void recorded('load_l2')}>Load</button><button disabled={busy || live || !selectedSession} onClick={() => void recorded('delete_l2')}>Delete</button>{live && <><button disabled={busy || state.provider !== 'kraken' || state.feed.state !== 'LIVE_VERIFIED' || state.capabilities?.recording!==true} onClick={() => void recorded('start_l2')}>Start recording</button><button disabled={busy} onClick={() => void recorded('stop_l2')}>Stop</button></>}</div></details></div>{itchBookChoices(state).length>0&&<label>ITCH book <select aria-label="Restored ITCH book" value={Number(state.capabilities?.selected_itch_book||0)} disabled={busy} onChange={e=>void control('book',Number(e.target.value))}>{itchBookChoices(state).map(book=><option key={book.index} value={book.index}>{book.label}</option>)}</select></label>}</>}
   {section==='Historical Replay'&&<><PartialItchBoundary state={state}/><CompletedItchBoundary state={state}/><ObservedItchContext/></>}
   {section==='Historical Replay'&&state.provenance.dataset==='lobster-authored-reference-v1'&&
    <Panel title="Paired depth source" eyebrow="LOBSTER">
     <dl><dt>Message CSV SHA-256</dt><dd><code>{String(state.provenance.messages_sha256)}</code></dd>
      <dt>Reference CSV SHA-256</dt><dd><code>{String(state.provenance.reference_sha256)}</code></dd>
      <dt>Source time</dt><dd>{formatTimestamp(state.source_timestamp_ns)}</dd></dl>
     <JsonView value={state.last_event??{status:'AWAITING_FIRST_ROW'}} label="Message receipt"/>
    </Panel>}

   {(section === 'Market Depth' || section === 'Historical Replay') && <div className="depth-workbench"><div className="primary-column"><div className="inline-controls"><button aria-label="Pause visualization" aria-pressed={visualPaused} onClick={() => { visualPausedRef.current = !visualPaused; setVisualPaused(!visualPaused); }}>{visualPaused ? 'Resume visual' : 'Pause visual'}</button><span className="muted">{visualPaused ? 'Display frozen' : 'Following updates'}</span></div><Landscape history={history} fallback={fallback}/>{section === 'Market Depth' ? <Panel title="Cumulative depth" eyebrow="DEPTH PROFILE"><DepthChart state={state}/></Panel> : <EventTape history={history}/>}</div><div className="secondary-column"><OrderBook state={state} compact/><Panel title="Provenance" eyebrow="SOURCE"><div className="integrity-item"><span>Origin</span><b>{state.origin}</b></div><div className="integrity-item"><span>{live ? 'Revision' : 'Position'}</span><b>{live ? `${state.revision || '0'} (${state.feed.messages ?? 0} frames)` : `${state.position} / ${state.event_count}`}</b></div><div className="integrity-item"><span>Source time</span><b>{formatTimestamp(state.source_timestamp_ns)}</b></div>{state.subscribed_depth&&<div className="integrity-item"><span>Subscribed depth</span><b>{state.subscribed_depth} (CRC32 top {state.checksum_depth})</b></div>}<div className="integrity-item"><span>Data age</span><b>{formatAgeNs(state.feed.data_age_ns)}</b></div><div className="integrity-item"><span>History buffer</span><b>{history.length} / 96</b></div><JsonView value={state.provenance} label="Provenance JSON"/></Panel></div></div>}
   {section === 'Order Book' && <div className="book-workbench"><OrderBook state={state} expanded defaultView="dom"/><div className="book-side-column"><Panel title="Cumulative depth" eyebrow="DEPTH PROFILE"><DepthChart state={state}/></Panel><details className="analytical-disclosure"><summary>Liquidity concentration &amp; raw JSON</summary><ConcentrationPanel state={state}/><JsonView value={state.book} label="Exact book JSON"/><JsonView value={state.metrics} label="Exact analytics JSON"/></details></div></div>}
   {(section === 'Order Flow' || section === 'Historical Replay') && <ItchExecutions state={state}/>}
   {(section === 'Order Flow' || section === 'Historical Replay') && <ResearchPanel state={state}/>}
   {section === 'Order Flow' && <div className="flow-workbench"><EventTape history={history}/><Panel title="Flow metadata" eyebrow="EVENTS">{state.mode==='HISTORICAL_REPLAY'&&state.provenance.dataset==='terminal-authored-v2'&&typeof state.provenance.fixture_sha256==='string'&&<NativeQuoteFlow position={state.position} fixture={state.provenance.fixture_sha256}/>}<JsonView value={state.last_event ?? state.flow ?? { status: 'UNAVAILABLE' }} label="Event metadata"/><JsonView value={state.capabilities || {}} label="Capabilities"/></Panel></div>}
   {section === 'Execution Simulator' && executionView==='Native simulator' && <div className="simulation-workbench"><Panel title="Execution simulator" eyebrow="SIMULATION"><div className="simulation-label">SIMULATED</div><form onSubmit={e => { e.preventDefault(); void runSimulation(); }} className="simulation-form"><label>Algorithm<select aria-label="Execution algorithm" value={algorithm} onChange={e => setAlgorithm(e.target.value)}><option>TWAP</option><option>VWAP</option><option>POV</option></select></label><label>Side<select value={simulationSide} onChange={e=>setSimulationSide(e.target.value)}><option value="buy">Buy</option><option value="sell">Sell</option></select></label><label>Quantity (lots)<input aria-label="Simulation quantity" value={quantity} onChange={e => setQuantity(e.target.value)} inputMode="numeric" maxLength={7}/></label><label>Available lots (optional)<input value={simulationLiquidity} onChange={e=>setSimulationLiquidity(e.target.value)} inputMode="numeric" maxLength={7}/></label><label>Slices<input aria-label="Simulation slices" type="number" value={slices} min={1} max={16} onChange={e => setSlices(Number(e.target.value))}/></label> {algorithm!=='TWAP'&&<label>{algorithm==='VWAP'?'Slice weights':'Observed lots per slice'} (optional)
   <input value={simulationVolumes} onChange={e=>setSimulationVolumes(e.target.value)} maxLength={320} placeholder="1, 2, 3, 4, 5"/>
  </label>}
  {algorithm==='POV'&&simulationVolumes.trim()!==''&&<>
   <label>Participation numerator<input value={participationNumerator} onChange={e=>setParticipationNumerator(e.target.value)} inputMode="numeric" maxLength={19}/></label>
   <label>Participation denominator<input value={participationDenominator} onChange={e=>setParticipationDenominator(e.target.value)} inputMode="numeric" maxLength={19}/></label>
  </>}
  <label>Fee / rebate (ticks/lot)<input value={simulationFee} onChange={e=>setSimulationFee(e.target.value)} inputMode="decimal" maxLength={12}/></label>
 <button className="primary-button" disabled={busy} type="submit">{busy ? 'Running…' : 'Run simulation'}</button></form></Panel><Panel title="Simulation output" eyebrow="RESULT">{simulation ? <><div className="simulation-result" data-testid="simulation-result"><SimulationSummary value={simulation}/><JsonView value={simulation} label="Exact simulation JSON"/></div><button onClick={() => download(simulation, 'gig-simulated-research.json')}>Export JSON ↓</button></> : <div className="empty-state">Configure parameters and run a simulation.</div>}</Panel></div>}
   {section === 'Execution Simulator' && executionView==='Almgren-Chriss & L3 TCA' && <OptionalBoundary><AlmgrenChrissPanel /></OptionalBoundary>}
   {(['Market Depth', 'Historical Replay', 'Order Flow'].includes(section)||section==='Research & Validation'&&researchView==='3D laboratory') && <OptionalBoundary><Suspense fallback={<p role="status">Loading 3D studio…</p>}><ResearchLab history={history} defaultOpen={section==='Market Depth'||section==='Research & Validation'} sourceStatus={visualPaused ? 'PARENT_DISPLAY_PAUSED' : transport === 'CONNECTED' ? state?.feed.state : transport}/></Suspense></OptionalBoundary>}
   {section === 'Execution Simulator' && executionView==='Offline paper sandbox' && <OptionalBoundary><Suspense fallback={<p role="status">Loading paper sandbox…</p>}><PaperSandbox /></Suspense></OptionalBoundary>}
   {section === 'Execution Simulator' && executionView==='Disabled paper boundary' && <OptionalBoundary><Suspense fallback={<p role="status">Loading paper boundary…</p>}><PaperProvider /></Suspense></OptionalBoundary>}
   {section === 'Research & Validation' && researchView==='Model scenarios' && <OptionalBoundary><Suspense fallback={<p role="status">Loading model surface…</p>}><ModelSurface /></Suspense></OptionalBoundary>}
   {section === 'Research & Validation' && researchView==='Microstructure Lab' && <OptionalBoundary><MicrostructureLabPanel /></OptionalBoundary>}
   {section === 'Research & Validation' && researchView==='Validation & evidence' && <div className="validation-workbench"><Panel title="Dataset catalog" eyebrow="VALIDATION"><JsonView value={catalog || { status: 'UNAVAILABLE' }} label="Catalog JSON"/><button onClick={() => void request('/catalog').then(setCatalog).catch(e => setError(e.message))}>Refresh catalog</button><div className="inline-controls"><button disabled={busy || live} onClick={() => void runDiagnostic('itch')}>Validate ITCH</button><button disabled={busy || live} onClick={() => void runDiagnostic('lobster')}>Validate LOBSTER</button></div><div className="inline-controls"><button disabled={busy || live} onClick={() => void recording('save')}>Record fixture</button><button disabled={busy || live} onClick={() => void recording('verify')}>Verify replay</button><button disabled={busy || live} onClick={() => void recording('delete')}>Delete recording</button></div>{diagnostic !== null && <div data-testid="diagnostic-result"><JsonView value={diagnostic} label="Validation result"/></div>}</Panel><Panel title="Engine & provenance" eyebrow="EVIDENCE"><JsonView value={state.engine || health || {}} label="Engine metadata"/><JsonView value={state.provenance} label="Source provenance"/><button onClick={() => download({ origin: state.origin, provenance: state.provenance, metrics: state.metrics, position: state.position }, 'gig-research-snapshot.json')} disabled={!syntheticExportAllowed(state.origin)}>Export synthetic snapshot ↓</button></Panel></div>}
   {section === 'Operations' && <div className="operations-workbench"><OptionalBoundary><Suspense fallback={<p role="status">Loading equity health…</p>}><MarketHealth /></Suspense></OptionalBoundary><Panel title="Runtime diagnostics" eyebrow="SYSTEM"><div className="integrity-item"><span>Browser transport</span><Status value={transport}/></div><div className="integrity-item"><span>Provider feed</span><Status value={state.feed.state}/></div><div className="integrity-item"><span>{live ? 'Live revision' : 'Replay position'}</span><b>{live ? `${state.revision || '0'} (${state.feed.messages ?? 0} frames)` : state.position}</b></div><div className="integrity-item"><span>WebGL renderer</span><button onClick={() => setFallback(!fallback)} aria-pressed={fallback}>{fallback ? 'Use WebGL' : 'Force 2D'}</button></div><JsonView value={state.diagnostics || health || { status: 'UNAVAILABLE' }} label="Resource diagnostics"/><JsonView value={state.engine || {}} label="Engine build"/></Panel><Panel title="Governance & boundaries" eyebrow="OPERATIONS"><p className="panel-note">Observation-only workstation: no live order submission, no credential exposure, and recording remains disabled unless explicitly permitted. Synthetic replay, Level 1 equity feeds, and aggregate L2 depth remain strictly separated.</p>{(['book','trade'] as const).map(channel=>{
    const status=state.feed[channel+'_unsubscription'];
    return status==='ACKNOWLEDGED'||status==='CLOSED_WITHOUT_ACK'?<p key={channel}>Kraken {channel} unsubscription · {status==='ACKNOWLEDGED'?'acknowledged':'closed without ack'}</p>:null;
   })}<KrakenStatus value={state.feed.exchange_status_receipt}/><KrakenConnectionProbe value={state.feed.application_pong} capture={state.provenance.session_segment}/><JsonView value={state.feed} label="Feed status JSON"/><JsonView value={state.capabilities || {}} label="Capabilities JSON"/></Panel></div>}
   {!hasData && <div className="notice">No displayed depth in current source.</div>}
   </>}
   </div></div>}
  </main>
 </div>;
}
function Metric({ label, value, note, tone, exact, scale }: {
    label: string;
    value: string;
    note: string;
    tone?: string;
    exact?: Fraction | null;
    scale?: string;
}) { return <div className="metric-card"><span>{label}</span><strong className={tone ? `${tone}-text` : ''} title={fractionTitle(exact, scale)}>{value}</strong><small>{note}</small></div>; }
function Panel({ title, eyebrow, children }: {
    title: string;
    eyebrow: string;
    children: React.ReactNode;
}) { return <section className="panel"><header className="panel-header"><div><span className="eyebrow">{eyebrow}</span><h2>{title}</h2></div></header><div className="panel-content">{children}</div></section>; }
function PartialItchBoundary({state}:{state:TerminalState}){
    const capsule=partialItchCapsule(state);
    const tail=capsule?.tail??partialSourceTail(state);
    const prefix=decodedItchPrefix(state);
    if(!tail)return prefix&&<details className="source-controls"><summary>Recovered ITCH source prefix</summary>
      <dl><dt>Decoded bytes</dt><dd>{prefix.decoded_bytes}</dd><dt>Decoded SHA-256</dt><dd><code>{prefix.decoded_sha256}</code></dd></dl>
    </details>;
    return <details className="source-controls"><summary>Unfinished ITCH source frame</summary>
      <p>The replay contains whole, accepted frames. The unfinished frame awaits more source bytes.</p>
      <dl>
        <dt>Next frame offset</dt><dd>{tail.next_frame}</dd>
        <dt>Next record ordinal</dt><dd>{tail.next_ordinal}</dd>
        <dt>Unfinished bytes in the {tail.decompressed_sha256?'decompressed':'original'} source</dt><dd>{tail.residual_bytes} at offset {tail.source_offset}</dd>
        <dt>Original source SHA-256</dt><dd><code>{tail.source_sha256}</code></dd>
        {tail.decompressed_sha256&&<><dt>Decompressed source SHA-256</dt><dd><code>{tail.decompressed_sha256}</code></dd></>}
        <dt>Unfinished frame SHA-256</dt><dd><code>{tail.residual_sha256}</code></dd>
        {capsule&&<><dt>Private capsule SHA-256</dt><dd><code>{capsule.capsule_sha256}</code></dd>
         <dt>Starting checkpoint SHA-256</dt><dd><code>{capsule.checkpoint_sha256}</code></dd></>}
      </dl>
    </details>;
}
function CompletedItchBoundary({state}:{state:TerminalState}){
    const source=completedItchSource(state);
    if(!source)return null;
    return <details className="source-controls"><summary>Completed authored ITCH source</summary>
      <p>The replay is at the final state of the supplied {source.container==='binary_file'?'BinaryFile':'gzip'} container. Exchange completeness remains unavailable.</p>
      <dl><dt>Admitted source records</dt><dd>{source.source_records}</dd>
      <dt>Source SHA-256</dt><dd><code>{source.source_sha256}</code></dd>
      <dt>Capsule SHA-256</dt><dd><code>{source.capsule_sha256}</code></dd>
      <dt>Starting checkpoint SHA-256</dt><dd><code>{source.checkpoint_sha256}</code></dd></dl>
    </details>;
}
function ReplayBar({ state, control, busy }: {
    state: TerminalState;
    control: (a: string, v?: unknown) => Promise<void>;
    busy: boolean;
}) {
    const live = state.mode === 'LIVE';
    const nonReplay = state.mode !== 'HISTORICAL_REPLAY';
    const minimum = replayMinimum(state);
    const finished = state.capabilities?.itch_source_finished === true;
    const partial = state.capabilities?.itch_source_partial === true;
    const liveRev = state.revision || '0';
    const liveFrames = typeof state.feed.messages === 'number' ? state.feed.messages : 0;
    return <div className="replay-bar"><div><span className="eyebrow">{live ? 'LIVE STREAM' : finished ? 'COMPLETED' : partial ? 'PARTIAL' : 'REPLAY'}</span><b data-testid="native-position">{live ? <>Rev {liveRev} <span>· {liveFrames} frames</span></> : <>{state.position.toString().padStart(4, '0')} <span>/ {state.event_count.toString().padStart(4, '0')}</span></>}</b></div><div className="timeline-track" role="progressbar" aria-label={live ? 'Live stream active' : 'Replay progress'} aria-valuemin={minimum} aria-valuemax={live ? Math.max(1, liveFrames) : state.event_count || 1} aria-valuenow={live ? liveFrames : state.position}><span style={{ width: `${live ? (liveFrames > 0 ? 100 : 0) : replayProgress(state)}%` }}/></div><div className="replay-actions"><input type="range" aria-label="Seek replay position" min={minimum} max={state.event_count} value={state.position} disabled={busy || nonReplay || finished || partial} onChange={e => void control('seek', Number(e.target.value))}/><button aria-label="Restart replay" onClick={() => void control('restart')} disabled={busy || nonReplay || finished || partial}>Reset</button><button className="play-button" aria-label={state.playing ? 'Pause replay' : 'Play replay'} onClick={() => void control(state.playing ? 'pause' : 'play')} disabled={busy || nonReplay || finished || partial || (!state.playing && state.position>=state.event_count)}>{state.playing ? 'Ⅱ' : '▶'}</button><button aria-label="Step replay" onClick={() => void control('step')} disabled={busy || nonReplay || finished || partial || state.position>=state.event_count}>▸│</button><select aria-label="Replay speed" value={state.speed} disabled={busy || nonReplay || finished || partial} onChange={e => void control('speed', Number(e.target.value))}><option value={1}>1×</option><option value={2}>2×</option><option value={4}>4×</option><option value={8}>8×</option></select></div></div>;
}
function EventTape({ history }: {
    history: TerminalState[];
}) { return <Panel title="Observation tape" eyebrow="HISTORY"><div className="event-tape-head"><span>{history.at(-1)?.mode === 'LIVE' ? 'REVISION' : 'POSITION'}</span><span>BEST BID / ASK</span><span>ORIGIN</span></div>{history.length ? history.slice(-10).reverse().map((s, i) => <div className="event-tape-row" key={`${s.mode}-${s.revision}-${s.position}-${i}`}><span className="muted">{s.mode === 'LIVE' ? `Rev ${s.revision || '0'}` : String(s.position).padStart(4, '0')}</span><span><b className="bid-text">{price(s.book.bids[0]?.price_ticks, s.price_scale)}</b><span className="muted"> / </span><b className="ask-text">{price(s.book.asks[0]?.price_ticks, s.price_scale)}</b></span><span className="tiny-origin">{s.origin}</span></div>) : <div className="empty-state">No observations received</div>}</Panel>; }
function ResearchPanel({ state }: {
    state: TerminalState;
}) {
    const research = state.research as {
        status?: string;
        as_of_receive_ns?: string;
        trade_effective_start_receive_ns?: string|null;
        metrics?: Record<string, {
            value?: Fraction | null;
            reason?: string;
        }>;
        realized_volatility_approximate?: string;
    } | undefined;
    const read = (key: string) => { const f = research?.metrics?.[key]?.value; return f && typeof f.numerator === 'string' && typeof f.denominator === 'string' && /^-?[0-9]{1,309}$/.test(f.numerator) && /^[1-9][0-9]{0,308}$/.test(f.denominator) ? f : null; };
    const quantityScale = String(state.quantity_scale || '1');
    const signals = [['Relative spread', 'relative_spread', '1'], ['Fresh two-sided quote coverage', 'fresh_two_sided_quote_coverage', '1'], ['Time-weighted spread', 'time_weighted_spread', state.price_scale], ['Time-weighted displayed bid depth', 'time_weighted_bid_depth', quantityScale], ['Time-weighted displayed ask depth', 'time_weighted_ask_depth', quantityScale], ['Displayed order-flow imbalance', 'ofi', quantityScale], ['Matched-level replenishment', 'matched_level_replenishment', quantityScale], ['Matched-level depletion', 'matched_level_depletion', quantityScale], ['Trades / second', 'trade_intensity_per_second', '1'], ['Reported-side net quantity', 'reported_side_net_quantity', quantityScale], ['Event-sampled realized variance', 'event_sampled_realized_variance', '1'], ['Effective spread', 'effective_spread', state.price_scale]];
    return <Panel title="Causal window research" eyebrow="BOUNDED RECEIVE-TIME ANALYTICS"><div data-testid="window-analytics">{signals.map(([label, key, scale]) => <div className="integrity-item" key={key}><span>{label}</span><b title={research?.metrics?.[key]?.reason || fractionTitle(read(key), scale)}>{key === 'relative_spread' || key === 'fresh_two_sided_quote_coverage' ? percent(read(key)) : rational(read(key), scale)}</b></div>)}</div><p className="panel-note">{research?.status || 'UNAVAILABLE'} · exact descriptive window estimates. OFI is displayed-size change; matched-price quantities do not identify orders or cancellations. Volatility uses event arrivals and is not annualized. Missing or incomplete estimates remain unavailable.</p>{research?.trade_effective_start_receive_ns!==undefined&&<p className="panel-note">{research.trade_effective_start_receive_ns===null?'Trade estimates are unavailable until the source establishes an eligible trade interval.':`Trade interval begins at receive-clock ${research.trade_effective_start_receive_ns} ns.`}</p>}<JsonView value={state.research || { status: 'UNAVAILABLE', reason: 'This source does not supply a bounded L2 window' }} label="Inspect exact window metrics, coverage and methodology"/></Panel>;
}
