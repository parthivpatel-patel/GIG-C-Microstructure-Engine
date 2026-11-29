import {useState} from 'react';
import {parseBoundedOfflineJson} from './offlineJson';
import {useScopedCalculation} from './useScopedCalculation';

const hash=(v:unknown):v is string=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
const uint=(v:unknown):bigint=>{
 if(typeof v!=='string'||!/^(0|[1-9][0-9]{0,19})$/.test(v)||BigInt(v)>18446744073709551615n)
  throw Error('Invalid ITCH context counter');
 return BigInt(v);
};
type Row={message_type:string;frame_offset:string;ordinal:string;stock_locate:string;tracking_number:string;source_timestamp_ns:string};
type Report={schema:string;source:{source_sha256:string;session_date:string|null;first_frame:string;first_ordinal:string};
 capture_bytes:string;accepted_records:string;framed_records:string;consumed_bytes:string;consumed_sha256:string;
 full_l3_complete:false;native_replay_eligible:false;input_complete:boolean;session_complete:boolean;
 error:null|{field:string;offset:string};recent_records:Row[];
 container?:{profile:string;container_sha256:string;container_bytes:string;decoded_sha256:string;
             decoded_bytes:string;member_trailer_verified:true;members?:string;
             verified_member_boundaries?:{compressed_end:string;decompressed_end:string;
              compressed_sha256?:string;decompressed_sha256?:string}[]}};

function admit(raw:unknown):Report{
 const r=raw as Report;
 if(!r||r.schema!=='gig.itch.observed_context.v1'||!hash(r.source?.source_sha256)||!hash(r.consumed_sha256)||
    r.full_l3_complete!==false||r.native_replay_eligible!==false||typeof r.input_complete!=='boolean'||
    typeof r.session_complete!=='boolean'||!Array.isArray(r.recent_records)||r.recent_records.length>64)
  throw Error('Invalid observed ITCH context receipt');
 const bytes=uint(r.capture_bytes),consumed=uint(r.consumed_bytes),accepted=uint(r.accepted_records),framed=uint(r.framed_records);
 const start=uint(r.source.first_frame),first=uint(r.source.first_ordinal);
 if(r.source.session_date!==null){
  const date=r.source.session_date;
  const clock=typeof date==='string'&&/^\d{4}-\d\d-\d\d$/.test(date)?Date.parse(date+'T00:00:00Z'):NaN;
  if(!Number.isFinite(clock)||new Date(clock).toISOString().slice(0,10)!==date)
   throw Error('Invalid ITCH capture date');
 }
 if(bytes<1n||bytes>33554432n||consumed>bytes||accepted>framed||framed>100000n||
    BigInt(r.recent_records.length)!==(accepted<64n?accepted:64n)||
    r.input_complete&&(consumed!==bytes||r.error!==null))
  throw Error('Invalid ITCH capture boundary');
 if(r.container!==undefined){
  const c=r.container;
  if(!c||!hash(c.container_sha256)||c.decoded_sha256!==r.source.source_sha256||uint(c.decoded_bytes)!==bytes||
     uint(c.container_bytes)<1n||uint(c.container_bytes)>33554432n||c.member_trailer_verified!==true||
     (c.profile==='SINGLE_GZIP_MEMBER_V1'?c.members!==undefined:
      c.profile!=='GZIP_MEMBERS_V1'||uint(c.members)<1n||uint(c.members)>16n))
   throw Error('Invalid ITCH compression receipt');
  const boundaries=c.verified_member_boundaries;
  if(boundaries!==undefined){
   if(!Array.isArray(boundaries)||BigInt(boundaries.length)!==uint(c.members??'1'))throw Error('Invalid ITCH member count');
   let compressed=0n,decoded=0n;
   for(const end of boundaries){
    const nextCompressed=uint(end?.compressed_end),nextDecoded=uint(end?.decompressed_end);
    if(nextCompressed<=compressed||nextDecoded<decoded||
       (end.compressed_sha256!==undefined||end.decompressed_sha256!==undefined)&&
       (!hash(end.compressed_sha256)||!hash(end.decompressed_sha256)))throw Error('Invalid ITCH member boundary');
    compressed=nextCompressed;decoded=nextDecoded;
   }
   if(compressed!==uint(c.container_bytes)||decoded!==bytes)throw Error('Invalid ITCH member totals');
  }
 }
 let previous=start-1n;
 for(const [i,row] of r.recent_records.entries()){
  const offset=uint(row?.frame_offset);
  if(typeof row.message_type!=='string'||!/^[!-~]$/.test(row.message_type)||offset<=previous||offset>=start+consumed||
     uint(row.ordinal)!==first+accepted-BigInt(r.recent_records.length)+BigInt(i)||
     uint(row.stock_locate)>65535n||uint(row.tracking_number)>65535n||uint(row.source_timestamp_ns)>=86400000000000n)
   throw Error('Invalid ITCH record coordinate');
  previous=offset;
 }
 if(r.error!==null&&(!r.error||typeof r.error.field!=='string'||r.error.field.length>128||uint(r.error.offset)<start))
  throw Error('Invalid ITCH stop diagnostic');
 return r;
}

export function ObservedItchContext(){
 const [selection,setSelection]=useState<{file:File|null;revision:number}>({file:null,revision:0});
 const [expected,setExpected]=useState('');
 const {result,error,busy,run}=useScopedCalculation<Report>(JSON.stringify([selection.revision,expected]));
 const open=()=>run(async signal=>{
  const file=selection.file;
  if(!file||file.size<1||file.size>128*1024||!hash(expected))throw Error('Choose a bounded report and its expected file SHA-256');
  const bytes=await file.arrayBuffer();
  if(signal.aborted||bytes.byteLength!==file.size)throw Error('ITCH report input changed');
  const actual=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),v=>v.toString(16).padStart(2,'0')).join('');
  if(actual!==expected)throw Error('ITCH report file digest mismatch');
  return admit(parseBoundedOfflineJson(new TextDecoder('utf-8',{fatal:true}).decode(bytes),128*1024,4096,16));
 });
 return <details className="panel"><summary>Inspect a private ITCH context report</summary><div className="panel-content">
  <p>Open the JSON output of the native ITCH inspector. This view displays parsed context and receipt coordinates. It cannot initialize an order book.</p>
  <form className="inline-controls" onSubmit={event=>{event.preventDefault();void open()}}>
   <label>ITCH context JSON<input type="file" accept=".json,application/json" onChange={event=>{
    const file=event.target.files?.[0]??null;setSelection(old=>({file,revision:old.revision+1}));
   }}/></label>
   <label>Expected report file SHA-256<input value={expected} maxLength={64} spellCheck={false} onChange={event=>setExpected(event.target.value.trim())}/></label>
   <button disabled={busy||!selection.file||!hash(expected)}>Open context report</button>
  </form>
  {busy&&<p role="status">Opening the local receipt…</p>}
  {error&&<p role="alert">{error}</p>}
  {result&&<>
   <p role="status">{result.accepted_records} accepted of {result.framed_records} framed · {result.consumed_bytes} of {result.capture_bytes} bytes consumed</p>
   <p>Capture date {result.source.session_date??'unavailable'} · source <code>{result.source.source_sha256}</code></p>
   {result.container&&<p>Gzip container · {result.container.members??'1'} verified member(s) · <code>{result.container.container_sha256}</code></p>}
   {result.container?.verified_member_boundaries&&<details><summary>Verified gzip member boundaries</summary>
    <ol>{result.container.verified_member_boundaries.map(end=><li key={end.compressed_end}>
     Compressed bytes through trailer {end.compressed_end} · decoded bytes {end.decompressed_end}
     {end.compressed_sha256&&<p>Compressed member <code>{end.compressed_sha256}</code> · decoded member <code>{end.decompressed_sha256}</code></p>}
    </li>)}</ol>
   </details>}
   {result.error&&<p>Stopped at frame offset {result.error.offset} · {result.error.field}</p>}
   <div className="atlas-table-scroll" role="region" tabIndex={0} aria-label="Recent ITCH records"><table>
    <caption>Recent parsed records in capture order</caption><thead><tr><th scope="col">Ordinal</th><th scope="col">Offset</th>
     <th scope="col">Kind</th><th scope="col">Stock locate</th><th scope="col">Intraday nanoseconds</th></tr></thead>
    <tbody>{result.recent_records.map(row=><tr key={row.ordinal}><th scope="row">{row.ordinal}</th><td>{row.frame_offset}</td>
     <td>{row.message_type}</td><td>{row.stock_locate}</td><td>{row.source_timestamp_ns}</td></tr>)}</tbody>
   </table></div>
  </>}
 </div></details>;
}
