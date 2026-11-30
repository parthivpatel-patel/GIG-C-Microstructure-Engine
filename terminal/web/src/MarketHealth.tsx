import {useEffect,useState} from 'react';
import {request} from './api';

type Health={
 schema:'gig.iex.live_health.v1';provider_requested:false;state:string;phase:string;reason:string|null;
 generation:number;connection_count:number;accepted_observations:number;retention_evictions:number;
 durable_observations:{enabled:boolean;reason?:string;records?:number;logical_payload_bytes?:number;retention_seconds?:number};
 symbol_health:Record<string,{state:string;retained_current_generation:number}>;
 channel_health?:Record<string,{quotes:string;trades:string;bars:string}>;
};
const count=(v:unknown):v is number=>typeof v==='number'&&Number.isSafeInteger(v)&&v>=0;
function admit(raw:unknown):Health{
 const data=raw as Health,durable=data?.durable_observations;
 const invalid=()=>{throw Error('Invalid equity health receipt')};
 if(data?.schema!=='gig.iex.live_health.v1'||data.provider_requested!==false||
    typeof data.state!=='string'||typeof data.phase!=='string'||
    data.reason!==null&&typeof data.reason!=='string'||
    ![data.generation,data.connection_count,data.accepted_observations,data.retention_evictions].every(count)||
    !durable||typeof durable.enabled!=='boolean'||!data.symbol_health||
    typeof data.symbol_health!=='object'||Array.isArray(data.symbol_health))invalid();
 if(durable.enabled&&(!count(durable.records)||durable.records>10000||
    !count(durable.logical_payload_bytes)||durable.logical_payload_bytes>16*1024*1024||
    !count(durable.retention_seconds)||durable.retention_seconds<1||durable.retention_seconds>86400))invalid();
 const rows=Object.entries(data.symbol_health);
 if(rows.length>4||rows.some(([symbol,row])=>! /^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(symbol)||
    !row||!['LIVE','SIMULATED','STALE','WAITING_OR_UNAVAILABLE'].includes(row.state)||
    !count(row.retained_current_generation)||row.retained_current_generation>256))invalid();
 if(data.channel_health!==undefined){
  const channels=data.channel_health;
  if(!channels||typeof channels!=='object'||Array.isArray(channels)||Object.keys(channels).length!==rows.length||
     rows.some(([symbol])=>!channels[symbol]||Object.keys(channels[symbol]).sort().join(',')!=='bars,quotes,trades'||
      Object.values(channels[symbol]).some(value=>!['LIVE','SIMULATED','STALE','WAITING_OR_UNAVAILABLE','NOT_SUBSCRIBED'].includes(value))))invalid();
 }
 return data;
}

export default function MarketHealth(){
 const [snapshot,setSnapshot]=useState<{value:Health;received:string}|null>(null);
 const [error,setError]=useState(''),[revision,setRevision]=useState(0),[pending,setPending]=useState(true);
 useEffect(()=>{
  const controller=new AbortController();
  setPending(true);setError('');
  void request('/stocks/live-health',undefined,10000,controller.signal).then(raw=>{
   if(!controller.signal.aborted)setSnapshot({value:admit(raw),received:new Date().toISOString()});
  }).catch(()=>{
   if(!controller.signal.aborted){setSnapshot(null);setError('Equity feed health is unavailable.')}
  }).finally(()=>{if(!controller.signal.aborted)setPending(false)});
  return()=>controller.abort();
 },[revision]);
 const data=pending?null:snapshot?.value;
 return <section className="panel" aria-label="Equity feed operations" aria-busy={pending}>
  <header className="panel-header"><h2>Equity feed operations</h2>
   <button disabled={pending} onClick={()=>setRevision(n=>n+1)}>Refresh equity health</button>
  </header>
  <div className="panel-content">
   {pending&&<p role="status">Reading equity feed health…</p>}
   {error&&<p role="alert">{error}</p>}
   {data&&snapshot&&<>
    <p>Read-only status received <time dateTime={snapshot.received}>{snapshot.received}</time>.</p>
    <p>Transport {data.state} · phase {data.phase} · {data.reason||'No reported source error'}</p>
    <p>Source opens {data.connection_count} · generation {data.generation} · accepted {data.accepted_observations} · retention evictions {data.retention_evictions}</p>
    <p>Durable observations {data.durable_observations.enabled?
      `${data.durable_observations.records} historical records · ${data.durable_observations.logical_payload_bytes} payload bytes · ${data.durable_observations.retention_seconds}s retention`:
      `disabled · ${data.durable_observations.reason||'not configured'}`}.</p>
    {Object.keys(data.symbol_health).length?<div className="table-scroll" tabIndex={0} role="region" aria-label="IEX subscription status">
     <table><caption>Per-symbol status at receipt time</caption><thead><tr>
      <th scope="col">Symbol</th><th scope="col">Status</th><th scope="col">Retained observations in this generation</th>
      {data.channel_health&&<><th scope="col">Quotes</th><th scope="col">Trades</th><th scope="col">Minute bars</th></>}
     </tr></thead><tbody>{Object.entries(data.symbol_health).map(([symbol,row])=><tr key={symbol}>
      <th scope="row">{symbol}</th><td>{row.state}</td><td>{row.retained_current_generation}</td>
      {data.channel_health&&(['quotes','trades','bars'] as const).map(channel=><td key={channel}>{data.channel_health?.[symbol][channel].replaceAll('_',' ')}</td>)}
     </tr>)}</tbody></table>
    </div>:<p role="status">No equity subscriptions are active.</p>}
   </>}
  </div>
 </section>;
}
