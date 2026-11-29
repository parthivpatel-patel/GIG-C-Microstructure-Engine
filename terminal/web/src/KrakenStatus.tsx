type Advisory={event_id:string;title:string;affected_services:string[]};
type Maintenance=Advisory&{phase:string;expected_start_utc:string;expected_end_utc:string|null};
type Incident=Advisory&{incident_status:string;impact:string;started_at_utc:string};
type StatusReceipt={
 schema:'gig.kraken.exchange_status_receipt.v1';origin:'LIVE_OBSERVED';system:string;
 capture:string;local_generation:string;connection_id:string;received_at_ns:string;
 source_sha256:string;sha256:string;current_connection:boolean;
 upcoming_maintenance:Maintenance[]|null;emergency:Incident[]|null;
};
const exact=(value:unknown)=>typeof value==='string'&&/^(0|[1-9][0-9]{0,19})$/.test(value)&&BigInt(value)<=18446744073709551615n;
const digest=(value:unknown)=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
const text=(value:unknown,limit:number)=>typeof value==='string'&&value.length>0&&value.length<=limit;
const stamp=(value:unknown):value is string=>text(value,40)&&Number.isFinite(Date.parse(value as string));
function admit(raw:unknown):StatusReceipt|null{
 const receipt=raw as StatusReceipt;
 if(!receipt||receipt.schema!=='gig.kraken.exchange_status_receipt.v1'||receipt.origin!=='LIVE_OBSERVED'||
    !['online','cancel_only','maintenance','post_only'].includes(receipt.system)||
    !text(receipt.capture,128)||!exact(receipt.local_generation)||!exact(receipt.connection_id)||
    !exact(receipt.received_at_ns)||!digest(receipt.source_sha256)||!digest(receipt.sha256)||
    typeof receipt.current_connection!=='boolean')return null;
 const advisories=(rows:unknown):rows is Advisory[]=>Array.isArray(rows)&&rows.length<=16&&
  new Set(rows.map(row=>row?.event_id)).size===rows.length&&rows.every(row=>row&&exact(row.event_id)&&
   text(row.title,512)&&Array.isArray(row.affected_services)&&row.affected_services.length<=16&&
   row.affected_services.every((service:unknown)=>text(service,64)));
 const {upcoming_maintenance:windows,emergency:incidents}=receipt;
 if((windows===null)!==(incidents===null)||windows!==null&&(!advisories(windows)||windows.some(window=>
    !stamp(window.expected_start_utc)||window.expected_end_utc!==null&&!stamp(window.expected_end_utc)||!text(window.phase,64)))||
    incidents!==null&&(!advisories(incidents)||incidents.some(incident=>
     !stamp(incident.started_at_utc)||!text(incident.impact,64)||!text(incident.incident_status,64))))return null;
 return receipt;
}

export function KrakenStatus({value}:{value:unknown}){
 if(value===undefined)return null;
 const receipt=admit(value);
 if(!receipt)return <p role="status">Kraken exchange status receipt unavailable.</p>;
 return <details>
  <summary>Kraken exchange status · {receipt.system.replaceAll('_',' ')} · {receipt.current_connection?'current connection':'last received'}</summary>
  <p>Receive clock {receipt.received_at_ns} ns · connection <code>{receipt.connection_id}</code> · local generation {receipt.local_generation}.</p>
  {receipt.upcoming_maintenance===null?<p>This status receipt did not include a maintenance or incident list.</p>:<>
   <h3>Scheduled maintenance</h3>
   {receipt.upcoming_maintenance.length?<ul>{receipt.upcoming_maintenance.map(window=><li key={window.event_id}>
    {window.title} · {window.phase} · <time dateTime={window.expected_start_utc}>{window.expected_start_utc}</time>
    {window.expected_end_utc&&<> to <time dateTime={window.expected_end_utc}>{window.expected_end_utc}</time></>} · {window.affected_services.join(', ')}
   </li>)}</ul>:<p>No windows in this receipt.</p>}
   <h3>Reported incidents</h3>
   {receipt.emergency?.length?<ul>{receipt.emergency.map(incident=><li key={incident.event_id}>
    {incident.title} · {incident.incident_status} · {incident.impact} · <time dateTime={incident.started_at_utc}>{incident.started_at_utc}</time> · {incident.affected_services.join(', ')}
   </li>)}</ul>:<p>No incidents in this receipt.</p>}
  </>}
  <p>Original status frame <code>{receipt.source_sha256}</code></p>
 </details>;
}


type Pong={schema:string;origin:string;capture:string;request_id:string;sent_monotonic_ns:string;
 received_monotonic_ns:string;round_trip_ns:string;time_in_ns:string|null;time_out_ns:string|null;
 source_sha256:string;market_data_freshness_established:false};

export function KrakenConnectionProbe({value,capture}:{value:unknown;capture:unknown}){
 if(value===undefined)return null;
 const pong=value as Pong;
 if(!pong||pong.schema!=='gig.kraken.application_pong.v1'||pong.origin!=='LIVE_OBSERVED'||
    typeof capture!=='string'||pong.capture!==capture||!/^kraken:\d+:\d+$/.test(capture)||
    !exact(pong.request_id)||BigInt(pong.request_id)<1000000000n||BigInt(pong.request_id)>2147483647n||
    !exact(pong.sent_monotonic_ns)||!exact(pong.received_monotonic_ns)||!exact(pong.round_trip_ns)||
    BigInt(pong.received_monotonic_ns)-BigInt(pong.sent_monotonic_ns)!==BigInt(pong.round_trip_ns)||
    !digest(pong.source_sha256)||pong.market_data_freshness_established!==false||
    (pong.time_in_ns===null)!==(pong.time_out_ns===null)||
    pong.time_in_ns!==null&&(!exact(pong.time_in_ns)||!exact(pong.time_out_ns)||BigInt(pong.time_out_ns!)<BigInt(pong.time_in_ns)))
  return <p role="status">Kraken application ping receipt unavailable.</p>;
 return <details>
  <summary>Kraken application ping · {pong.round_trip_ns} ns round trip</summary>
  <p>Local capture {capture} · request {pong.request_id}. Market-data freshness is evaluated separately.</p>
  {!!pong.time_in_ns&&<p>Provider receive time {pong.time_in_ns} ns · send time {pong.time_out_ns} ns.</p>}
  <p>Original response <code>{pong.source_sha256}</code></p>
 </details>;
}
