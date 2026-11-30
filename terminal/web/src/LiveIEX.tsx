import {useEffect,useRef,useState} from 'react';
import {request} from './api';
import {validateMarketState} from './marketContract';
import type {Feed} from './LiveMarket';

export function LiveIEX({symbol}:{symbol:string}){
 const [expanded,setExpanded]=useState(false),[feed,setFeed]=useState<Feed|null>(null);
 const [error,setError]=useState(''),[busy,setBusy]=useState(false);
 const scope=useRef<AbortController|null>(null),poll=useRef<AbortController|null>(null),command=useRef<AbortController|null>(null);

 useEffect(()=>{
  if(!expanded)return;
  const owner=new AbortController();
  scope.current=owner;
  setFeed(null);setError('');setBusy(false);
  async function refresh(){
   if(owner.signal.aborted||poll.current||command.current)return;
   const read=new AbortController();
   poll.current=read;
   try{
    const value=validateMarketState(await request('/stocks/live',undefined,10000,read.signal),false);
    if(!owner.signal.aborted&&!read.signal.aborted){setFeed(value);setError('')}
   }catch{
    if(!owner.signal.aborted&&!read.signal.aborted){setFeed(null);setError('IEX stream status unavailable.')}
   }finally{if(poll.current===read)poll.current=null}
  }
  void refresh();
  const timer=setInterval(()=>void refresh(),5000);
  return()=>{
   owner.abort();
   if(scope.current===owner){
    poll.current?.abort();poll.current=null;
    command.current?.abort();command.current=null;
    scope.current=null;
   }
   clearInterval(timer);
  };
 },[expanded,symbol]);

 async function act(action:'start'|'stop'){
  const owner=scope.current;
  if(!owner||owner.signal.aborted||command.current||action==='start'&&!feed?.readiness.ready)return;
  poll.current?.abort();poll.current=null;
  const active=new AbortController();
  command.current=active;
  setBusy(true);setError('');
  try{
   const value=validateMarketState(await request('/stocks/live',action==='start'?{action,symbols:[symbol]}:{action},10000,active.signal),false);
   if(!owner.signal.aborted&&!active.signal.aborted)setFeed(value);
  }catch(failure){
   if(!owner.signal.aborted&&!active.signal.aborted){
    setFeed(null);setError(failure instanceof Error?failure.message:'IEX stream action unavailable.');
   }
  }finally{
   if(command.current===active)command.current=null;
   if(!owner.signal.aborted&&!active.signal.aborted)setBusy(false);
  }
 }
 const generation=feed?.generation;
 const rows=feed&&feed.readiness.retained_observation_scope_current!==false?
  feed.observations.filter(row=>row.symbol===symbol&&row.generation===generation):[];
 return <details className="panel" onToggle={event=>setExpanded(event.currentTarget.open)}>
  <summary>Permission-gated IEX Level 1 stream</summary>
  {expanded&&<div className="panel-content">
   <p>Single-venue IEX quotes and trades. Starting replaces the existing equity subscription.</p>
   <p role="status">{feed?.state??(error?'Status unavailable':'Checking configuration')} · {feed?.phase} {feed?.reason??feed?.readiness.reason}</p>
   {error&&<p role="alert">{error}</p>}
   <div className="inline-controls">
    <button disabled={busy||!feed?.readiness.ready} onClick={()=>void act('start')}>Start authorized IEX stream for {symbol}</button>
    <button disabled={busy} onClick={()=>void act('stop')}>Stop stock stream</button>
   </div>
   {rows.map(row=><article key={row.kind}><h3>{row.symbol} · {row.kind} · {row.state}</h3><p>{row.timestamp}</p>
    <dl>{Object.entries(row.data).map(([key,value])=><div key={key}><dt>{key.replaceAll('_',' ')}</dt><dd>{value}</dd></div>)}</dl>
   </article>)}
   {!rows.length&&<p>No accepted observations for {symbol}.</p>}
  </div>}
 </details>;
}
