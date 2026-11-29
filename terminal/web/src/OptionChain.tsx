import {OptionalBoundary} from './OptionalBoundary';
import {lazy,Suspense,useState} from 'react';
const VolatilitySurface=lazy(()=>import('./VolatilitySurface').then(m=>({default:m.VolatilitySurface})));

export type OptionObservation={symbol:string;expiration:string;strike_millis:string;right:string;
 quote:null|{bid:string;ask:string;timestamp:string};trade:null|{price:string;timestamp:string};
 provider_implied_volatility:string|null;provider_greeks:Record<string,string>;source_page?:number};
type OptionReceipt={component:string;page?:number;records?:number;received_at:string;sha256:string};
export type OptionMarket={status:string;reason?:string;observation_class?:string;contracts?:OptionObservation[];
 complete_chain?:boolean;next_page_available?:boolean;delay_authority?:string;received_at?:string;source_records?:OptionReceipt[];
 pages?:number;page_limit?:number;page_revision?:string;continuation_available?:boolean;duplicate_contracts_removed?:number};

const PAGE=32;
function strikeMillis(value:string){
 const input=value.startsWith('.')?'0'+value:value;
 const match=/^([0-9]{1,5})(?:\.([0-9]{0,3}))?$/.exec(input);
 if(!match)return null;
 return String(BigInt(match[1])*1000n+BigInt((match[2]??'').padEnd(3,'0')));
}
function displayStrike(value:string){
 if(!/^[1-9][0-9]{0,7}$/.test(value))return 'Unavailable';
 const text=value.padStart(4,'0'),fraction=text.slice(-3).replace(/0+$/,'');
 return text.slice(0,-3)+(fraction?'.'+fraction:'');
}

export function admitOptionPages(market:OptionMarket){
 if(market?.pages===undefined)return;
 const {pages,page_limit,source_records,contracts,duplicate_contracts_removed}=market;
 const bad=()=>{throw Error('Invalid indicative option page receipts')};
 if(!Number.isInteger(pages)||pages<1||pages>4||page_limit!==4||typeof market.page_revision!=='string'||
    !/^[a-f0-9]{64}$/.test(market.page_revision)||typeof market.next_page_available!=='boolean'||
    market.continuation_available!==(market.next_page_available&&pages<page_limit)||market.complete_chain!==false||
    !Array.isArray(source_records)||source_records.length!==pages||!Array.isArray(contracts)||contracts.length>400||
    typeof duplicate_contracts_removed!=='number'||!Number.isInteger(duplicate_contracts_removed)||duplicate_contracts_removed<0)bad();
 let sourceCount=0;
 for(const [i,receipt]of (source_records??[]).entries()){
  if(!receipt||receipt.component!=='option_snapshots'||receipt.page!==i+1||typeof receipt.records!=='number'||
     !Number.isInteger(receipt.records)||receipt.records<0||receipt.records>100||!Number.isFinite(Date.parse(receipt.received_at))||
     typeof receipt.sha256!=='string'||!/^[a-f0-9]{64}$/.test(receipt.sha256))bad();
  sourceCount+=receipt.records??0;
 }
 if(sourceCount!==(contracts?.length??0)+(duplicate_contracts_removed??0)||
    new Set(contracts?.map(row=>row?.symbol)).size!==contracts?.length||contracts?.some(row=>{
     const page=row?.source_page;
     return typeof page!=='number'||!Number.isInteger(page)||page<1||page>pages;
    }))bad();
}

export default function OptionChain({market,busy=false,onPage}:{market:OptionMarket;busy?:boolean;onPage?:(revision:string|null)=>void}){
 const [expiry,setExpiry]=useState(''),[right,setRight]=useState('all'),[strike,setStrike]=useState(''),[offset,setOffset]=useState(0);
 const rows=market.contracts??[],expiries=[...new Set(rows.map(row=>row.expiration))].sort();
 const filter=strike.trim(),exact=filter?strikeMillis(filter):null;
 const selected=rows.filter(row=>(!expiry||row.expiration===expiry)&&(right==='all'||row.right===right)&&(!filter||exact===row.strike_millis));
 const first=Math.min(offset,Math.max(0,Math.floor((selected.length-1)/PAGE)*PAGE));
 const receipts=new Map((market.source_records??[]).filter(receipt=>receipt.component==='option_snapshots'&&
  Number.isInteger(receipt.page)&&/^[a-f0-9]{64}$/.test(receipt.sha256)).map(receipt=>[receipt.page,receipt]));
 const points=selected.flatMap(row=>{
  if(row.provider_implied_volatility===null)return [];
  const receipt=row.source_page===undefined?market.received_at:receipts.get(row.source_page)?.received_at;
  const received=receipt?Date.parse(receipt):NaN,expiration=Date.parse(row.expiration+'T00:00:00Z');
  const iv=Number(row.provider_implied_volatility);
  if(!Number.isFinite(received)||!Number.isFinite(expiration)||!Number.isFinite(iv)||iv<0||
     !/^[1-9][0-9]{0,7}$/.test(row.strike_millis))return [];
  const receiptDay=Math.floor(received/86400000)*86400000;
  if(expiration<receiptDay)return [];
  return [{strike:Number(row.strike_millis)/1000,years:(expiration-receiptDay)/31536000000,volatility:iv}];
 });
 const includePage=market.continuation_available===true&&typeof market.page_revision==='string'&&/^[a-f0-9]{64}$/.test(market.page_revision);
 return <section className="panel"><header className="panel-header"><h2>Indicative option observations</h2></header><div className="panel-content">
  {onPage&&<div className="inline-controls"><button disabled={busy} onClick={()=>{setOffset(0);onPage(null)}}>Refresh indicative options</button>
   {includePage&&<button disabled={busy} onClick={()=>onPage(market.page_revision!)}>Load next indicative page</button>}
  </div>}
  {!rows.length?<p>{market.reason||'No authorized indicative option observations.'}</p>:<>
   <p>{market.observation_class} · {market.delay_authority}. Bounded snapshot subset.</p>
   {market.pages!==undefined&&<p role="status">{market.pages} of {market.page_limit} allowed pages loaded · {rows.length} contracts.
    {!!market.duplicate_contracts_removed&&` ${market.duplicate_contracts_removed} repeated contracts collapsed.`}</p>}
   <div className="inline-controls">
    <label>Expiration<select aria-label="Observed option expiration" value={expiry} onChange={event=>{setExpiry(event.target.value);setOffset(0)}}>
     <option value="">All returned</option>{expiries.map(value=><option key={value}>{value}</option>)}
    </select></label>
    <label>Right<select aria-label="Observed option right" value={right} onChange={event=>{setRight(event.target.value);setOffset(0)}}>
     <option value="all">Calls and puts</option><option value="call">Calls</option><option value="put">Puts</option>
    </select></label>
    <label>Strike<input aria-label="Observed option strike" value={strike} maxLength={9} inputMode="decimal"
     onChange={event=>{setStrike(event.target.value);setOffset(0)}}/></label>
   </div>
   {filter&&!exact&&<p role="status">Enter a strike with up to three decimal places.</p>}
   <div className="atlas-table-scroll" role="region" aria-label="Indicative option contracts" tabIndex={0}><table>
    <caption>Contracts {selected.length?first+1:0}–{Math.min(first+PAGE,selected.length)} of {selected.length}</caption>
    <thead><tr><th scope="col">Contract</th><th scope="col">Expiry / right / strike</th><th scope="col">Indicative bid / ask</th>
     <th scope="col">Provider IV</th><th scope="col">Provider Greeks</th><th scope="col">Source timestamp / page</th></tr></thead>
    <tbody>{selected.slice(first,first+PAGE).map(row=><tr key={row.symbol}><th scope="row">{row.symbol}</th>
     <td>{row.expiration} {row.right} {displayStrike(row.strike_millis)}</td>
     <td>{row.quote?.bid??'Unavailable'} / {row.quote?.ask??'Unavailable'}</td>
     <td>{row.provider_implied_volatility??'Unavailable'}</td>
     <td>{Object.entries(row.provider_greeks).map(([key,value])=>`${key}: ${value}`).join(' · ')||'Unavailable'}</td>
     <td>{row.quote?.timestamp??row.trade?.timestamp??'Unavailable'}{row.source_page!==undefined&&` · page ${row.source_page}`}</td>
    </tr>)}</tbody>
   </table></div>
   {selected.length>PAGE&&<div className="inline-controls">
    <button disabled={first===0} onClick={()=>setOffset(first-PAGE)}>Previous contracts</button>
    <button disabled={first+PAGE>=selected.length} onClick={()=>setOffset(first+PAGE)}>Next contracts</button>
   </div>}
   {points.length>0&&<><p>Provider IV by strike and calendar time from each source receipt.</p>
    <OptionalBoundary><Suspense fallback={<p role="status">Loading indicative IV view…</p>}>
     <VolatilitySurface rows={[points]} pointsOnly/>
    </Suspense></OptionalBoundary>
   </>}
   {market.next_page_available&&!includePage&&<p>The source advertised more results beyond the available page budget.</p>}
   {!!receipts.size&&<details><summary>Indicative source receipts</summary>
    <ul>{Array.from(receipts.values()).map(receipt=><li key={receipt.page}>
     Page {receipt.page} · {receipt.records} supplied · received <time dateTime={receipt.received_at}>{receipt.received_at}</time> · <code>{receipt.sha256}</code>
    </li>)}</ul>
   </details>}
   <p className="panel-note">IV and Greeks are provider estimates. Open interest is unavailable.</p>
  </>}
 </div></section>;
}
