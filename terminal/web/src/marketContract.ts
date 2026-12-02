import {validateTradeTape} from './tradeTape.ts';
import type {Feed, Observation, TradeInputReceipt} from './LiveMarket';
function object(v:unknown){return v!==null&&typeof v==='object'&&!Array.isArray(v)}
function count(v:unknown){return typeof v==='number'&&Number.isSafeInteger(v)&&v>=0}
function validBarVwap(value:unknown){
 if(typeof value!=='string'||value.length>32)return false;
 const parts=/^(0|[1-9][0-9]*)(?:\.([0-9]+))?(?:[eE]([+-]?[0-9]+))?$/.exec(value);
 if(!parts||!(Number(value)>0))return false;
 const fraction=parts[2]||'',significant=(parts[1]+fraction).replace(/^0+/,'');
 const integerDigits=significant.length+Number(parts[3]||0)-fraction.length;
 return integerDigits<16||integerDigits===16&&/^10*$/.test(significant);
}
/** Validate both push and mutation replies before charts receive their required fields. */
export function validateMarketState(raw:unknown,admitDerivations=true):Feed{
 const v=raw as Feed;
 if(!object(v)||v.schema!=='gig.alpaca.live.v1'||typeof v.state!=='string'||typeof v.phase!=='string'||!count(v.generation)||!count(v.accepted_observations)||!count(v.connection_count)||!object(v.metrics)||!object(v.readiness)||typeof v.readiness.ready!=='boolean'||!Array.isArray(v.symbols)||v.symbols.length>30||v.symbols.some(s=>typeof s!=='string'||!/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(s))||new Set(v.symbols).size!==v.symbols.length||!Array.isArray(v.history)||v.history.length>256||!Array.isArray(v.observations)||v.observations.length>150)throw Error('Invalid bounded stock state contract');
 if(v.last_failure!=null){const f=v.last_failure;if(!object(f)||Object.keys(f).sort().join(',')!=='category,code,phase,provider_code'||!['LOCAL_PROTOCOL_REJECTION','PROVIDER_AUTH_REJECTION','PROVIDER_SUBSCRIPTION_REJECTION','PROVIDER_RUNTIME_REJECTION','PROVIDER_CONNECT_REJECTION'].includes(f.category)||typeof f.phase!=='string'||!(/^[A-Z_]{1,40}$/).test(f.phase)||typeof f.code!=='string'||!(/^[a-z0-9_.-]{1,80}$/).test(f.code)||f.provider_code!==null&&(typeof f.provider_code!=='string'||!(/^-?[0-9]{1,20}$/).test(f.provider_code)))throw Error('Invalid safe provider diagnostic');}
 for(const r of [...v.history,...v.observations]){
  if(!object(r)||typeof r.symbol!=='string'||!count(r.receipt_index)||!count(r.generation)||r.receipt_index<1||r.receipt_index>v.accepted_observations||r.generation>v.generation||typeof r.out_of_order!=='boolean'||typeof r.receive_age_seconds!=='number'||!Number.isFinite(r.receive_age_seconds)||r.receive_age_seconds<0||(!v.symbols.includes(r.symbol)&&r.state!=='UNAVAILABLE')||typeof r.timestamp!=='string'||typeof r.source_timestamp_ns!=='string'||!/^[-]?\d{1,24}$/.test(r.source_timestamp_ns)||!['LIVE','SIMULATED','STALE','UNAVAILABLE'].includes(r.state)||!object(r.data))throw Error('Invalid stock observation contract');
 if(r.received_at_ns!==undefined){
  const ns=r.received_at_ns,receipt=r.received_at;
  if(typeof ns!=='string'||! /^(0|[1-9][0-9]{0,18})$/.test(ns)||BigInt(ns)>9223372036854775807n||
     typeof receipt!=='string'||!Number.isFinite(Date.parse(receipt))||BigInt(Date.parse(receipt))!==BigInt(ns)/1000000n){
   throw Error('Invalid stock receive-clock receipt');
  }
 }

  const fields:{[key:string]:string[]}={quote:['bid','ask','bid_size','ask_size'],trade:['price','size'],bar:['open','high','low','close','volume'],correction:['original_price','corrected_price','original_size','corrected_size'],cancel:['price','size']};
  if(!fields[r.kind]||fields[r.kind].some(k=>typeof r.data[k]!=='string'||!r.data[k].trim()||!Number.isFinite(Number(r.data[k]))||Number(r.data[k])<0))throw Error('Invalid stock numeric observation');
  if(r.kind==='bar'){
   const {vwap,trade_count}=r.data;
   if(vwap!==undefined&&!validBarVwap(vwap))throw Error('Invalid stock bar VWAP');
   if(trade_count!==undefined&&(typeof trade_count!=='string'||!/^(?:0|[1-9][0-9]{0,19})$/.test(trade_count)||
      BigInt(trade_count)>18446744073709551615n))throw Error('Invalid stock bar trade count');
  }
 }
 if(!admitDerivations)return v;
 if(v.native_quote_analytics!==undefined){
  if(!object(v.native_quote_analytics))throw Error('Invalid native quote analytics');
  for(const [symbol,analysis] of Object.entries(v.native_quote_analytics)){
   const quote=v.observations.find(r=>r.symbol===symbol&&r.kind==='quote');
   if(!v.symbols.includes(symbol)||!quote||!object(analysis)||quote.out_of_order||!['LIVE','SIMULATED'].includes(quote.state)||
      analysis.source_session_id!==v.source_session_id||analysis.source_session_id!==quote.source_session_id||
      analysis.generation!==v.generation||analysis.generation!==quote.generation||analysis.receipt_index!==quote.receipt_index||
      analysis.source_timestamp_ns!==quote.source_timestamp_ns||analysis.source_sha256!==quote.source_sha256||
      !/^[0-9a-f]{64}$/.test(analysis.source_sha256)||
      analysis.origin!==(quote.state==='SIMULATED'?'HISTORICAL_SYNTHETIC':'OBSERVED_OFFICIAL_RESPONSE')||
      analysis.origin!==quote.origin)throw Error('Native analytics quote receipt disagreement');
   if(analysis.status==='AVAILABLE'){
    if(analysis.engine!=='native_C++20_AggregateDepth'||analysis.level!=='L1_SINGLE_VENUE_ONLY'||!object(analysis.metrics)||
       Object.keys(analysis.metrics).sort().join(',')!=='ask_depth,bid_depth,depth_imbalance,microprice,midpoint,spread'||
       Object.values(analysis.metrics).some(f=>f!==null&&(!object(f)||typeof f.numerator!=='string'||
       !/^-?(0|[1-9][0-9]{0,38})$/.test(f.numerator)||typeof f.denominator!=='string'||!/^[1-9][0-9]{0,38}$/.test(f.denominator))))throw Error('Invalid exact native quote metrics');
   }else if(analysis.status!=='UNAVAILABLE'||typeof analysis.reason!=='string'||analysis.reason.length>160){
    throw Error('Invalid native quote diagnostic');
   }
  }
 }
 const trades=v.trade_reconciliation;
 const inputs=v.trade_reconciliation_inputs;
 if(inputs!==undefined&&(!trades||!object(inputs)||Object.keys(inputs).length!==v.symbols.length||
    Object.keys(inputs).some(symbol=>!v.symbols.includes(symbol))))throw Error('Trade input scope rejected');
 if(trades!==undefined){
  if(!object(trades)||Object.keys(trades).length!==v.symbols.length||Object.keys(trades).some(symbol=>!v.symbols.includes(symbol)))
   throw Error('Trade derivation scope rejected');
  const displayed=new Map(v.history.map(row=>[row.receipt_index,row]));
  for(const symbol of v.symbols){
   const tape=validateTradeTape(trades[symbol],symbol,v.generation);
   if(tape.source_session_id!==null&&tape.source_session_id!==v.source_session_id)throw Error('Trade/source capture disagreement');
   if(inputs!==undefined){
    validateTradeInputs(inputs[symbol],tape,v,displayed);
    continue;
   }
   if(tape.input_records!==v.history.length)throw Error('Trade/source window disagreement');
   const scoped=v.history.filter(row=>row.symbol===symbol&&row.generation===v.generation);
   const ids=new Set(scoped.map(row=>row.receipt_index));
   if(tape.relevant_records>scoped.length||tape.trades.some(row=>!ids.has(row.original_receipt)||row.lineage_receipts.some(receipt=>!ids.has(receipt))))
    throw Error('Trade/source lineage disagreement');
  }
 }
 return v;
}

function validateTradeInputs(inputs:TradeInputReceipt[],tape:ReturnType<typeof validateTradeTape>,feed:Feed,displayed:Map<number,Observation>){
 if(!Array.isArray(inputs)||inputs.length!==tape.input_records||(inputs.length>0&&tape.source_session_id!==feed.source_session_id))
  throw Error('Trade/source input count disagreement');
 const receipts=new Map<number,TradeInputReceipt[1]>();
 let previous=0;
 for(const row of inputs){
  if(!Array.isArray(row)||row.length!==4)throw Error('Invalid trade source receipt');
  const [receipt,kind,source,identity]=row;
  if(!count(receipt)||receipt<=previous||receipt>feed.accepted_observations||!['trade','correction','cancel'].includes(kind)||
     typeof source!=='string'||! /^[a-f0-9]{64}$/.test(source)||typeof identity!=='string'||! /^[a-f0-9]{64}$/.test(identity))
   throw Error('Invalid trade source receipt');
  const observation=displayed.get(receipt);
  if(observation&&(observation.symbol!==tape.symbol||observation.generation!==tape.generation||
      observation.source_session_id!==tape.source_session_id||observation.kind!==kind||
      observation.source_sha256!==source||observation.identity_sha256!==identity))
   throw Error('Trade input disagrees with displayed source');
  receipts.set(receipt,kind);
  previous=receipt;
 }
 const prefix=tape.error?inputs.slice(0,tape.accepted_prefix_records+1):inputs;
 const accepted=new Set(inputs.slice(0,tape.accepted_prefix_records).map(row=>row[0]));
 if(tape.action_lineage?.some(([receipt,kind,root,previous])=>
    receipts.get(receipt)!==kind||receipts.get(root)!=='trade'||
    !accepted.has(receipt)||!accepted.has(root)||!accepted.has(previous)))
  throw Error('Trade actions disagree with accepted source inputs');
 const seen=new Set<string>();
 const expected=prefix.filter(row=>{
  if(seen.has(row[3]))return false;
  seen.add(row[3]);
  return true;
 }).map(row=>row[2]);
 if((!tape.error&&expected.length!==tape.source_sha256.length)||
    (tape.error&&expected.length-tape.source_sha256.length>1)||
    tape.source_sha256.some((hash,i)=>hash!==expected[i])||
    (tape.error?.receipt_index!=null&&tape.error.receipt_index!==prefix[prefix.length-1]?.[0])||
    tape.trades.some(row=>row.lineage_receipts.some((receipt,i)=>receipts.get(receipt)!==(i?'correction':'trade'))))
  throw Error('Trade/source lineage disagreement');
}

export type MarketDirectory={results:{symbol:string}[];catalog_count:number;matches:number;returned?:number;source:{authority:string;as_of?:string|null}};
/** Identity discovery never asserts current listing coverage,CIK or feed permission. */
export function validateMarketDirectory(raw:unknown):MarketDirectory{
 const x=raw as MarketDirectory;
 if(!object(x)||!Array.isArray(x.results)||x.results.length>20||x.results.some(r=>!object(r)||typeof r.symbol!=='string'||!/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(r.symbol))||new Set(x.results.map(r=>r.symbol)).size!==x.results.length||!count(x.catalog_count)||x.catalog_count>150000||!count(x.matches)||x.matches>x.catalog_count||x.results.length>x.matches||x.returned!==undefined&&x.returned!==x.results.length||!object(x.source)||typeof x.source.authority!=='string'||!x.source.authority.trim()||x.source.authority.length>180||x.source.as_of!=null&&(typeof x.source.as_of!=='string'||x.source.as_of.length>64))throw Error('Invalid bounded market directory contract');
 return x;
}
