import {historicalAmount} from './historicalMarket.ts';
export type TapeTrade={trade_id:string;exchange:string;tape:string;price:string;size:string;original_receipt:number;source_timestamp_ns:string;lineage_receipts:number[]};
type TradeAction=[receipt:number,kind:'cancel'|'correction',original:number,previous:number];
type ExactAmount={numerator:string;denominator:string};
type Valuation={scope:'RECONCILED_RETAINED_TRADES';gross_price_times_size:ExactAmount|null;volume_weighted_price:ExactAmount|null};
export type TradeTape={schema:string;source_session_id:string|null;symbol:string;generation:number;state:'UNRESOLVED'|'NO_TRADE_INPUT'|'CONSISTENT_RETAINED_WINDOW';origin:string;input_records:number;relevant_records:number;accepted_prefix_records:number;duplicate_records:number;applied_corrections:number;applied_cancels:number;active_count:number;trades:TapeTrade[];error:{code:string;receipt_index:number|null}|null;corrected_size_sum:ExactAmount|null;source_sha256:string[];complete_tape:false;order_book_mutations:0;canonical_sha256:string;policy:string;cancellation_contract?:string|null;action_lineage?:TradeAction[];valuation?:Valuation};
const count=(v:unknown):v is number=>typeof v==='number'&&Number.isSafeInteger(v)&&v>=0;
const hash=(v:unknown)=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
const ref=(v:unknown)=>typeof v==='string'&&/^[!-~]{1,64}$/.test(v);
export function validateTradeTape(raw:unknown,symbol:string,generation:number):TradeTape{
 const t=raw as TradeTape;
 if(!t||t.schema!=='gig.bounded.trade_reconciliation.v2'||t.source_session_id!==null&&(typeof t.source_session_id!=='string'||! /^[0-9a-f]{32}$/.test(t.source_session_id))||t.symbol!==symbol||!count(t.generation)||t.generation!==generation||!['UNRESOLVED','NO_TRADE_INPUT','CONSISTENT_RETAINED_WINDOW'].includes(t.state)||!['UNAVAILABLE','HISTORICAL_SYNTHETIC','OBSERVED_OFFICIAL_RESPONSE'].includes(t.origin)||t.complete_tape!==false||t.order_book_mutations!==0||!hash(t.canonical_sha256)||typeof t.policy!=='string'||t.policy.length>1024)throw Error('Invalid bounded trade derivation');
 for(const key of ['input_records','relevant_records','accepted_prefix_records','duplicate_records','applied_corrections','applied_cancels','active_count']as const)if(!count(t[key])||t[key]>256)throw Error('Trade derivation resource limit');
 if(t.applied_cancels>0){
  const expected=t.origin==='OBSERVED_OFFICIAL_RESPONSE'?'ALPACA_STOCK_V2_CANCEL_C_V1':
    t.origin==='HISTORICAL_SYNTHETIC'?'AUTHORED_CANCEL_C_V1':null;
  if(expected===null||t.cancellation_contract!==expected)throw Error('Trade cancellation profile rejected');
 }
 if(t.relevant_records>t.input_records||t.accepted_prefix_records>t.relevant_records||!Array.isArray(t.trades)||t.trades.length!==t.active_count||t.active_count>t.accepted_prefix_records||!Array.isArray(t.source_sha256)||t.source_sha256.length>256||!t.source_sha256.every(hash))throw Error('Trade derivation accounting rejected');
 if(t.state==='UNRESOLVED'?(t.corrected_size_sum!==null||!t.error||! /^[A-Z_]{1,64}$/.test(t.error.code)):(t.error!==null))throw Error('Unresolved trade state cannot publish totals');
 if(t.state==='CONSISTENT_RETAINED_WINDOW'&&t.source_session_id===null)throw Error('Missing trade capture context');
 if(t.state==='NO_TRADE_INPUT'&&(t.active_count||t.corrected_size_sum!==null))throw Error('Missing trade input cannot invent totals');
 const ids=new Set<string>();let total=0n,gross=0n,prior=0;
 for(const r of t.trades){
  if(!r||!ref(r.trade_id)||!ref(r.exchange)||!ref(r.tape)||!count(r.original_receipt)||r.original_receipt<=prior||typeof r.source_timestamp_ns!=='string'||!/^(?:0|[1-9][0-9]{0,23})(?![\s\S])/.test(r.source_timestamp_ns)||!Array.isArray(r.lineage_receipts)||!r.lineage_receipts.length||r.lineage_receipts.length>256||r.lineage_receipts[0]!==r.original_receipt||r.lineage_receipts.some((n,i)=>!count(n)||n<1||i>0&&n<=r.lineage_receipts[i-1]))throw Error('Trade lineage rejected');
  prior=r.original_receipt;const id=JSON.stringify([r.exchange,r.tape,r.trade_id]);if(ids.has(id))throw Error('Duplicate active trade identity');ids.add(id);
  const price=historicalAmount(r.price),size=historicalAmount(r.size);
  if(price===0n||size===0n)throw Error('Trade amount rejected');
  total+=size;
  if(t.valuation!==undefined)gross+=price*size;
 }
 if(t.corrected_size_sum){const f=t.corrected_size_sum;if(!/^(0|[1-9]\d{0,80})$/.test(f.numerator)||! /^[1-9]\d{0,80}$/.test(f.denominator)||BigInt(f.numerator)*1000000000000n!==total*BigInt(f.denominator))throw Error('Trade total disagreement')}
 else if(t.state==='CONSISTENT_RETAINED_WINDOW')throw Error('Missing reconciled total');
 if(t.action_lineage!==undefined)validateActions(t);
 if(t.valuation!==undefined)validateValuation(t.valuation,t.state,total,gross);
 return t;
}

function validateValuation(value:Valuation,state:TradeTape['state'],size:bigint,gross:bigint){
 const fail=():never=>{throw Error('Trade valuation disagrees with retained trades')};
 if(!value||value.scope!=='RECONCILED_RETAINED_TRADES'||
    Object.keys(value).sort().join(',')!=='gross_price_times_size,scope,volume_weighted_price')fail();
 const notional=value.gross_price_times_size,price=value.volume_weighted_price;
 if(state!=='CONSISTENT_RETAINED_WINDOW'){
  if(notional!==null||price!==null)fail();
  return;
 }
 const matches=(exact:ExactAmount|null,numerator:bigint,denominator:bigint)=>
  !!exact&&typeof exact.numerator==='string'&&typeof exact.denominator==='string'&&
  /^(0|[1-9]\d{0,80})$/.test(exact.numerator)&&/^[1-9]\d{0,80}$/.test(exact.denominator)&&
  BigInt(exact.numerator)*denominator===numerator*BigInt(exact.denominator);
 const scale=1000000000000n;
 if(!matches(notional,gross,scale*scale)||(size===0n?price!==null:!matches(price,gross,scale*size)))fail();
}

function validateActions(t:TradeTape){
 const actions=t.action_lineage!;
 const fail=()=>{throw Error('Trade action lineage rejected')};
 if(!Array.isArray(actions)||actions.length!==t.applied_cancels+t.applied_corrections||
    actions.length>t.accepted_prefix_records)fail();
 const active=new Map<number,number[]>(),cancelled=new Set<number>();
 let last=0,cancels=0;
 for(const action of actions){
  if(!Array.isArray(action)||action.length!==4)fail();
  const [receipt,kind,root,previous]=action;
  if(!count(receipt)||!count(root)||!count(previous)||root<1||root>previous||
     previous>=receipt||receipt<=last||cancelled.has(root)||!['cancel','correction'].includes(kind))fail();
  const path=active.get(root)??[root];
  if(path[path.length-1]!==previous)fail();
  if(kind==='cancel'){cancels++;cancelled.add(root);active.delete(root)}
  else{path.push(receipt);active.set(root,path)}
  last=receipt;
 }
 if(cancels!==t.applied_cancels)fail();
 for(const trade of t.trades){
  const root=trade.original_receipt,path=active.get(root)??[root];
  if(cancelled.has(root)||path.length!==trade.lineage_receipts.length||path.some((receipt,i)=>receipt!==trade.lineage_receipts[i]))fail();
  active.delete(root);
 }
 if(active.size)fail();
}
