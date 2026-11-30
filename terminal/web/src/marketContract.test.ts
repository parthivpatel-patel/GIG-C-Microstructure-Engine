import test from 'node:test';import assert from 'node:assert/strict';
import {validateMarketState} from './marketContract.ts';
const quote={symbol:'AAPL',kind:'quote',generation:0,receipt_index:1,timestamp:'2024-01-02T14:30:00Z',source_timestamp_ns:'1704205800000000000',out_of_order:false,receive_age_seconds:0,state:'SIMULATED',data:{bid:'100',ask:'101',bid_size:'1',ask_size:'2'}};
const empty=()=>({schema:'gig.alpaca.live.v1',state:'DISABLED',phase:'DISCONNECTED',generation:0,accepted_observations:0,connection_count:0,metrics:{},readiness:{ready:false},symbols:[],history:[],observations:[]});
test('disabled and missing observations remain valid without inventing quote fields',()=>{const v=empty();assert.equal(validateMarketState(v),v)});
test('malformed API replies and nonfinite chart inputs are rejected before rendering',()=>{const valid={...empty(),accepted_observations:1,symbols:['AAPL'],history:[quote]};assert.equal(validateMarketState(valid),valid);for(const bad of [null,{}, {...empty(),symbols:['AAPL','AAPL']},{...empty(),history:Array(257).fill({})},{...empty(),metrics:null},{...valid,history:[{...quote,data:{...quote.data,bid:'NaN'}}]},{...valid,history:[{...quote,receipt_index:2}]},{...valid,symbols:[]}])assert.throws(()=>validateMarketState(bad))});

import {validateMarketDirectory} from './marketContract.ts';
test('market discovery preserves counts and explicit source without entitlement inference',()=>{const v={results:[{symbol:'AAPL'},{symbol:'MSFT'},{symbol:'NVDA'}],catalog_count:3,matches:3,returned:3,source:{authority:'AUTHORED_FIXTURE',as_of:null}};assert.equal(validateMarketDirectory(v),v);assert.equal('ready' in v,false);assert.equal(validateMarketDirectory({...v,results:[],matches:0,returned:0}).results.length,0)});
test('malformed or contradictory directory rows do not publish accepted discovery state',()=>{const v={results:[{symbol:'AAPL'}],catalog_count:1,matches:1,returned:1,source:{authority:'AUTHORED'}};for(const x of [null,{}, {...v,results:[{symbol:'aapl'}]},{...v,results:[{symbol:'AAPL'},{symbol:'AAPL'}],matches:2,catalog_count:2,returned:2},{...v,catalog_count:NaN},{...v,matches:2},{...v,returned:0},{...v,source:{authority:''}}])assert.throws(()=>validateMarketDirectory(x))});

test('provider rejection preserves exact numeric code with bounded phase diagnostics',()=>{const failure={category:'PROVIDER_AUTH_REJECTION',phase:'AUTH_SENT',provider_code:'999999999999',code:'provider_error_999999999999'};assert.equal(validateMarketState({...empty(),last_failure:failure}).last_failure?.provider_code,'999999999999');for(const last_failure of [{...failure,message:'arbitrary provider text'},{...failure,category:'GUESS_ENTITLEMENT'},{...failure,provider_code:'not-a-code'},{...failure,code:'x'.repeat(81)},{...failure,phase:'<unsafe>'}])assert.throws(()=>validateMarketState({...empty(),last_failure}));});


test('minute bar provenance retains exact VWAP and uint64 trade count',()=>{
 const data={open:'100',high:'102',low:'99',close:'101',volume:'125',vwap:'100.75',trade_count:'18446744073709551615'};
 const view=(fields:Record<string,unknown>)=>({...empty(),accepted_observations:1,symbols:['AAPL'],
  observations:[{...quote,kind:'bar',data:fields}]});
 const valid=view(data);
 assert.equal(validateMarketState(valid).observations[0].data.trade_count,data.trade_count);
 assert.equal(validateMarketState(view({...data,vwap:'1.000E+15'})).observations[0].data.vwap,'1.000E+15');
 const {vwap,trade_count,...legacy}=data;
 assert.equal(validateMarketState(view(legacy)).observations[0].data.vwap,undefined);
 for(const patch of [{vwap:'0x10'},{vwap:'0'},{vwap:'NaN'},{vwap:'1e20'},{vwap:'1000000000000000.01'},{vwap:100},
  {trade_count:'18446744073709551616'},{trade_count:'01'},{trade_count:'1.5'},{trade_count:1}]){
  assert.throws(()=>validateMarketState(view({...data,...patch})),/bar (VWAP|trade count)/);
 }
});
