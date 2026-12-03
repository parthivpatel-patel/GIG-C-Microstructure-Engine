import {ArrowIcon} from './WorkspaceIcon';
import { useState, useEffect } from 'react';
import { request, readDirectoryStatus } from './api';
import { validateMarketState } from './marketContract';
import type { DirectoryStatus } from './directoryContract';
import { validateDirectoryStatus } from './directoryContract';
import type { Feed } from './LiveMarket';
export default function ResearchDesk({ selected, onOpen, onNavigate, nativeOrigin }: {
    nativeOrigin: string;
    selected: string;
    onOpen: (s: string) => void;
    onNavigate: (s: 'Securities Universe' | 'Live Markets' | 'Multi-Stock Comparison' | 'Historical Replay') => void;
}) {
    const [watch, setWatch] = useState<string[]>([]), [feed, setFeed] = useState<Feed | null>(null), [directory, setDirectory] = useState<DirectoryStatus | null>(null), [error, setError] = useState('');
    useEffect(()=>{
        const controller=new AbortController();
        const {signal}=controller;
        let timer:ReturnType<typeof setTimeout>|undefined;
        try {
            const company=JSON.parse(localStorage.getItem('gig.stock.watch.v1')||'[]');
            const market=JSON.parse(localStorage.getItem('gig.iex.watch.v1')||'[]');
            const symbols=[...(Array.isArray(company)?company:[]),...(Array.isArray(market)?market:[])];
            setWatch([...new Set(symbols)].filter((symbol):symbol is string=>
                typeof symbol==='string'&&/^[A-Z][A-Z0-9.-]{0,13}$/.test(symbol),
            ).slice(0,20));
        }catch{}
        const refreshFeed=async()=>{
            try{
                const fresh=validateMarketState(await request('/stocks/live',undefined,5000,signal));
                if(signal.aborted)return;
                setFeed(fresh.readiness.retained_observation_scope_current===false?null:fresh);
                setError(fresh.readiness.retained_observation_scope_current===false?'Equity observation scope is unavailable.':'');
            }catch{
                if(!signal.aborted){setFeed(null);setError('Equity feed status unavailable');}
            }
        };
        const refreshDirectory=async()=>{
            try{
                const status=validateDirectoryStatus(await readDirectoryStatus(signal));
                if(!signal.aborted)setDirectory(status);
            }catch{if(!signal.aborted)setDirectory(null);}
        };
        const load=async()=>{
            await Promise.all([refreshFeed(),refreshDirectory()]);
            if(!signal.aborted)timer=setTimeout(()=>void load(),5000);
        };
        void load();
        return()=>{controller.abort();clearTimeout(timer);};
    },[]);
    return <section className="research-desk" aria-label="Research command desk">
 <div className="desk-body"><section className="desk-watch"><header><h3>Watchlist</h3><div className="inline-controls"><button onClick={()=>onOpen(selected)}>Open {selected} <ArrowIcon/></button><button onClick={()=>onNavigate('Live Markets')}>Live Markets</button></div></header>{watch.length?<div className="atlas-table-scroll" tabIndex={0} role="region" aria-label="Watchlist quotes"><table className="watchlist-table"><caption className="sr-only">Saved securities and available quotes</caption><thead><tr><th scope="col">Symbol</th><th scope="col">Bid / Ask</th><th scope="col">Status</th><th scope="col">Action</th></tr></thead><tbody>{watch.map(s=>{const q=feed?.observations.find(r=>r.symbol===s&&r.kind==='quote');return <tr key={s}><th scope="row">{s}</th><td>{q?`${q.data.bid} / ${q.data.ask}`:'—'}</td><td><span className="tag">{q?.state||'UNAVAILABLE'}</span>{q&&<small>{q.timestamp}</small>}</td><td><button onClick={()=>onOpen(s)}>Inspect <ArrowIcon/></button></td></tr>})}</tbody></table></div>:<div className="desk-empty"><p>No saved securities yet. Save symbols from Stock Intelligence or Live Markets.</p><button onClick={()=>onOpen(selected)}>Open {selected}</button></div>}</section>
 <aside className="desk-session"><h3>Sources</h3><dl><div><dt>Equity feed</dt><dd>{feed?.readiness.ready?feed.state:'Not configured'}</dd></div><div><dt>Directory</dt><dd>{directory?.actual_official_count?`${directory.actual_official_count.toLocaleString()} listings`:directory?.asset_reference?.accepted_count?`${directory.asset_reference.accepted_count.toLocaleString()} assets`:'Unavailable'}</dd></div><div><dt>Book origin</dt><dd data-testid="origin-label">{nativeOrigin}</dd></div><div><dt>Recording</dt><dd>Disabled</dd></div></dl></aside></div>
 <div className="desk-workflows">{[['Securities Universe','Directory & listings','Securities Universe'],['Live Markets','IEX Level 1 quotes & trades','Live Markets'],['Multi-Stock Comparison','Cross-symbol metrics & 3D','Multi-Stock Comparison'],['Historical Replay','Deterministic L3/L2 replay','Historical Replay']].map(([title,description,target])=><button key={title} onClick={()=>onNavigate(target as Parameters<typeof onNavigate>[0])}><strong>{title}</strong><small>{description}</small><i aria-hidden="true"><ArrowIcon/></i></button>)}</div>{error&&<p role="status">{error}</p>}
 </section>;
}
