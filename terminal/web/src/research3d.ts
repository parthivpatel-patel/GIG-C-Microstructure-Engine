/** Bounded research-only projections. Exact integers stay in labels; binary64 is display geometry only. */
import type {TerminalState} from './contracts';
import type {Observation} from './LiveMarket';
import {formatPrice,formatQuantity,formatReturn,formatVolatility,linearTicks,sampleTimeTicks,type Tick} from './axisFormat.ts';
export const MODELS = [
 ['height','Order-book height-map surface'],
 ['canyon','V-canyon liquidity'],
 ['events','Order-event voxels / point cloud'],
 ['vwap','VWAP liquidity corridor'],
 ['flow','Order-flow streamlines / VPIN'],
 ['wheel','Cylindrical market-depth wheel'],
 ['dome','Volatility dome'],
 ['ribbon','Bid-ask spread ribbon'],
 ['quote_liquidity','Quote-size & BBO liquidity'],
 ['quote_imbalance','Quote-size imbalance'],
 ['equity_trades','Price & trade-volume landscape'],
 ['price_return','Price & return evolution'],
 ['realized_vol','Realized volatility horizons'],
 ['multi_compare','Multi-security return comparison'],
] as const;
export type ResearchModel=typeof MODELS[number][0];
export type BookSample={ordinal:number;time:string;symbol:string;scale:string;quantityScale:string;bids:{price_ticks:string;quantity:string}[];asks:{price_ticks:string;quantity:string}[]};
export type ResearchEvent={ordinal:number;time:string;symbol:string;kind:'ADD'|'CANCEL'|'DELETE'|'EXECUTE';order:string;side:'bid'|'ask';price:string;quantity:string;aggressor?:'buy'|'sell'};
export type QuoteSample={ordinal:number;time:string;symbol:string;bid:string;ask:string;bidSize:string;askSize:string;scale:string;state:string};
export type TradeSample={ordinal:number;time:string;symbol:string;price:string;size:string;scale:string;state:string};
export type BarSample={ordinal:number;time:string;symbol:string;open:string;high:string;low:string;close:string;volume:string};
export type ResearchSource={id:string;origin:string;provider:string;coverage:string;symbols:string[];books:BookSample[];events:ResearchEvent[];quotes:QuoteSample[];trades?:TradeSample[];bars?:BarSample[];notes:string[];barDerived?:{ordinal:number;time:string;symbol:string;close:string;variation:number|null}[]};
export type Mark={x:number;y:number;z:number;value:number;label:string;color:string;ordinal:number};
export type Surface={vertices:number[];indices:number[];color:string};
/** How the renderer should draw the plot: purpose-built geometry per model family. */
export type PlotStyle='terrain'|'bars'|'points'|'surface'|'ribbon'|'curtain'|'paths';
/**
 * Regular liquidity heightfield: rows are retained snapshots, columns are occupied prices.
 * Heights are NaN (holes) outside a snapshot's displayed price range; inside it, a price
 * with no displayed level has zero displayed quantity. Values are exact integer strings.
 */
export type Terrain={rows:number;cols:number;x:number[];z:number[];y:number[];side:number[];values:string[];prices:string[];times:string[];ordinals:number[];scale:string;quantityScale:string;cumulative:boolean};
export type Plot={marks:Mark[];lines:{points:number[][];color:string}[];surfaces:Surface[];axes:[string,string,string];notes:string[];summary:string[];style?:PlotStyle;titles?:[string,string,string];ticks?:{x:Tick[];y:Tick[];z:Tick[]};terrain?:Terrain};
const uint=/^(0|[1-9][0-9]{0,38})$/;
function integer(v:string,positive=false){if(!uint.test(v)||positive&&BigInt(v)===0n)throw Error('Invalid exact research integer');return BigInt(v)}
export function ratio(n:bigint,d:bigint){if(d<=0n)throw Error('Invalid research scale');const value=Number(n)/Number(d);if(!Number.isFinite(value))throw Error('Research display ratio outside binary64 range');return value}
export function decimal(v:string){if(!/^(0|[1-9][0-9]{0,29})(\.[0-9]{1,18})?$/.test(v))throw Error('Invalid source decimal');const [a,b='']=v.split('.');return {n:BigInt(a+b),d:10n**BigInt(b.length)}}
function scaled(v:string,scale:string){return ratio(integer(v),integer(scale,true))}
function rationalToNumber(value:string):number{
 const [n,d='1']=value.split('/');
 return ratio(integer(n),integer(d,true));
}
export function nativeResearch(history:TerminalState[]):ResearchSource{
 const last=history.at(-1),notes=['Snapshot history is coalesced and incomplete;no order events or executions are inferred from depth changes.'];
 const relevant=last?history.slice(-48).filter(f=>f.instrument===last.instrument&&f.provider===last.provider&&f.origin===last.origin&&f.mode===last.mode&&f.price_scale===last.price_scale&&String(f.quantity_scale||'1')===String(last.quantity_scale||'1')&&f.provenance.session_segment===last.provenance.session_segment&&['dataset','fixture_sha256','recording_sha256','clock','complete_initialization'].every(k=>f.provenance[k]===last.provenance[k])):[];
 let previous=-1;const books:BookSample[]=[];
 for(const f of relevant){
  let ordinal=f.position;
  if(f.mode==='LIVE'){
   try{
    const rev=integer(String(f.revision||'0'));
    const num=Number(rev);
    if(Number.isSafeInteger(num)&&num>0)ordinal=num;
   }catch{}
  }
  if(ordinal<=previous){notes.push('Non-increasing snapshot position excluded.');continue}
  previous=ordinal;
  const sides=[f.book.bids.slice(0,12),f.book.asks.slice(0,12)];let valid=true;try{integer(f.price_scale,true);integer(String(f.quantity_scale||'1'),true);sides.forEach((ls,s)=>ls.forEach((l,i)=>{integer(l.price_ticks,true);integer(l.quantity,true);if(i&&(s===0?BigInt(ls[i-1].price_ticks)<=BigInt(l.price_ticks):BigInt(ls[i-1].price_ticks)>=BigInt(l.price_ticks)))valid=false}));if(sides.every(s=>s.length)&&BigInt(sides[0][0].price_ticks)>BigInt(sides[1][0].price_ticks))valid=false}catch{valid=false}
  if(!valid){notes.push('Malformed or crossed snapshot excluded.');continue}books.push({ordinal,time:f.source_timestamp_ns||f.replay_time_ns||'UNAVAILABLE',symbol:f.instrument,scale:f.price_scale,quantityScale:String(f.quantity_scale||'1'),bids:sides[0],asks:sides[1]});
 }
 return {id:'native-retained',origin:last?.origin||'UNAVAILABLE',provider:last?.provider||'unavailable',coverage:`${last?.mode||'NO SOURCE'} · supplied native snapshot depth only · at most12 levels/side`,symbols:last?[last.instrument]:[],books,events:[],quotes:[],notes:[...new Set(notes)]};
}
export function levelOneResearch(rows:Observation[],symbols:string[]):ResearchSource{
 const quotes:QuoteSample[]=[],trades:TradeSample[]=[],bars:BarSample[]=[],notes=['IEX venue-limited Level 1 only;no SIP/NBBO,displayed depth,order identities,or trade-direction classification.'];
 const generation=Math.max(-1,...rows.slice(-256).map(r=>r.generation));let priorQuote=-1,priorTrade=-1,priorBar=-1;const lastTime=new Map<string,bigint>();let origin='UNAVAILABLE';
 for(const r of rows.slice(-256)){
  if(r.generation!==generation||!symbols.includes(r.symbol))continue;
  const evidence=(r as Observation&{origin?:string}).origin;
  if(!['HISTORICAL_SYNTHETIC','OBSERVED_OFFICIAL_RESPONSE'].includes(evidence||'')){notes.push('Unverified source-origin observations excluded.');continue}
  if(origin!=='UNAVAILABLE'&&origin!==evidence){notes.push('Mixed-origin input rejected.');return {id:'iex-retained',origin:'UNAVAILABLE',provider:'alpaca / iex',coverage:'MIXED ORIGIN REJECTED',symbols,books:[],events:[],quotes:[],trades:[],bars:[],notes}}
  origin=evidence!;
  if(r.out_of_order||r.state==='UNAVAILABLE')continue;
  if(r.kind==='quote'){
   if(r.receipt_index<=priorQuote)continue;
   try{const bid=decimal(r.data.bid),ask=decimal(r.data.ask),bs=decimal(r.data.bid_size),as=decimal(r.data.ask_size),time=integer(r.source_timestamp_ns);if(bid.n===0n||ask.n*bid.d<bid.n*ask.d||time<(lastTime.get(r.symbol)??0n))continue;
    const scale=10n**18n;integer((bid.n*(scale/bid.d)).toString(),true);integer((ask.n*(scale/ask.d)).toString(),true);quotes.push({ordinal:r.receipt_index,time:r.source_timestamp_ns,symbol:r.symbol,bid:(bid.n*(scale/bid.d)).toString(),ask:(ask.n*(scale/ask.d)).toString(),bidSize:`${bs.n}/${bs.d}`,askSize:`${as.n}/${as.d}`,scale:scale.toString(),state:r.state});priorQuote=r.receipt_index;lastTime.set(r.symbol,time);
   }catch{notes.push('Malformed quote excluded.')}
  }else if(r.kind==='trade'){
   if(r.receipt_index<=priorTrade)continue;
   try{const px=decimal(r.data.price),sz=decimal(r.data.size);integer(r.source_timestamp_ns);if(px.n===0n||sz.n===0n)continue;
    const scale=10n**18n;trades.push({ordinal:r.receipt_index,time:r.source_timestamp_ns,symbol:r.symbol,price:(px.n*(scale/px.d)).toString(),size:`${sz.n}/${sz.d}`,scale:scale.toString(),state:r.state});priorTrade=r.receipt_index;
   }catch{notes.push('Malformed trade excluded.')}
  }else if(r.kind==='bar'){
   if(r.receipt_index<=priorBar)continue;
   const open=String(r.data.open??''),high=String(r.data.high??''),low=String(r.data.low??''),close=String(r.data.close??''),volume=String(r.data.volume??'0');
   const cNum=Number(close),vNum=Number(volume);
   if(Number.isFinite(cNum)&&cNum>0&&Number.isFinite(vNum)&&vNum>=0){
    bars.push({ordinal:r.receipt_index,time:r.source_timestamp_ns||r.timestamp,symbol:r.symbol,open,high,low,close,volume});
    priorBar=r.receipt_index;
   }
  }
 }
 return {id:'iex-retained',origin,provider:'alpaca / iex',coverage:'IEX venue-limited Level 1 only · retained quotes, trades & minute bars · current connection generation only',symbols:symbols.slice(0,30),books:[],events:[],quotes,trades,bars,notes:[...new Set(notes)]};
}
export function equityBarResearch(symbol:string,rawBars:{timestamp?:string;time?:string;open?:string|number;high?:string|number;low?:string|number;close?:string|number;volume?:string|number}[],origin='UNAVAILABLE',provider='alpaca / historical bars'):ResearchSource{
 const bars:BarSample[]=[],barDerived:{ordinal:number;time:string;symbol:string;close:string;variation:number|null}[]=[];
 const closes:number[]=[];
 for(const [idx,b] of rawBars.slice(-256).entries()){
  const open=String(b.open??''),high=String(b.high??''),low=String(b.low??''),close=String(b.close??''),volume=String(b.volume??'0');
  const time=String(b.timestamp??b.time??'UNAVAILABLE');
  const cNum=Number(close),vNum=Number(volume);
  if(!Number.isFinite(cNum)||cNum<=0||!Number.isFinite(vNum)||vNum<0)continue;
  const ordinal=idx+1;
  bars.push({ordinal,time,symbol,open,high,low,close,volume});
  closes.push(cNum);
  let variation:number|null=null;
  if(closes.length>=9){
   const w=closes.slice(-9);
   const v=Math.sqrt(w.slice(1).reduce((s,c,i)=>s+Math.log(c/w[i])**2,0));
   if(Number.isFinite(v))variation=v;
  }
  barDerived.push({ordinal,time,symbol,close,variation});
 }
 return {id:'historical-bars',origin:bars.length?origin:'UNAVAILABLE',provider,coverage:'Historical OHLCV bars only · no order book depth or Level 1 quotes implied',symbols:symbol?[symbol]:[],books:[],events:[],quotes:[],bars,barDerived,notes:['Historical OHLCV bars only; no bid/ask spread or depth inferred from bar closes.']};
}
export function compatibleModels(source:ResearchSource,symbol:string):ResearchModel[]{
 const hasBooks=source.books.some(b=>b.symbol===symbol&&(b.bids.length>0||b.asks.length>0));
 const hasEvents=source.events.some(e=>e.symbol===symbol);
 const hasQuotes=source.quotes.some(q=>q.symbol===symbol)||source.books.some(b=>b.symbol===symbol&&b.bids.length>0&&b.asks.length>0);
 const hasTrades=(source.trades||[]).some(t=>t.symbol===symbol);
 const hasBars=(source.bars||[]).some(b=>b.symbol===symbol);
 const hasBarDerived=(source.barDerived||[]).some(b=>b.symbol===symbol&&b.variation!==null);
 const activeSymbolsWithPrice=new Set<string>([
  ...source.quotes.map(q=>q.symbol),
  ...(source.trades||[]).map(t=>t.symbol),
  ...(source.bars||[]).map(b=>b.symbol),
  ...source.books.filter(b=>b.bids.length>0&&b.asks.length>0).map(b=>b.symbol),
 ]);
 const out:ResearchModel[]=[];
 if(hasBooks)out.push('height','canyon','wheel');
 if(hasEvents)out.push('events','vwap','flow');
 if(hasQuotes)out.push('ribbon','quote_liquidity','quote_imbalance');
 if(hasTrades||hasBars)out.push('equity_trades');
 if(hasQuotes||hasTrades||hasBars)out.push('price_return','realized_vol');
 if(hasBarDerived||hasQuotes)out.push('dome');
 if(activeSymbolsWithPrice.size>=2)out.push('multi_compare');
 return [...new Set(out)];
}
/** Authored two-symbol fixture v1: no exchange observation or native engine replacement. */
export function syntheticResearch():ResearchSource{
 const books:BookSample[]=[],events:ResearchEvent[]=[];let n=0;
 for(const [s,symbol] of ['DEMO-A','DEMO-B'].entries()){
  const orders=new Map<string,{side:'bid'|'ask';price:string;quantity:bigint}>();const base=10000+s*5000;
  const apply=(kind:ResearchEvent['kind'],order:string,side:'bid'|'ask',price:string,quantity:bigint)=>{
   const ordinal=++n,time=String(BigInt(ordinal)*1_000_000n),before=orders.get(order);
   if(kind==='ADD')orders.set(order,{side,price,quantity});else if(before){before.quantity-=quantity;if(!before.quantity)orders.delete(order)}
   events.push({ordinal,time,symbol,kind,order,side,price,quantity:String(quantity),...(kind==='EXECUTE'?{aggressor:side==='ask'?'buy' as const:'sell' as const}:{})});
   const sideBook=(side:'bid'|'ask')=>{const totals=new Map<string,bigint>();for(const o of orders.values())if(o.side===side)totals.set(o.price,(totals.get(o.price)||0n)+o.quantity);return [...totals].sort((a,b)=>Number(BigInt(side==='bid'?b[0]:a[0])-BigInt(side==='bid'?a[0]:b[0]))).map(([price_ticks,q])=>({price_ticks,quantity:String(q)}))};
   books.push({ordinal,time,symbol,scale:'100',quantityScale:'1',bids:sideBook('bid'),asks:sideBook('ask')});
  };
  for(const side of ['bid','ask'] as const)for(let i=0;i<6;i++)apply('ADD',`${symbol}-${side}-${i}`,side,String(base+(side==='bid'?-2-i:2+i)),BigInt(100+i*10));
  for(let i=0;i<36;i++){const side=i%2?'bid':'ask',price=String(base+(side==='bid'?-2:2)),id=`${symbol}-extra-${i}`;apply('ADD',id,side,price,30n+BigInt(i%4)*5n);apply(i%5===0?'CANCEL':'EXECUTE',id,side,price,10n);apply('DELETE',id,side,price,20n+BigInt(i%4)*5n)}
 }
 return {id:'authored-research-v1',origin:'HISTORICAL_SYNTHETIC',provider:'GIG authored fixture v1 · not exchange data',coverage:'Two declared synthetic symbols · known fixture order identities and execution directions · no real-world clock',symbols:['DEMO-A','DEMO-B'],books,events,quotes:[],notes:['Authored fixture generated independently of native replay. All event quantities and directions are declared,not inferred.']};
}
export function executionVwap(events:ResearchEvent[]){let numerator=0n,quantity=0n;return events.filter(e=>e.kind==='EXECUTE').map(e=>{const q=integer(e.quantity,true);numerator+=integer(e.price,true)*q;quantity+=q;return {event:e,numerator,quantity}})}
/** Equal-volume buckets,split exactly;rolling mean of absolute directional imbalance. No classifier. */
export function vpinBuckets(events:ResearchEvent[],bucket=20n,window=4){
 if(bucket<=0n||!Number.isSafeInteger(window)||window<1||window>32||events.length>512)throw Error('Invalid bounded VPIN configuration');
 const completed:{ordinal:number;buy:bigint;sell:bigint;vpin:number|null}[]=[];let buy=0n,sell=0n;
 for(const e of events.filter(e=>e.kind==='EXECUTE')){if(!e.aggressor)return {buckets:[],reason:'Execution direction unavailable;VPIN not computed.'};let q=integer(e.quantity,true);if(q>100000n)return {buckets:[],reason:'Execution exceeds bounded bucket-work budget.'};while(q){const used=q<bucket-buy-sell?q:bucket-buy-sell;if(e.aggressor==='buy')buy+=used;else sell+=used;q-=used;if(buy+sell===bucket){if(completed.length>=512)return {buckets:[],reason:'VPIN bucket-work budget exceeded.'};const sums=[...(window>1?completed.slice(-(window-1)):[]),{buy,sell}];const vpin=sums.length>=window?ratio(sums.slice(-window).reduce((sum,b)=>sum+(b.buy>b.sell?b.buy-b.sell:b.sell-b.buy),0n),bucket*BigInt(window)):null;completed.push({ordinal:e.ordinal,buy,sell,vpin});buy=0n;sell=0n}}}
 return {buckets:completed,reason:`Equal-volume ${bucket} source units;rolling ${window} completed buckets;incomplete final bucket excluded. Toy uncalibrated VPIN;not toxicity evidence.`};
}
function quotesFor(books:BookSample[],quotes:QuoteSample[]){return quotes.length?quotes:books.filter(b=>b.bids.length&&b.asks.length).map(b=>({ordinal:b.ordinal,time:b.time,symbol:b.symbol,bid:b.bids[0].price_ticks,ask:b.asks[0].price_ticks,bidSize:b.bids[0].quantity,askSize:b.asks[0].quantity,scale:b.scale,state:'RETAINED SNAPSHOT'}))}
/** Exact research projection plus presentation metadata for the renderer. */
export function buildResearchPlot(source:ResearchSource,model:ResearchModel,symbol:string,end:number,depth=6,side:'both'|'bid'|'ask'='both'):Plot{
 const out=buildCorePlot(source,model,symbol,end,depth,side);
 try{decoratePlot(out,source,model,symbol,end,depth,side)}catch{/* presentation metadata is optional; exact marks stand alone */}
 return out;
}
function buildCorePlot(source:ResearchSource,model:ResearchModel,symbol:string,end:number,depth=6,side:'both'|'bid'|'ask'='both'):Plot{
 const out:Plot={marks:[],lines:[],surfaces:[],axes:['SOURCE PRICE','SOURCE QUANTITY','CAPTURE ORDINAL'],notes:[...source.notes],summary:[]};
 if(!Number.isSafeInteger(end)||!Number.isSafeInteger(depth)||depth<1||depth>12)throw Error('Invalid bounded research view');
 if(model==='dome'&&source.barDerived){
  if(source.barDerived.length>256)throw Error('Historical bar geometry budget');
  const bars=source.barDerived.filter(r=>r.symbol===symbol&&r.ordinal<=end),values=bars.filter(r=>r.variation!==null&&Number.isFinite(r.variation)&&r.variation>=0),maximum=Math.max(0,...values.map(r=>r.variation!))||1,first=bars[0]?.ordinal||0,last=bars.at(-1)?.ordinal||first,vertices:number[]=[],indices:number[]=[];
  out.axes=['HISTORICAL BAR ORDINAL','TRAILING LOG-CLOSE VARIATION','MODELED CROSS-SECTION'];
  for(const [i,r] of values.entries()){const x=(r.ordinal-first)/Math.max(1,last-first)*12-6,y=r.variation!/maximum*5;for(let j=0;j<=8;j++){const z=j/8*6-3;vertices.push(x,y*Math.sqrt(Math.max(0,1-(z/3)**2)),z);if(i&&j){const n=i*9+j;indices.push(n-10,n-9,n-1,n-9,n-1,n)}}out.marks.push({x,y,z:0,value:r.variation!,ordinal:r.ordinal,color:'#a78bfa',label:`${r.symbol} · trailing log-close variation ${r.variation};close ${r.close};time ${r.time}`})}
  if(indices.length)out.surfaces.push({vertices,indices,color:'#a78bfa'});out.summary.push(`Range 0→${Math.max(0,...values.map(r=>r.variation!)).toPrecision(4)}`,`${values.length} bar samples`,`End ${bars.at(-1)?.time||'unavailable'}`);out.notes.push('Modeled dome shape scaled only by supplied historical-return statistics.');return out;
 }
 const books=source.books.filter(b=>b.symbol===symbol&&b.ordinal<=end).slice(-32);
 const events=source.events.filter(e=>e.symbol===symbol&&e.ordinal<=end).slice(-256);
 const quotes=quotesFor(books,source.quotes.filter(q=>q.symbol===symbol&&q.ordinal<=end).slice(-128));
 const equityTrades=(source.trades||[]).filter(t=>t.symbol===symbol&&t.ordinal<=end).slice(-128);
 const bars=(source.bars||[]).filter(b=>b.symbol===symbol&&b.ordinal<=end).slice(-128);
 const ordinals=[...books,...events,...quotes,...equityTrades,...bars].map(x=>x.ordinal);
 const minO=ordinals.length?Math.min(...ordinals):0,maxO=ordinals.length?Math.max(...ordinals):0;
 const time=(v:number)=>(maxO===minO?0:(v-minO)/(maxO-minO)*8-4);
 const entries=books.flatMap(b=>(['bid','ask'] as const).filter(s=>side==='both'||s===side).flatMap(s=>b[s==='bid'?'bids':'asks'].slice(0,depth).map(l=>({b,s,p:BigInt(l.price_ticks),q:BigInt(l.quantity)}))));
 const prices=[...entries.map(e=>e.p),...events.map(e=>BigInt(e.price))],lo=prices.length?prices.reduce((a,b)=>a<b?a:b):0n,hi=prices.length?prices.reduce((a,b)=>a>b?a:b):1n,span=hi-lo||1n,x=(p:bigint)=>ratio(p-lo,span)*12-6,maxQ=entries.reduce((m,e)=>e.q>m?e.q:m,1n),color=(s:string)=>s==='bid'?'#2dd4a8':'#f26d7d';
 const label=(e:typeof entries[number])=>`${e.s.toUpperCase()} price ${e.p}/${e.b.scale};quantity ${e.q}/${e.b.quantityScale};capture ${e.b.ordinal};source/replay ns ${e.b.time}`;
 if(['height','canyon','wheel'].includes(model)&&!entries.length){out.notes.push('No supplied depth in this source/window. Level 1 quotes cannot populate this model.');return out}
 if(model==='height'||model==='canyon'){
  out.axes=model==='height'?['SOURCE PRICE (linear occupied range)','DISPLAYED QUANTITY (linear)','CAPTURE ORDINAL (not elapsed time)']:['SIGNED PRICE DISTANCE FROM EACH MID','CUMULATIVE SIDE QUANTITY','CAPTURE ORDINAL (not elapsed time)'];
  let maxC=1n;for(const b of books)for(const ls of [b.bids,b.asks]){const q=ls.slice(0,depth).reduce((n,l)=>n+BigInt(l.quantity),0n);if(q>maxC)maxC=q}
  const maxDistance=span||1n;
  for(const b of books){for(const s of ['bid','ask'] as const){if(side!=='both'&&side!==s)continue;let cumulative=0n;const path:number[][]=[];for(const e of entries.filter(e=>e.b===b&&e.s===s)){cumulative+=e.q;const mid=b.bids.length&&b.asks.length?BigInt(b.bids[0].price_ticks)+BigInt(b.asks[0].price_ticks):null;if(model==='canyon'&&mid===null)continue;const px=model==='height'?x(e.p):ratio(2n*e.p-mid!,2n*maxDistance)*12;const y=ratio(model==='height'?e.q:cumulative,model==='height'?maxQ:maxC)*5;out.marks.push({x:px,y,z:time(b.ordinal),value:scaled((model==='height'?e.q:cumulative).toString(),b.quantityScale),label:label(e)+(model==='canyon'?`;cumulative ${cumulative}`:''),color:color(s),ordinal:b.ordinal});path.push([px,y,time(b.ordinal)])}if(path.length>1)out.lines.push({points:path,color:color(s)})}}
  for(const s of ['bid','ask'] as const){const vertices:number[]=[],indices:number[]=[];for(let i=1;i<books.length;i++){const a=out.marks.filter(m=>m.ordinal===books[i-1].ordinal&&m.color===color(s)),b=out.marks.filter(m=>m.ordinal===books[i].ordinal&&m.color===color(s));for(let j=1;j<a.length;j++){const c=b.find(m=>m.x===a[j-1].x),d=b.find(m=>m.x===a[j].x);if(c&&d){const n=vertices.length/3;for(const m of [a[j-1],a[j],c,d])vertices.push(m.x,m.y,m.z);indices.push(n,n+1,n+2,n+1,n+3,n+2)}}}if(vertices.length)out.surfaces.push({vertices,indices,color:color(s)})}
  out.notes.push(model==='height'?'Surface joins only adjacent retained snapshots with matching occupied prices. Gaps stay holes;triangles are display interpolation,not additional observations.':'Separate discrete cumulative-liquidity walls;no trade flow inferred. Mid-relative price positions vary with each supplied snapshot.');
 }
 if(model==='events'){
  out.axes=['SOURCE EVENT PRICE','EVENT QUANTITY','CAPTURE ORDINAL'];const max=events.reduce((m,e)=>BigInt(e.quantity)>m?BigInt(e.quantity):m,1n);
  for(const e of events)if(side==='both'||e.side===side)out.marks.push({x:x(BigInt(e.price)),y:ratio(BigInt(e.quantity),max)*5,z:time(e.ordinal),value:Number(e.quantity),ordinal:e.ordinal,color:e.kind==='EXECUTE'?'#60a5fa':e.kind==='ADD'?color(e.side):'#c4a1f5',label:`${e.kind} ${e.side} order ${e.order};price ${e.price};quantity ${e.quantity};capture ${e.ordinal};ns ${e.time}`});
  out.notes.push('Explicit source events only. Snapshot differences cannot identify adds,cancels,executions,or queue identities.');
 }
 if(model==='vwap'){
  out.axes=['SOURCE PRICE','CUMULATIVE EXECUTED QUANTITY','CAPTURE ORDINAL'];const vwap=executionVwap(events),total=vwap.at(-1)?.quantity||1n;const points:number[][]=[];
  for(const v of vwap){const px=ratio(v.numerator-lo*v.quantity,span*v.quantity)*12-6,y=ratio(v.quantity,total)*5,z=time(v.event.ordinal);points.push([px,y,z]);out.marks.push({x:px,y,z,value:ratio(v.numerator,v.quantity),ordinal:v.event.ordinal,color:'#a78bfa',label:`Cumulative execution VWAP ${v.numerator}/${v.quantity} ticks;executed quantity ${v.quantity};capture ${v.event.ordinal};ns ${v.event.time}`})}
  if(points.length>1)out.lines.push({points,color:'#a78bfa'});for(const s of ['bid','ask'] as const){const rail=books.filter(b=>b[s==='bid'?'bids':'asks'].length).map(b=>[x(BigInt(b[s==='bid'?'bids':'asks'][0].price_ticks)),0,time(b.ordinal)]);if(rail.length>1)out.lines.push({points:rail,color:color(s)})}
  out.notes.push('VWAP uses explicit EXECUTE price×quantity only. Floor rails are supplied best quotes,not a forecast band or executable capacity. No execution history means VWAP unavailable.');
 }
 if(model==='flow'){
  out.axes=['CAPTURE ORDINAL','DECLARED EXECUTION QUANTITY','BUY (+) / SELL (−) FLOW'];const trades=events.filter(e=>e.kind==='EXECUTE'),max=trades.reduce((m,e)=>BigInt(e.quantity)>m?BigInt(e.quantity):m,1n);
  for(const e of trades)if(e.aggressor){const y=ratio(BigInt(e.quantity),max)*5,z=e.aggressor==='buy'?3:-3,px=time(e.ordinal)*1.5;out.lines.push({points:[[px,0,0],[px,y*.5,z*.25],[px,y,z]],color:e.aggressor==='buy'?color('bid'):color('ask')});out.marks.push({x:px,y,z,value:Number(e.quantity),ordinal:e.ordinal,color:e.aggressor==='buy'?color('bid'):color('ask'),label:`Declared ${e.aggressor} execution ${e.quantity};price ${e.price};capture ${e.ordinal};ns ${e.time}`})}
  const buckets=vpinBuckets(events);out.summary.push(`VPIN: ${buckets.buckets.at(-1)?.vpin??'unavailable'}`,`Completed volume buckets: ${buckets.buckets.length}`);out.notes.push(buckets.reason,'Streamlines connect declared execution-direction glyphs;not measured fluid trajectories. Quotes/unsigned prints cannot establish VPIN.');
 }
 if(model==='wheel'){
  out.axes=['ANGLE = SIDE / OCCUPIED LEVEL RANK','CAPTURE ORDINAL','RADIUS = DISPLAYED QUANTITY'];
  for(const b of books){for(const s of ['bid','ask'] as const){const group=entries.filter(e=>e.b===b&&e.s===s);for(const [rank,e] of group.entries()){const angle=(s==='bid'?Math.PI:0)+(rank+.5)/depth*Math.PI,r=1+ratio(e.q,maxQ)*4,px=Math.cos(angle)*r,z=Math.sin(angle)*r,y=(time(b.ordinal)+4)/8*5;out.marks.push({x:px,y,z,value:scaled(e.q.toString(),b.quantityScale),ordinal:b.ordinal,color:color(s),label:label(e)+`;side rank ${rank+1};angle categorical,not price distance`});out.lines.push({points:[[Math.cos(angle),y,Math.sin(angle)],[px,y,z]],color:color(s)})}}}
  out.notes.push('Cylinder slices are retained capture ordinals;angular position is categorical side/rank. Radius is linear quantity,not price. No continuous circular market or hidden liquidity implied.');
 }
 if(model==='ribbon'){
  out.axes=['CAPTURE ORDINAL','SOURCE BID / ASK PRICE','BID / ASK EDGE'];
  if(quotes.length){const common=quotes[0].scale,eligible=quotes.filter(q=>q.scale===common),p=eligible.flatMap(q=>[BigInt(q.bid),BigInt(q.ask)]),low=p.reduce((a,b)=>a<b?a:b),high=p.reduce((a,b)=>a>b?a:b),range=high-low||1n,vertices:number[]=[],indices:number[]=[];for(const [i,q] of eligible.entries()){const px=time(q.ordinal)*1.5,yb=ratio(BigInt(q.bid)-low,range)*5,ya=ratio(BigInt(q.ask)-low,range)*5;vertices.push(px,yb,-1,px,ya,1);if(i){const n=i*2;indices.push(n-2,n-1,n,n-1,n,n+1)}out.marks.push({x:px,y:yb,z:-1,value:scaled((BigInt(q.ask)-BigInt(q.bid)).toString(),q.scale),ordinal:q.ordinal,color:color('bid'),label:`Bid ${q.bid}/${q.scale};ask ${q.ask}/${q.scale};exact spread ${(BigInt(q.ask)-BigInt(q.bid))}/${q.scale};capture ${q.ordinal};ns ${q.time};${q.state}`});out.marks.push({...out.marks.at(-1)!,y:ya,z:1,color:color('ask')})}if(indices.length)out.surfaces.push({vertices,indices,color:'#58c4dc'})}
  out.notes.push('Ribbon joins discrete best quotes for display;gaps and unobserved path are unknown. No depth or NBBO inference.');
 }
 if(model==='quote_liquidity'){
  out.axes=['CAPTURE ORDINAL','BEST QUOTE SIZE','BID (−) / ASK (+)'];
  if(quotes.length){
   const sizes=quotes.flatMap(q=>[rationalToNumber(q.bidSize),rationalToNumber(q.askSize)]).filter(Number.isFinite);
   const maxS=Math.max(1,...sizes);
   const bidRail:number[][]=[],askRail:number[][]=[];
   for(const q of quotes){
    const px=time(q.ordinal)*1.5,bs=rationalToNumber(q.bidSize),as=rationalToNumber(q.askSize);
    const yb=bs/maxS*5,ya=as/maxS*5;
    bidRail.push([px,yb,-2]);askRail.push([px,ya,2]);
    out.lines.push({points:[[px,0,-2],[px,yb,-2]],color:color('bid')});
    out.lines.push({points:[[px,0,2],[px,ya,2]],color:color('ask')});
    out.marks.push({x:px,y:yb,z:-2,value:bs,ordinal:q.ordinal,color:color('bid'),label:`${symbol} L1 bid size ${q.bidSize};bid ${q.bid}/${q.scale};capture ${q.ordinal};ns ${q.time}`});
    out.marks.push({x:px,y:ya,z:2,value:as,ordinal:q.ordinal,color:color('ask'),label:`${symbol} L1 ask size ${q.askSize};ask ${q.ask}/${q.scale};capture ${q.ordinal};ns ${q.time}`});
   }
   if(bidRail.length>1)out.lines.push({points:bidRail,color:color('bid')});
   if(askRail.length>1)out.lines.push({points:askRail,color:color('ask')});
   out.notes.push('Level 1 best-quote sizes only; does not represent Level 2 order book depth.');
  }
 }
 if(model==='quote_imbalance'){
  out.axes=['CAPTURE ORDINAL','MIDPRICE (normalized)','BBO SIZE IMBALANCE (−1 to +1)'];
  if(quotes.length){
   const mids=quotes.map(q=>(scaled(q.bid,q.scale)+scaled(q.ask,q.scale))/2);
   const loM=Math.min(...mids),hiM=Math.max(...mids),spanM=hiM-loM||1;
   for(const [i,q] of quotes.entries()){
    const bs=rationalToNumber(q.bidSize),as=rationalToNumber(q.askSize);
    const denom=bs+as;
    if(!Number.isFinite(denom)||denom<=0)continue;
    const imb=(bs-as)/denom;
    const px=time(q.ordinal)*1.5,y=(mids[i]-loM)/spanM*4.4+0.4,z=imb*3;
    out.marks.push({x:px,y,z,value:imb,ordinal:q.ordinal,color:imb>=0?color('bid'):color('ask'),label:`${symbol} L1 quote imbalance ${(imb*100).toFixed(1)}% (bid ${q.bidSize} / ask ${q.askSize});mid ${mids[i].toPrecision(6)};capture ${q.ordinal}`});
   }
   out.notes.push('Level 1 best-quote size imbalance (bid−ask)/(bid+ask); does not infer hidden depth.');
  }
 }
 if(model==='multi_compare'){
  out.axes=['CAPTURE ORDINAL','CUMULATIVE RETURN (bps)','SECURITY LANE'];
  const laneSymbols=source.symbols.slice(0,4);
  const laneColors=['#38bdf8','#22d3a6','#f59e0b','#a78bfa'];
  const seriesBySym=laneSymbols.map(sym=>{
   const qs=quotesFor(source.books.filter(b=>b.symbol===sym&&b.ordinal<=end).slice(-64),source.quotes.filter(q=>q.symbol===sym&&q.ordinal<=end).slice(-128));
   const bs=(source.bars||[]).filter(b=>b.symbol===sym&&b.ordinal<=end).slice(-128);
   const ts=(source.trades||[]).filter(t=>t.symbol===sym&&t.ordinal<=end).slice(-128);
   const pts=qs.length
    ?qs.map(q=>({ordinal:q.ordinal,time:q.time,price:(scaled(q.bid,q.scale)+scaled(q.ask,q.scale))/2}))
    :bs.length
     ?bs.map(b=>({ordinal:b.ordinal,time:b.time,price:Number(b.close)}))
     :ts.map(t=>({ordinal:t.ordinal,time:t.time,price:scaled(t.price,t.scale)}));
   return {sym,pts};
  }).filter(x=>x.pts.length>=1);
  if(seriesBySym.length>=2){
   const allOrds=seriesBySym.flatMap(x=>x.pts.map(p=>p.ordinal));
   const loO=Math.min(...allOrds),hiO=Math.max(...allOrds),spO=hiO-loO||1;
   const allBps=seriesBySym.flatMap(x=>{const base=x.pts[0].price||1;return x.pts.map(p=>(p.price/base-1)*10000)});
   const loB=Math.min(0,...allBps),hiB=Math.max(0,...allBps),spB=hiB-loB||1;
   seriesBySym.forEach(({sym,pts},lane)=>{
    const base=pts[0].price||1;
    const z=seriesBySym.length===1?0:lane/(seriesBySym.length-1)*6-3;
    const col=laneColors[lane%laneColors.length];
    const linePts:number[][]=[];
    for(const p of pts){
     const bps=(p.price/base-1)*10000;
     const px=((p.ordinal-loO)/spO*8-4)*1.5;
     const y=(bps-loB)/spB*4.8+0.1;
     linePts.push([px,y,z]);
     out.marks.push({x:px,y,z,value:bps,ordinal:p.ordinal,color:col,label:`${sym} ${bps>=0?'+':''}${bps.toFixed(1)} bp (price ${p.price.toPrecision(6)});ordinal ${p.ordinal}`});
    }
    if(linePts.length>1)out.lines.push({points:linePts,color:col});
   });
   out.notes.push('Relative basis-point change from each security’s first retained observation in the active window.');
  }
 }
 if(model==='equity_trades'){
  out.axes=['OBSERVATION ORDINAL','TRADE / BAR VOLUME','SOURCE PRICE'];
  const execs=events.filter(e=>e.kind==='EXECUTE');
  const pts=equityTrades.length
   ?equityTrades.map(t=>({ordinal:t.ordinal,price:scaled(t.price,t.scale),vol:rationalToNumber(t.size),time:t.time,kind:'IEX trade'}))
   :bars.length
    ?bars.map(b=>({ordinal:b.ordinal,price:Number(b.close),vol:Number(b.volume),time:b.time,kind:'Historical bar'}))
    :execs.map(e=>({ordinal:e.ordinal,price:Number(e.price),vol:Number(e.quantity),time:e.time,kind:'Execution'}));
  if(pts.length){
   const loP=Math.min(...pts.map(p=>p.price)),hiP=Math.max(...pts.map(p=>p.price)),spanP=hiP-loP||1;
   const maxV=Math.max(1,...pts.map(p=>p.vol));
   const ridge:number[][]=[];
   for(const p of pts){
    const px=time(p.ordinal)*1.5,y=p.vol/maxV*5,z=(p.price-loP)/spanP*6-3;
    ridge.push([px,y,z]);
    out.lines.push({points:[[px,0,z],[px,y,z]],color:'#58c4dc'});
    out.marks.push({x:px,y,z,value:p.vol,ordinal:p.ordinal,color:'#58c4dc',label:`${symbol} ${p.kind} price ${p.price};volume ${p.vol};ordinal ${p.ordinal};time ${p.time}`});
   }
   if(ridge.length>1)out.lines.push({points:ridge,color:'#a78bfa'});
   out.notes.push('Unsigned observed prints or historical OHLCV bar volumes; no inferred aggressor direction.');
  }
 }
 if(model==='price_return'){
  out.axes=['OBSERVATION ORDINAL','PRICE (normalized)','STEP LOG-RETURN'];
  const series=bars.length
   ?bars.map(b=>({ordinal:b.ordinal,price:Number(b.close),time:b.time}))
   :equityTrades.length
    ?equityTrades.map(t=>({ordinal:t.ordinal,price:scaled(t.price,t.scale),time:t.time}))
    :quotes.map(q=>({ordinal:q.ordinal,price:(scaled(q.bid,q.scale)+scaled(q.ask,q.scale))/2,time:q.time}));
  if(series.length>=2){
   const loP=Math.min(...series.map(s=>s.price)),hiP=Math.max(...series.map(s=>s.price)),spanP=hiP-loP||1;
   const returns=series.map((s,i)=>i?Math.log(s.price/series[i-1].price):0);
   const maxR=Math.max(1e-9,...returns.map(Math.abs));
   const path:number[][]=[],vertices:number[]=[],indices:number[]=[];
   for(const [i,s] of series.entries()){
    const px=time(s.ordinal)*1.5,y=(s.price-loP)/spanP*5,r=returns[i],z=r/maxR*3;
    path.push([px,y,z]);
    vertices.push(px,y,0,px,y,z);
    if(i){const n=i*2;indices.push(n-2,n-1,n,n-1,n,n+1)}
    out.marks.push({x:px,y,z,value:r,ordinal:s.ordinal,color:r>=0?color('bid'):color('ask'),label:`${symbol} price ${s.price.toPrecision(6)};log-return ${r.toExponential(3)};ordinal ${s.ordinal};time ${s.time}`});
   }
   if(path.length>1)out.lines.push({points:path,color:'#58c4dc'});
   if(indices.length)out.surfaces.push({vertices,indices,color:'#58c4dc'});
   out.notes.push('Discrete step log-returns between consecutive retained observations.');
  }
 }
 if(model==='realized_vol'){
  out.axes=['OBSERVATION ORDINAL','REALIZED VOLATILITY (non-annualized)','SAMPLING HORIZON'];
  const series=bars.length
   ?bars.map(b=>({ordinal:b.ordinal,price:Number(b.close),time:b.time}))
   :quotes.map(q=>({ordinal:q.ordinal,price:(scaled(q.bid,q.scale)+scaled(q.ask,q.scale))/2,time:q.time}));
  const horizons=[4,8,16,32].filter(h=>series.length>h);
  if(horizons.length){
   const logR=series.slice(1).map((s,i)=>Math.log(s.price/series[i].price));
   const grid:{h:number;idx:number;ordinal:number;time:string;vol:number}[][]=[];
   let maxVol=0;
   for(const h of horizons){
    const row:{h:number;idx:number;ordinal:number;time:string;vol:number}[]=[];
    for(let i=h;i<series.length;i++){
     const seg=logR.slice(i-h,i);
     const vol=Math.sqrt(seg.reduce((acc,r)=>acc+r*r,0));
     if(Number.isFinite(vol)){maxVol=Math.max(maxVol,vol);row.push({h,idx:i,ordinal:series[i].ordinal,time:series[i].time,vol})}
    }
    grid.push(row);
   }
   const norm=maxVol||1;
   for(const [hi,row] of grid.entries()){
    const z=horizons.length===1?0:hi/(horizons.length-1)*6-3;
    const pts:number[][]=[];
    for(const item of row){
     const px=time(item.ordinal)*1.5,y=item.vol/norm*5;
     pts.push([px,y,z]);
     out.marks.push({x:px,y,z,value:item.vol,ordinal:item.ordinal,color:'#a78bfa',label:`${symbol} ${item.h}-step realized vol ${item.vol.toPrecision(5)};ordinal ${item.ordinal};time ${item.time}`});
    }
    if(pts.length>1)out.lines.push({points:pts,color:'#a78bfa'});
   }
   if(grid.length>=2){
    const vertices:number[]=[],indices:number[]=[];
    for(let hi=1;hi<grid.length;hi++){
     const z0=(hi-1)/(horizons.length-1)*6-3,z1=hi/(horizons.length-1)*6-3;
     const map0=new Map(grid[hi-1].map(r=>[r.ordinal,r]));
     const shared=grid[hi].filter(r=>map0.has(r.ordinal));
     for(let j=1;j<shared.length;j++){
      const a0=map0.get(shared[j-1].ordinal)!,a1=map0.get(shared[j].ordinal)!,b0=shared[j-1],b1=shared[j];
      const n=vertices.length/3;
      vertices.push(
       time(a0.ordinal)*1.5,a0.vol/norm*5,z0,
       time(a1.ordinal)*1.5,a1.vol/norm*5,z0,
       time(b0.ordinal)*1.5,b0.vol/norm*5,z1,
       time(b1.ordinal)*1.5,b1.vol/norm*5,z1,
      );
      indices.push(n,n+1,n+2,n+1,n+3,n+2);
     }
    }
    if(indices.length)out.surfaces.push({vertices,indices,color:'#a78bfa'});
   }
   out.summary.push(`Horizons: ${horizons.join(', ')} steps`,`Max realized vol: ${maxVol.toPrecision(4)}`);
   out.notes.push('Non-annualized realized volatility sqrt(sum of squared log returns) across observed horizons; not option implied volatility.');
  }
 }
 if(model==='dome'){
  out.axes=['CAPTURE ORDINAL','ROLLING LOG-MID VARIATION','DECORATIVE CROSS-SECTION (no market axis)'];
  const mids:bigint[]=[],scales:string[]=[];const vertices:number[]=[],indices:number[]=[];let row=0;
  const variations:{q:QuoteSample;v:number}[]=[];for(const q of quotes){if(scales.length&&scales.at(-1)!==q.scale){mids.length=0;scales.length=0}mids.push(BigInt(q.bid)+BigInt(q.ask));scales.push(q.scale);if(mids.length>=9){const w=mids.slice(-9),v=Math.sqrt(w.slice(1).reduce((s,m,i)=>s+Math.log1p(Number(m-w[i])/Number(w[i]))**2,0));if(Number.isFinite(v))variations.push({q,v})}}
  const max=Math.max(...variations.map(x=>x.v),0)||1;for(const {q,v} of variations){for(let j=0;j<=8;j++){const z=j/8*6-3,y=v/max*5*Math.sqrt(Math.max(0,1-(z/3)**2));vertices.push(time(q.ordinal)*1.5,y,z);if(row&&j){const n=row*9+j;indices.push(n-10,n-9,n-1,n-9,n-1,n)}}out.marks.push({x:time(q.ordinal)*1.5,y:v/max*5,z:0,value:v,ordinal:q.ordinal,color:'#a78bfa',label:`Derived sqrt(sum of8 squared log-mid changes)=${v};capture ${q.ordinal};ns ${q.time};${q.state};not annualized`});row++}if(indices.length)out.surfaces.push({vertices,indices,color:'#a78bfa'});
  out.notes.push('Minimum9 valid ordered quotes. Dome cross-section is decorative modeled geometry scaled by derived8-return variation;not option implied volatility,a calibrated surface,a forecast,or observed depth.');
 }
 if(quotes.length)out.summary.push(`Last retained quote state: ${quotes.at(-1)!.state};not a currentness guarantee`);
 out.summary.push(`Price scale: ${books.at(-1)?.scale||quotes.at(-1)?.scale||equityTrades.at(-1)?.scale||'source units'} integer units / source price;quantity scale: ${books.at(-1)?.quantityScale||'provider units (not lot-converted)'}`,`${out.marks.length} inspectable samples`,`Retained source timestamp: ${[...books,...quotes,...events,...equityTrades,...bars].sort((a,b)=>a.ordinal-b.ordinal).at(-1)?.time||'unavailable'}`);
 if(!out.marks.length)out.notes.push('Required inputs unavailable in the selected source,filter,or time window. Choose a compatible model or the authored fixture.');
 return out;
}

function decoratePlot(out:Plot,source:ResearchSource,model:ResearchModel,symbol:string,end:number,depth:number,side:'both'|'bid'|'ask'){
 const books=source.books.filter(b=>b.symbol===symbol&&b.ordinal<=end).slice(-32);
 const events=source.events.filter(e=>e.symbol===symbol&&e.ordinal<=end).slice(-256);
 const quotes=quotesFor(books,source.quotes.filter(q=>q.symbol===symbol&&q.ordinal<=end).slice(-128));
 const equityTrades=(source.trades||[]).filter(t=>t.symbol===symbol&&t.ordinal<=end).slice(-128);
 const bars=(source.bars||[]).filter(b=>b.symbol===symbol&&b.ordinal<=end).slice(-128);
 const allSamples=[...books,...events,...quotes,...equityTrades,...bars];
 const ordinals=allSamples.map(x=>x.ordinal);
 const minO=ordinals.length?Math.min(...ordinals):0,maxO=ordinals.length?Math.max(...ordinals):0;
 const timeWorld=(v:number)=>maxO===minO?0:(v-minO)/(maxO-minO)*8-4;
 const timeTicksZ=sampleTimeTicks(allSamples,timeWorld,5);
 const timeTicksX=sampleTimeTicks(allSamples,o=>timeWorld(o)*1.5,5);

 if(model==='height'||model==='canyon'){
  out.style='terrain';
  out.titles=model==='height'?['Price','Size','Time']:['Offset from Mid','Cumulative Size','Time'];
  const entries=books.flatMap(b=>(['bid','ask'] as const).filter(s=>side==='both'||s===side).flatMap(s=>b[s==='bid'?'bids':'asks'].slice(0,depth).map(l=>({b,s,p:BigInt(l.price_ticks),q:BigInt(l.quantity)}))));
  if(!entries.length)return;
  const scale=books.at(-1)?.scale||'1',qScale=books.at(-1)?.quantityScale||'1';
  const prices=entries.map(e=>e.p);
  const lo=prices.reduce((a,b)=>a<b?a:b),hi=prices.reduce((a,b)=>a>b?a:b),span=hi-lo||1n;
  const maxQ=entries.reduce((m,e)=>e.q>m?e.q:m,1n);
  let maxC=1n;for(const b of books)for(const ls of [b.bids,b.asks]){const q=ls.slice(0,depth).reduce((n,l)=>n+BigInt(l.quantity),0n);if(q>maxC)maxC=q}
  const loNum=scaled(lo.toString(),scale),hiNum=scaled(hi.toString(),scale),spanNum=hiNum-loNum||1;
  const yMax=scaled((model==='height'?maxQ:maxC).toString(),qScale);
  out.ticks={
   x:model==='height'
    ?linearTicks(loNum,hiNum,v=>(v-loNum)/spanNum*12-6,(v,step)=>formatPrice(v,step),5)
    :linearTicks(-spanNum/2,spanNum/2,v=>(v/spanNum)*12,(v,step)=>(v>0?'+':'')+formatPrice(v,step),5),
   y:linearTicks(0,yMax,v=>v/(yMax||1)*5,v=>formatQuantity(v),4),
   z:timeTicksZ,
  };
  if(model==='height'&&books.length>=1){
   const uniqPrices=[...new Set(entries.map(e=>e.p))].sort((a,b)=>a<b?-1:a>b?1:0);
   if(uniqPrices.length>=2){
    const cols=uniqPrices.length,rows=books.length;
    const xArr=uniqPrices.map(p=>ratio(p-lo,span)*12-6);
    const zArr=books.map(b=>timeWorld(b.ordinal));
    const yArr=new Array<number>(rows*cols).fill(NaN);
    const sideArr=new Array<number>(rows*cols).fill(0);
    const valArr=new Array<string>(rows*cols).fill('0');
    const colIndex=new Map<string,number>(uniqPrices.map((p,i)=>[p.toString(),i]));
    for(let r=0;r<rows;r++){
     const b=books[r];
     const rowEntries=(['bid','ask'] as const).filter(s=>side==='both'||s===side).flatMap(s=>b[s==='bid'?'bids':'asks'].slice(0,depth).map(l=>({s,p:BigInt(l.price_ticks),q:BigInt(l.quantity)})));
     if(!rowEntries.length)continue;
     let minC=cols,maxCol=-1;
     for(const e of rowEntries){
      const c=colIndex.get(e.p.toString());if(c===undefined)continue;
      minC=Math.min(minC,c);maxCol=Math.max(maxCol,c);
      const idx=r*cols+c;
      yArr[idx]=ratio(e.q,maxQ)*5;
      sideArr[idx]=e.s==='bid'?-1:1;
      valArr[idx]=e.q.toString();
     }
     for(let c=minC;c<=maxCol;c++){
      const idx=r*cols+c;
      if(Number.isNaN(yArr[idx])){yArr[idx]=0;sideArr[idx]=0;valArr[idx]='0'}
     }
    }
    out.terrain={rows,cols,x:xArr,z:zArr,y:yArr,side:sideArr,values:valArr,prices:uniqPrices.map(p=>p.toString()),times:books.map(b=>b.time),ordinals:books.map(b=>b.ordinal),scale,quantityScale:qScale,cumulative:false};
   }
  }
  return;
 }

 if(model==='ribbon'){
  out.style='ribbon';
  out.titles=['Time','Price','Side'];
  if(quotes.length){
   const common=quotes[0].scale,eligible=quotes.filter(q=>q.scale===common);
   const p=eligible.flatMap(q=>[BigInt(q.bid),BigInt(q.ask)]);
   const lo=p.reduce((a,b)=>a<b?a:b),hi=p.reduce((a,b)=>a>b?a:b);
   const loN=scaled(lo.toString(),common),hiN=scaled(hi.toString(),common),sp=hiN-loN||1;
   out.ticks={
    x:sampleTimeTicks(eligible,o=>timeWorld(o)*1.5,5),
    y:linearTicks(loN,hiN,v=>(v-loN)/sp*5,(v,step)=>formatPrice(v,step),5),
    z:[{at:-1,label:'Bid'},{at:1,label:'Ask'}],
   };
  }
  return;
 }

 if(model==='quote_liquidity'){
  out.style='bars';
  out.titles=['Time','Quote Size','Side'];
  if(quotes.length){
   const sizes=quotes.flatMap(q=>[rationalToNumber(q.bidSize),rationalToNumber(q.askSize)]).filter(Number.isFinite);
   const maxS=Math.max(1,...sizes);
   out.ticks={
    x:sampleTimeTicks(quotes,o=>timeWorld(o)*1.5,5),
    y:linearTicks(0,maxS,v=>v/maxS*5,v=>formatQuantity(v),4),
    z:[{at:-2,label:'Bid'},{at:2,label:'Ask'}],
   };
  }
  return;
 }

 if(model==='quote_imbalance'){
  out.style='curtain';
  out.titles=['Time','Midprice','Imbalance'];
  if(quotes.length){
   const mids=quotes.map(q=>(scaled(q.bid,q.scale)+scaled(q.ask,q.scale))/2);
   const loM=Math.min(...mids),hiM=Math.max(...mids),spM=hiM-loM||1;
   out.ticks={
    x:sampleTimeTicks(quotes,o=>timeWorld(o)*1.5,5),
    y:linearTicks(loM,hiM,v=>(v-loM)/spM*4.4+0.4,(v,step)=>formatPrice(v,step),4),
    z:[{at:-3,label:'Ask −100%'},{at:0,label:'0%'},{at:3,label:'Bid +100%'}],
   };
  }
  return;
 }

 if(model==='multi_compare'){
  out.style='paths';
  out.titles=['Time','Return (bps)','Security'];
  const laneSymbols=source.symbols.slice(0,4).filter(sym=>
   source.quotes.some(q=>q.symbol===sym)||
   (source.bars||[]).some(b=>b.symbol===sym)||
   (source.trades||[]).some(t=>t.symbol===sym)||
   source.books.some(b=>b.symbol===sym&&b.bids.length>0&&b.asks.length>0)
  );
  if(laneSymbols.length>=2&&out.marks.length){
   const vals=out.marks.map(m=>m.value);
   const loB=Math.min(0,...vals),hiB=Math.max(0,...vals),spB=hiB-loB||1;
   out.ticks={
    x:timeTicksX,
    y:linearTicks(loB,hiB,v=>(v-loB)/spB*4.8+0.1,v=>`${v>0?'+':''}${Math.round(v)} bp`,4),
    z:laneSymbols.map((sym,i)=>({at:laneSymbols.length===1?0:i/(laneSymbols.length-1)*6-3,label:sym})),
   };
  }
  return;
 }

 if(model==='equity_trades'){
  out.style='bars';
  out.titles=['Time','Volume','Price'];
  const execs=events.filter(e=>e.kind==='EXECUTE');
  const pts=equityTrades.length
   ?equityTrades.map(t=>({ordinal:t.ordinal,price:scaled(t.price,t.scale),vol:rationalToNumber(t.size),time:t.time}))
   :bars.length
    ?bars.map(b=>({ordinal:b.ordinal,price:Number(b.close),vol:Number(b.volume),time:b.time}))
    :execs.map(e=>({ordinal:e.ordinal,price:Number(e.price),vol:Number(e.quantity),time:e.time}));
  if(pts.length){
   const loP=Math.min(...pts.map(p=>p.price)),hiP=Math.max(...pts.map(p=>p.price)),sp=hiP-loP||1;
   const maxV=Math.max(1,...pts.map(p=>p.vol));
   out.ticks={
    x:sampleTimeTicks(pts,o=>timeWorld(o)*1.5,5),
    y:linearTicks(0,maxV,v=>v/maxV*5,v=>formatQuantity(v),4),
    z:linearTicks(loP,hiP,v=>(v-loP)/sp*6-3,(v,step)=>formatPrice(v,step),4),
   };
  }
  return;
 }

 if(model==='price_return'){
  out.style='curtain';
  out.titles=['Time','Price','Log Return'];
  const series=bars.length
   ?bars.map(b=>({ordinal:b.ordinal,price:Number(b.close),time:b.time}))
   :equityTrades.length
    ?equityTrades.map(t=>({ordinal:t.ordinal,price:scaled(t.price,t.scale),time:t.time}))
    :quotes.map(q=>({ordinal:q.ordinal,price:(scaled(q.bid,q.scale)+scaled(q.ask,q.scale))/2,time:q.time}));
  if(series.length>=2){
   const loP=Math.min(...series.map(s=>s.price)),hiP=Math.max(...series.map(s=>s.price)),sp=hiP-loP||1;
   const returns=series.map((s,i)=>i?Math.log(s.price/series[i-1].price):0);
   const maxR=Math.max(1e-9,...returns.map(Math.abs));
   out.ticks={
    x:sampleTimeTicks(series,o=>timeWorld(o)*1.5,5),
    y:linearTicks(loP,hiP,v=>(v-loP)/sp*5,(v,step)=>formatPrice(v,step),5),
    z:linearTicks(-maxR,maxR,v=>v/maxR*3,v=>formatReturn(v),3),
   };
  }
  return;
 }

 if(model==='realized_vol'){
  out.style='surface';
  out.titles=['Time','Realized Vol','Horizon'];
  const series=bars.length
   ?bars.map(b=>({ordinal:b.ordinal,price:Number(b.close),time:b.time}))
   :quotes.map(q=>({ordinal:q.ordinal,price:(scaled(q.bid,q.scale)+scaled(q.ask,q.scale))/2,time:q.time}));
  const horizons=[4,8,16,32].filter(h=>series.length>h);
  if(horizons.length&&out.marks.length){
   const maxV=Math.max(...out.marks.map(m=>m.value),1e-9);
   out.ticks={
    x:sampleTimeTicks(series,o=>timeWorld(o)*1.5,5),
    y:linearTicks(0,maxV,v=>v/maxV*5,v=>formatVolatility(v),4),
    z:horizons.map((h,i)=>({at:horizons.length===1?0:i/(horizons.length-1)*6-3,label:`${h}-bar`})),
   };
  }
  return;
 }

 if(model==='dome'){
  out.style='surface';
  out.titles=['Time','Volatility','Profile'];
  if(out.marks.length){
   const maxV=Math.max(...out.marks.map(m=>m.value),1e-9);
   const src=source.barDerived?.filter(r=>r.symbol===symbol&&r.ordinal<=end)||quotes;
   const first=src[0]?.ordinal||0,last=src.at(-1)?.ordinal||first;
   const xFn=source.barDerived?(o:number)=>(o-first)/Math.max(1,last-first)*12-6:(o:number)=>timeWorld(o)*1.5;
   out.ticks={
    x:sampleTimeTicks(src,xFn,5),
    y:linearTicks(0,maxV,v=>v/maxV*5,v=>formatVolatility(v),4),
    z:[{at:0,label:'Profile'}],
   };
  }
  return;
 }

 if(model==='events'){
  out.style='points';
  out.titles=['Price','Event Size','Time'];
  if(events.length){
   const ps=events.map(e=>BigInt(e.price)),lo=ps.reduce((a,b)=>a<b?a:b),hi=ps.reduce((a,b)=>a>b?a:b),sp=hi-lo||1n;
   const maxE=events.reduce((m,e)=>BigInt(e.quantity)>m?BigInt(e.quantity):m,1n);
   out.ticks={
    x:linearTicks(Number(lo),Number(hi),v=>(v-Number(lo))/Number(sp)*12-6,(v,step)=>formatPrice(v,step),5),
    y:linearTicks(0,Number(maxE),v=>v/Number(maxE)*5,v=>formatQuantity(v),4),
    z:timeTicksZ,
   };
  }
  return;
 }

 if(model==='flow'){
  out.style='bars';
  out.titles=['Time','Execution Size','Flow Side'];
  out.ticks={x:timeTicksX,y:out.marks.length?linearTicks(0,Math.max(...out.marks.map(m=>m.value),1),v=>v/Math.max(...out.marks.map(m=>m.value),1)*5,v=>formatQuantity(v),4):[],z:[{at:-3,label:'Sell'},{at:3,label:'Buy'}]};
  return;
 }

 out.style='paths';
 out.titles=model==='vwap'?['Price','Cum. Volume','Time']:['Level Rank','Time','Size'];
 out.ticks={x:[],y:[],z:timeTicksZ};
}

