import type {TerminalState} from './contracts';
import {price} from './format';
import {useEffect,useRef,useState} from 'react';
import {request} from './api';

type MessageType='E'|'C'|'P'|'Q'|'B';
type Row={
 message_type:MessageType;match_number:string;stock_locate:string;ordinal:string;frame_offset:string;
 source_timestamp_ns:string;shares:string|null;order_reference:string|null;price4:string|null;
 printable:string|null;reported_side:string|null;cross_type:string|null;
 book_attribution:'SELECTED_LOCATE'|'SESSION_UNASSIGNED';native_book_committed:boolean;
};
type Receipt={schema:string;origin:string;capture:string;generation:string;complete_tape:false;
 selected_locate:string;scanned_records:string;source_records:string;rows:Row[]};
type Page=Receipt&{book_index:number;before_record:string;next_before_record:string|null};
const names={E:'Order execution',C:'Order execution with price',P:'Trade message',Q:'Cross trade',B:'Broken trade'};
function unsigned(value:unknown):value is string{
 return typeof value==='string'&&/^(0|[1-9][0-9]{0,19})$/.test(value)&&BigInt(value)<=18446744073709551615n;
}

function validReceipt(state:TerminalState,raw:unknown=state.flow,before?:number):Receipt|null{
 const packet=raw as Receipt|undefined;
 const paged=before!==undefined;
 if(!packet||packet.schema!==(paged?'gig.itch.execution_page.v1':'gig.itch.execution_receipts.v1'))return null;
 if(state.mode!=='HISTORICAL_REPLAY'||state.provider!=='authored-itch'||state.origin!=='HISTORICAL_SYNTHETIC'||
    packet.origin!==state.origin||packet.complete_tape!==false||packet.capture!==state.provenance.capture||
    packet.generation!==state.provenance.generation||packet.source_records!==String(state.position)||
    !unsigned(packet.selected_locate)||BigInt(packet.selected_locate)>65535n||
    !unsigned(packet.scanned_records)||
    !Array.isArray(packet.rows)||packet.rows.length>Math.min(40,state.position))return null;
 const scan=Number(packet.scanned_records);
 if(paged){
  const page=packet as Page;
  if(page.book_index!==state.capabilities?.selected_itch_book||page.before_record!==String(before)||
     scan<1||scan>Math.min(256,before)||packet.rows.length>scan||
     packet.rows.length<40&&scan!==Math.min(256,before)||
     page.next_before_record!==(before===scan?null:String(before-scan)))return null;
 }else if(scan!==Math.min(256,state.position))return null;
 let previousOrdinal:bigint|null=null,previousOffset:bigint|null=null;
 for(const row of packet.rows){
  if(!row||!Object.hasOwn(names,row.message_type)||typeof row.native_book_committed!=='boolean'||
     ![row.match_number,row.stock_locate,row.ordinal,row.frame_offset,row.source_timestamp_ns].every(unsigned)||
     ![row.shares,row.order_reference,row.price4].every(v=>v===null||unsigned(v))||
     ![row.printable,row.reported_side,row.cross_type].every(v=>v===null||typeof v==='string'&&/^[ -~]$/.test(v)))return null;
  if(row.book_attribution==='SELECTED_LOCATE'?row.stock_locate!==packet.selected_locate:
    row.book_attribution!=='SESSION_UNASSIGNED'||row.stock_locate!=='0'||row.message_type!=='B')return null;
  const type=row.message_type;
  if((row.price4!==null)!==['C','P','Q'].includes(type)||(row.shares!==null)!==(type!=='B')||
     (row.order_reference!==null)!==['E','C','P'].includes(type)||(row.printable!==null)!==(type==='C')||
     (row.reported_side!==null)!==(type==='P')||(row.cross_type!==null)!==(type==='Q')||
     row.native_book_committed&&type!=='E'&&type!=='C')return null;
  const ordinal=BigInt(row.ordinal),offset=BigInt(row.frame_offset);
  if(previousOrdinal!==null&&(ordinal>=previousOrdinal||offset>=previousOffset!))return null;
  previousOrdinal=ordinal;previousOffset=offset;
 }
 return packet;
}

export function ItchExecutions({state}:{state:TerminalState}){
 const latest=validReceipt(state),book=state.capabilities?.selected_itch_book;
 const scope=latest&&!state.playing&&typeof book==='number'?
  JSON.stringify([latest.capture,latest.generation,state.position,book,latest.selected_locate]):null;
 const [page,setPage]=useState<{scope:string;result:Page}|null>(null),[problem,setProblem]=useState('');
 const [busy,setBusy]=useState(false);
 const active=useRef<AbortController|null>(null);
 useEffect(()=>{
  setPage(null);setProblem('');setBusy(false);
  return()=>{active.current?.abort();active.current=null};
 },[scope]);
 const pinned=page?.scope===scope?page?.result:null;
 const packet=pinned??latest;
 if(!packet||!latest)return null;
 async function browse(before:number){
  if(!latest||!scope||typeof book!=='number'||active.current)return;
  const controller=new AbortController();active.current=controller;
  setBusy(true);setProblem('');
  try{
   const raw=await request('/research/itch-executions',{
    capture:latest.capture,generation:latest.generation,position:state.position,book_index:book,before_record:before,
   },10000,controller.signal);
   const result=validReceipt(state,raw,before) as Page|null;
   if(!result||result.selected_locate!==latest.selected_locate)throw Error('Invalid execution receipt page');
   if(!controller.signal.aborted)setPage({scope,result});
  }catch{if(!controller.signal.aborted)setProblem('Execution receipts are unavailable for this replay boundary.')}
  finally{if(active.current===controller){active.current=null;setBusy(false)}}
 }
 return <details aria-label="Authored ITCH execution source messages">
  <summary>Authored ITCH execution messages</summary>
  <p>{packet.scanned_records} {pinned?'source frames scanned':'recent source frames in scope'} for stock locate {packet.selected_locate}. Times are source intraday nanoseconds. Unassigned break records preserve raw match references.</p>
  <div className="inline-controls">
   {pinned?<><button type="button" disabled={busy} onClick={()=>setPage(null)}>Latest execution messages</button>
    <button type="button" disabled={busy||!pinned.next_before_record}
     onClick={()=>{if(pinned.next_before_record)void browse(Number(pinned.next_before_record))}}>Earlier source frames</button></>:
    <button type="button" disabled={!scope||busy||state.position===0} onClick={()=>void browse(state.position)}>Browse execution receipts</button>}
  </div>
  {busy&&<p role="status">Reading source frames…</p>}
  {problem&&<p role="alert">{problem}</p>}
  {packet.rows.length? <div role="region" aria-label="Exact ITCH execution messages" className="atlas-table-scroll" tabIndex={0}>
   <table>
    <caption>Newest receipts first · bounded authored source · no aggressor inference</caption>
    <thead><tr><th scope="col">Frame</th><th scope="col">Source time</th><th scope="col">Message</th>
     <th scope="col">Match</th><th scope="col">Shares</th><th scope="col">Source price</th><th scope="col">Source scope</th></tr></thead>
    <tbody>{packet.rows.map(row=><tr key={row.ordinal}>
     <th scope="row">{row.ordinal}</th><td>{row.source_timestamp_ns}</td><td>{names[row.message_type]}</td>
     <td>{row.match_number}</td><td>{row.shares??'Unavailable'}</td>
     <td>{row.price4===null?'Unavailable':price(row.price4,'10000')}</td>
     <td><details><summary>{row.book_attribution==='SESSION_UNASSIGNED'?'Unassigned session break':row.native_book_committed?'Native book committed':'Source observation'}</summary>
      <dl><dt>Frame offset</dt><dd>{row.frame_offset}</dd><dt>Order reference</dt><dd>{row.order_reference??'Unavailable'}</dd>
       <dt>Source side code</dt><dd>{row.reported_side??'Unavailable'}</dd><dt>Printable code</dt><dd>{row.printable??'Unavailable'}</dd>
       <dt>Cross code</dt><dd>{row.cross_type??'Unavailable'}</dd></dl>
     </details></td>
    </tr>)}</tbody>
   </table>
  </div>: <p role="status">No execution-related records in the retained scope.</p>}
 </details>;
}
