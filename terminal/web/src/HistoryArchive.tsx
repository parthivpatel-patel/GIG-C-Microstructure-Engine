import {DatasetLab} from './DatasetLab';
import {Candlesticks} from './EquityPanels';
import type {Bar} from './EquityPanels';
import {useEffect,useRef,useState} from 'react';
import {request} from './api';

type Revision={revision:string;symbol:string;timeframe:string;retained_at_unix:number};
type Snapshot={revision:string;snapshot:{schema:string;symbol:string;timeframe:string;state:string;
 source?:{origin:string;feed:string;adjustment:string;received_at:string};bars:Bar[]};
 analysis:{source_revision:string;risk:unknown}};
const digest=(value:unknown):value is string=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);

export function HistoryArchive({symbol}:{symbol:string}){
 const [rows,setRows]=useState<Revision[]>([]);
 const [available,setAvailable]=useState(false);
 const [message,setMessage]=useState('Checking owner-private storage…');
 const [problem,setProblem]=useState(false);
 const [busy,setBusy]=useState(false);
 const [selected,setSelected]=useState<Snapshot|null>(null);
 const [start,setStart]=useState('2024-01-01'),[end,setEnd]=useState('2024-01-10');
 const [timeframe,setTimeframe]=useState('1Day');
 const active=useRef<AbortController|null>(null);

 async function refresh(signal:AbortSignal){
  const response=await request<{schema:string;revisions:Revision[]}>('/stocks/history-store',undefined,10000,signal);
  if(!response||response.schema!=='gig.history.store.v1'||!Array.isArray(response.revisions)||
     response.revisions.length>32||new Set(response.revisions.map(row=>row?.revision)).size!==response.revisions.length||
     response.revisions.some(row=>!row||!digest(row.revision)||typeof row.symbol!=='string'||
      !/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(row.symbol)||
      !['1Day','1Hour','1Min'].includes(row.timeframe)||
      typeof row.retained_at_unix!=='number'||!Number.isFinite(row.retained_at_unix)||row.retained_at_unix<0))
   throw Error('Invalid storage contract');
  if(signal.aborted)return;
  setRows(response.revisions);setAvailable(true);
  setMessage('Private immutable snapshots · 7-day access expiry · maximum 32 revisions.');
 }

 async function perform(work:(signal:AbortSignal)=>Promise<void>,onFailure?:()=>void){
  active.current?.abort();
  const controller=new AbortController();
  active.current=controller;
  setSelected(null);setBusy(true);setProblem(false);
  try{await work(controller.signal);}
  catch(error){
   if(active.current===controller&&!controller.signal.aborted){
    onFailure?.();setProblem(true);
    setMessage(error instanceof Error?error.message:'Private snapshot storage is unavailable.');
   }
  }finally{
   if(active.current===controller){active.current=null;setBusy(false);}
  }
 }
 const clearArchive=()=>{setRows([]);setAvailable(false);};
 const refreshArchive=()=>perform(refresh,clearArchive);
 useEffect(()=>{
  void refreshArchive();
  return()=>{active.current?.abort();active.current=null;};
 },[]);

 const mutate=(body:unknown)=>perform(async signal=>{
  await request('/stocks/history-store',body,30000,signal);
  if(signal.aborted)return;
  // The archive must be read again after any accepted mutation.
  clearArchive();
  await refresh(signal);
 });
 const inspect=(revision:Revision)=>perform(async signal=>{
  const packet=await request<Snapshot>('/stocks/history-store?revision='+encodeURIComponent(revision.revision),undefined,10000,signal);
  if(!packet||packet.revision!==revision.revision||packet.analysis?.source_revision!==revision.revision||
     packet.snapshot?.schema!=='gig.backend.history.v2'||packet.snapshot.symbol!==revision.symbol||
     packet.snapshot.timeframe!==revision.timeframe||!Array.isArray(packet.snapshot.bars)||packet.snapshot.bars.length>256)
   throw Error('Pinned revision mismatch');
  if(!signal.aborted){setSelected(packet);setMessage('Opened retained revision '+revision.revision.slice(0,8)+'.');}
 });
 const ingest=()=>perform(async signal=>{
  const packet=await request<{revision:string;pages:number;has_more:boolean}>(
   '/stocks/history-ingest',{symbol,start,end,timeframe,max_pages:4},30000,signal);
  if(signal.aborted)return;
  clearArchive();
  await refresh(signal);
  if(!signal.aborted&&packet&&digest(packet.revision)&&Number.isInteger(packet.pages)&&
     packet.pages>=1&&packet.pages<=4&&typeof packet.has_more==='boolean')
   setMessage(`Stored ${symbol} revision ${packet.revision}. ${packet.pages} pages received${packet.has_more?' with more advertised':''}.`);
 });

 return <details className="atlas-history-archive"><summary>Private historical snapshot archive</summary>
  <p role={problem?'alert':'status'}>{busy?'Reading or updating private snapshot storage…':message}</p>
  <button disabled={busy} onClick={()=>void refreshArchive()}>Refresh retained revisions</button>
  {available&&<>
   <details><summary>Ingest an explicitly permitted historical interval</summary>
    <p>IEX · raw adjustments · at most four pages and 256 bars. The current stock cache remains separate.</p>
    <form className="inline-controls" onSubmit={event=>{event.preventDefault();void ingest();}}>
     <label>Start date<input aria-label="History start date" required type="date" value={start} onChange={event=>setStart(event.target.value)}/></label>
     <label>End date<input aria-label="History end date" required type="date" value={end} onChange={event=>setEnd(event.target.value)}/></label>
     <label>Timeframe<select aria-label="History ingestion timeframe" value={timeframe} onChange={event=>setTimeframe(event.target.value)}>
      <option>1Day</option><option>1Hour</option><option>1Min</option>
     </select></label>
     <button disabled={busy||!start||!end||start>end}>Ingest permitted historical interval</button>
    </form>
   </details>
   <div className="inline-controls">
    <button disabled={busy} onClick={()=>void mutate({action:'backup'})}>Create private backup</button>
    <button disabled={busy} onClick={()=>{if(confirm('Replace retained private revisions with the verified backup?'))void mutate({action:'restore',confirm:'REPLACE_PRIVATE_REVISIONS'});}}>Restore private backup</button>
    <button disabled={busy} onClick={()=>void mutate({action:'delete_backup'})}>Delete private backup</button>
   </div>
   <button disabled={busy} onClick={()=>void mutate({action:'save',symbol})}>Save accepted {symbol} history snapshot</button>
   <div className="atlas-table-scroll" tabIndex={0} role="region" aria-label="Private historical revisions">
    <table><caption>Explicitly retained snapshots</caption>
     <thead><tr><th scope="col">Instrument</th><th scope="col">Timeframe</th><th scope="col">Content revision</th><th scope="col">Action</th></tr></thead>
     <tbody>{rows.map(row=><tr key={row.revision}>
      <th scope="row">{row.symbol}</th><td>{row.timeframe}</td><td><code>{row.revision}</code></td>
      <td><button disabled={busy} onClick={()=>void inspect(row)}>Inspect snapshot {row.revision.slice(0,8)}</button>
       <button disabled={busy} onClick={()=>void mutate({action:'delete',revision:row.revision})}>Delete snapshot {row.revision.slice(0,8)}</button></td>
     </tr>)}</tbody>
    </table>
   </div>
   <DatasetLab rows={rows}/>
   {selected&&<section data-testid="pinned-history">
    <h3>Immutable snapshot · {selected.snapshot.symbol} · {selected.snapshot.timeframe}</h3>
    <p>{selected.snapshot.state} · revision {selected.revision}</p>
    <Candlesticks bars={selected.snapshot.bars} source={{symbol:selected.snapshot.symbol,...selected.snapshot.source}}/>
    <details><summary>Risk and source evidence for this exact revision</summary><pre>{JSON.stringify(selected,null,2)}</pre></details>
   </section>}
  </>}
 </details>;
}
