import {test} from 'node:test';
import assert from 'node:assert/strict';
import {MODELS,syntheticResearch,nativeResearch,levelOneResearch,equityBarResearch,compatibleModels,executionVwap,vpinBuckets,buildResearchPlot,decimal,ratio} from './research3d.ts';
import type {ResearchSource,ResearchEvent,BookSample} from './research3d.ts';
import type {TerminalState} from './contracts.ts';
const book=(ordinal:number,bid='100',ask='102',q='10'):BookSample=>({ordinal,time:String(ordinal),symbol:'X',scale:'1',quantityScale:'1',bids:[{price_ticks:bid,quantity:q},{price_ticks:String(BigInt(bid)-1n),quantity:'20'}],asks:[{price_ticks:ask,quantity:q},{price_ticks:String(BigInt(ask)+1n),quantity:'30'}]});
const source=(books:BookSample[]=[]):ResearchSource=>({id:'test',origin:'HISTORICAL_SYNTHETIC',provider:'authored',coverage:'TEST ONLY',symbols:['X'],books,events:[],quotes:[],notes:[]});
const event=(ordinal:number,quantity:string,aggressor:'buy'|'sell'='buy',price='100'):ResearchEvent=>({ordinal,time:String(ordinal),symbol:'X',kind:'EXECUTE',order:'known-'+ordinal,side:aggressor==='buy'?'ask':'bid',price,quantity,aggressor});
const q=(n:number,bid='100',ask='102',symbol='X')=>({symbol,kind:'quote',timestamp:'2026-01-01T00:00:00Z',source_timestamp_ns:String(n),state:'SIMULATED',receipt_index:n,generation:1,receive_age_seconds:0,out_of_order:false,data:{bid,ask,bid_size:'1',ask_size:'2'},origin:'HISTORICAL_SYNTHETIC'});
const fixture=syntheticResearch();
test('authored replay is deterministic,nonmutating,and explicitly synthetic',()=>{assert.deepEqual(fixture,syntheticResearch());assert.equal(fixture.events.length,240);assert.equal(fixture.books.length,240);assert.equal(fixture.origin,'HISTORICAL_SYNTHETIC');assert.deepEqual(fixture.symbols,['DEMO-A','DEMO-B']);const before=JSON.stringify(fixture);for(const [model] of MODELS)buildResearchPlot(fixture,model,'DEMO-A',120);assert.equal(JSON.stringify(fixture),before)});
test('fixture lifecycle independent map validates every quantity and aggregate snapshot',()=>{const active=new Map<string,{quantity:bigint;price:string;side:string}>();for(const [i,e] of fixture.events.entries()){if(e.kind==='ADD'){assert.ok(!active.has(e.order));active.set(e.order,{quantity:BigInt(e.quantity),price:e.price,side:e.side})}else{const order=active.get(e.order);assert.ok(order);assert.ok(order.quantity>=BigInt(e.quantity));assert.equal(order.price,e.price);order.quantity-=BigInt(e.quantity);if(!order.quantity)active.delete(e.order)}const b=fixture.books[i];for(const side of ['bid','ask']){const totals=new Map<string,bigint>();for(const [id,o] of active)if(id.startsWith(b.symbol)&&o.side===side)totals.set(o.price,(totals.get(o.price)||0n)+o.quantity);assert.deepEqual(new Map(b[side==='bid'?'bids':'asks'].map(l=>[l.price_ticks,BigInt(l.quantity)])),totals)}}});
for(const [model] of MODELS)test(`${model}:finite bounded geometry and valid triangle indices`,()=>{const p=buildResearchPlot(fixture,model,'DEMO-A',model==='multi_compare'?240:120);assert.ok(p.marks.length>0);assert.ok(p.marks.length<=768);for(const m of p.marks)assert.ok([m.x,m.y,m.z,m.value].every(Number.isFinite));for(const s of p.surfaces){assert.ok(s.vertices.every(Number.isFinite));assert.equal(s.indices.length%3,0);assert.ok(s.indices.every(i=>i>=0&&i<s.vertices.length/3))}assert.ok(p.notes.length);assert.equal(p.axes.length,3)});
test('height-map vertices follow exact quantity and price and never bridge absent levels',()=>{const s=source([book(1),book(2,'100','102','20')]);const p=buildResearchPlot(s,'height','X',2);assert.equal(p.surfaces.length,2);assert.equal(p.marks[0].value,10);assert.equal(p.marks[0].y,10/30*5);s.books[1].bids.shift();const sparse=buildResearchPlot(s,'height','X',2);assert.equal(sparse.surfaces.length,1)});
test('canyon uses cumulative side quantities and wheel uses categorical rank',()=>{const s=source([book(1)]);const c=buildResearchPlot(s,'canyon','X',1);assert.deepEqual(c.marks.map(m=>m.value),[10,30,10,40]);assert.ok(c.marks[0].x<0);assert.ok(c.marks[2].x>0);const w=buildResearchPlot(s,'wheel','X',1);assert.equal(w.marks.length,4);assert.ok(w.marks.every(m=>m.label.includes('angle categorical')))});
test('VWAP independently matches exact weighted arithmetic including large integers',()=>{const es=[event(1,'3','buy','9007199254740993'),event(2,'7','sell','9007199254740995')],out=executionVwap(es);assert.equal(out[1].quantity,10n);assert.equal(out[1].numerator,90071992547409944n);const s=source();s.events=es;const p=buildResearchPlot(s,'vwap','X',2);assert.equal(p.marks[1].label.includes('90071992547409944/10'),true);assert.ok(p.marks.every(m=>Number.isFinite(m.x)))});
test('VPIN exact bucket splitting agrees with hand-calculated independent reference',()=>{const es=[event(1,'25','buy'),event(2,'15','sell'),event(3,'20','buy'),event(4,'20','sell')];const p=vpinBuckets(es,20n,4);assert.deepEqual(p.buckets.map(b=>[b.buy,b.sell]),[[20n,0n],[5n,15n],[20n,0n],[0n,20n]]);assert.equal(p.buckets[0].vpin,null);assert.equal(p.buckets[3].vpin,.875);assert.equal(vpinBuckets([event(1,'10')],20n,4).buckets.length,0);assert.equal(vpinBuckets([event(1,'20')],20n,1).buckets[0].vpin,1)});
test('VPIN cannot classify unknown directions or exceed work budget',()=>{const e=event(1,'20');delete e.aggressor;assert.equal(vpinBuckets([e]).buckets.length,0);assert.equal(vpinBuckets([event(1,'100001')]).buckets.length,0);assert.match(vpinBuckets([event(1,'100000')]).reason,/budget/);assert.throws(()=>vpinBuckets([],0n));assert.throws(()=>vpinBuckets([],1n,33))});
test('cancel/delete quantities cannot contaminate execution VWAP or VPIN',()=>{const s=source();s.events=[event(1,'20'),{...event(2,'900','sell'),kind:'CANCEL'},{...event(3,'900'),kind:'DELETE'}];assert.equal(executionVwap(s.events).at(-1)?.quantity,20n);assert.equal(vpinBuckets(s.events).buckets.length,1)});
test('ribbon preserves exact narrow spreads above binary64 integer resolution',()=>{const s=source([book(1,'9007199254740993','9007199254740994')]);const p=buildResearchPlot(s,'ribbon','X',1);assert.equal(p.marks[0].value,1);assert.match(p.marks[0].label,/exact spread 1\/1/);assert.equal(p.surfaces.length,0)});
test('volatility dome agrees with independent constant-log-return calculation',()=>{const s=levelOneResearch(Array.from({length:10},(_,i)=>q(i+1,String(100*Math.exp(i*.01)),String(100*Math.exp(i*.01)))) ,['X']);const p=buildResearchPlot(s,'dome','X',10);assert.equal(p.marks.length,2);assert.ok(Math.abs(p.marks[0].value-Math.sqrt(8)*.01)<1e-12);assert.match(p.notes.at(-1)!,/not option implied volatility/)});
test('dome rejects insufficient coverage and does not invent a volatility observation',()=>{const s=source([book(1)]);assert.equal(buildResearchPlot(s,'dome','X',1).marks.length,0);assert.equal(buildResearchPlot(source(),'dome','X',0).surfaces.length,0)});
test('quote generation,time order,crosses,missing provenance,and mixed origin are guarded',()=>{let s=levelOneResearch([q(1),{...q(2),generation:2},q(3)],['X']);assert.equal(s.quotes.length,1);s=levelOneResearch([q(2),{...q(3),source_timestamp_ns:'1'},q(4,'110','100'),{...q(5),origin:''}],['X']);assert.equal(s.quotes.length,1);s=levelOneResearch([q(1),{...q(2),origin:'OBSERVED_OFFICIAL_RESPONSE'}],['X']);assert.equal(s.quotes.length,0);assert.equal(s.origin,'UNAVAILABLE');assert.equal(levelOneResearch([{...q(1),out_of_order:true}],['X']).quotes.length,0)});
test('Level 1 never invents depth,order events,VWAP,or signed volume',()=>{const s=levelOneResearch([q(1),q(2)],['X']);assert.equal(s.origin,'HISTORICAL_SYNTHETIC');for(const model of ['height','canyon','events','vwap','flow','wheel'] as const)assert.equal(buildResearchPlot(s,model,'X',2).marks.length,0);assert.equal(buildResearchPlot(s,'ribbon','X',2).marks.length,4)});
test('symbols,capture boundaries,side and depth filters isolate geometry',()=>{const p=buildResearchPlot(fixture,'events','DEMO-B',150,6,'bid');assert.ok(p.marks.length);assert.ok(p.marks.every(m=>m.ordinal<=150&&m.label.includes('DEMO-B')&&m.label.includes('bid')));const d=buildResearchPlot(fixture,'height','DEMO-A',120,3,'ask');assert.ok(d.marks.every(m=>m.label.startsWith('ASK')));assert.equal(d.marks.length,32*3);assert.throws(()=>buildResearchPlot(fixture,'height','DEMO-A',120,13))});
test('native snapshots preserve provenance;no events are synthesized;bad books excluded',()=>{const b=book(1),f={mode:'HISTORICAL_REPLAY',origin:'HISTORICAL_SYNTHETIC',provider:'native',instrument:'X',price_scale:'1',quantity_scale:'1',position:1,book:{bids:b.bids,asks:b.asks},provenance:{}} as unknown as TerminalState;const s=nativeResearch([f,{...f,position:2,instrument:'OTHER'}]);assert.deepEqual(s.symbols,['OTHER']);assert.equal(s.books.length,1);assert.equal(s.events.length,0);assert.equal(nativeResearch([f,f]).books.length,1);assert.equal(nativeResearch([{...f,book:{bids:[{price_ticks:'103',quantity:'1'}],asks:b.asks}}]).books.length,0)});
test('exact decimal conversion and invalid numeric boundaries reject',()=>{assert.deepEqual(decimal('100.000000000000000001'),{n:100000000000000000001n,d:10n**18n});for(const v of ['NaN','Infinity','1e3','-1','1.0000000000000000001'])assert.throws(()=>decimal(v));assert.throws(()=>ratio(1n,0n));assert.equal(buildResearchPlot(source(),'events','X',0).marks.length,0)});

test('oversized exact Level1 projection is excluded before geometry;coverage is explicit',()=>{const s=levelOneResearch([q(1,'99999999999999999999999999999','99999999999999999999999999999'),q(2)],['X']);assert.equal(s.quotes.length,1);assert.match(s.coverage,/Level 1 only/);assert.ok(s.notes.includes('Malformed quote excluded.'));const p=buildResearchPlot(s,'ribbon','X',2);assert.ok(p.summary.some(v=>v.includes('SIMULATED;not a currentness guarantee')))});

test('same-instrument histories cannot bridge different datasets or integrity identities',()=>{const b=book(1),f={mode:'HISTORICAL_REPLAY',origin:'HISTORICAL_SYNTHETIC',provider:'native',instrument:'X',price_scale:'1',quantity_scale:'1',position:1,book:{bids:b.bids,asks:b.asks},provenance:{}} as unknown as TerminalState;for(const key of ['dataset','fixture_sha256','recording_sha256','clock','complete_initialization']){const a={...f,provenance:{[key]:'old'}},z={...f,position:2,provenance:{[key]:'new'}};assert.equal(nativeResearch([a,z]).books.length,1,key)}});

test('live mode snapshots advance capture ordinals by revision instead of collapsing to capture 0',()=>{
 const b1=book(0,'100','102','10'),b2=book(0,'101','103','15'),b3=book(0,'102','104','20');
 const mk=(rev:string,b:BookSample)=>({mode:'LIVE',origin:'LIVE_OBSERVED',provider:'kraken',instrument:'BTC/USD',price_scale:'100',quantity_scale:'100',position:0,revision:rev,book:{bids:b.bids,asks:b.asks},provenance:{session_segment:'kraken:1:0'}}) as unknown as TerminalState;
 const s=nativeResearch([mk('1',b1),mk('2',b2),mk('3',b3)]);
 assert.equal(s.books.length,3);
 assert.deepEqual(s.books.map(x=>x.ordinal),[1,2,3]);
 const p=buildResearchPlot(s,'height','BTC/USD',3);
 assert.equal(p.marks.length,12);
 assert.ok(p.marks.some(m=>m.ordinal===3));
});

test('genuine 3D equity models work on IEX Level 1 quotes and trades without inventing depth',()=>{
 const trade=(n:number,price:string,size:string,symbol='AAPL')=>({symbol,kind:'trade',timestamp:'2026-01-01T00:00:00Z',source_timestamp_ns:String(n),state:'SIMULATED',receipt_index:n,generation:1,receive_age_seconds:0,out_of_order:false,data:{price,size},origin:'HISTORICAL_SYNTHETIC'});
 const rows=[
  ...Array.from({length:12},(_,i)=>q(i+1,String(180+i*0.5),String(180.2+i*0.5),'AAPL')),
  ...Array.from({length:6},(_,i)=>trade(20+i,String(180.1+i*0.4),String(100+i*25),'AAPL')),
  q(30,'900','901','NVDA'),
 ];
 const s=levelOneResearch(rows,['AAPL','NVDA']);
 assert.equal(s.quotes.filter(x=>x.symbol==='AAPL').length,12);
 assert.equal((s.trades||[]).filter(x=>x.symbol==='AAPL').length,6);
 assert.deepEqual(compatibleModels(s,'AAPL'),['ribbon','quote_liquidity','quote_imbalance','equity_trades','price_return','realized_vol','dome','multi_compare']);
 for(const model of ['ribbon','quote_liquidity','quote_imbalance','equity_trades','price_return','realized_vol'] as const){
  const p=buildResearchPlot(s,model,'AAPL',30);
  assert.ok(p.marks.length>0,model);
  assert.ok(p.marks.every(m=>!m.label.includes('NVDA')),model);
 }
 // Multi-security comparison includes both AAPL and NVDA lanes without inventing depth.
 const cmp=buildResearchPlot(s,'multi_compare','AAPL',30);
 assert.ok(cmp.marks.some(m=>m.label.includes('AAPL'))&&cmp.marks.some(m=>m.label.includes('NVDA')));
 // Level 1 equity source must NEVER populate Level 2 depth models.
 for(const model of ['height','canyon','wheel'] as const){
  assert.equal(buildResearchPlot(s,model,'AAPL',30).marks.length,0,model);
 }
});

test('equityBarResearch powers historical 3D equity models and isolates symbols cleanly',()=>{
 const rawBars=Array.from({length:20},(_,i)=>({timestamp:`2026-01-${String(i+1).padStart(2,'0')}T00:00:00Z`,open:100+i,high:102+i,low:99+i,close:101+i,volume:1000+i*50}));
 const s=equityBarResearch('NVDA',rawBars,'HISTORICAL_SYNTHETIC');
 assert.equal(s.origin,'HISTORICAL_SYNTHETIC');
 assert.deepEqual(s.symbols,['NVDA']);
 assert.deepEqual(compatibleModels(s,'NVDA'),['equity_trades','price_return','realized_vol','dome']);
 for(const model of ['equity_trades','price_return','realized_vol','dome'] as const){
  const p=buildResearchPlot(s,model,'NVDA',20);
  assert.ok(p.marks.length>0,model);
 }
 // Historical OHLCV bars must never fabricate bid/ask spread or depth.
 for(const model of ['height','canyon','wheel','ribbon','quote_liquidity'] as const){
  assert.equal(buildResearchPlot(s,model,'NVDA',20).marks.length,0,model);
 }
 // Switching to another symbol yields zero leaked marks.
 assert.equal(buildResearchPlot(s,'price_return','AAPL',20).marks.length,0);
});
