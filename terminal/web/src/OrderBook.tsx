import {useEffect,useRef,useState,type CSSProperties} from 'react';
import type {TerminalState} from './contracts';
import {price,rational,chartRatio,researchFraction} from './format';
import {displayedLadder} from './bookPresentation';

type InspectedLevel={side:'bid'|'ask';row:ReturnType<typeof displayedLadder>[number]};

export function OrderBook({state,expanded=false,compact=false}:{state:TerminalState;expanded?:boolean;compact?:boolean}){
 const limit=expanded?40:compact?5:10;
 const bids=displayedLadder(state.book.bids,limit),asks=displayedLadder(state.book.asks,limit);
 const maximum=[...bids,...asks].reduce((max,row)=>BigInt(row.quantity)>max?BigInt(row.quantity):max,1n);
 const quantities=String(state.quantity_scale||'1');
 const [inspected,setInspected]=useState<InspectedLevel|null>(null);
 const prevQuantities=useRef<Map<string,string>>(new Map());
 const changed=new Map<string,'up'|'down'|'new'>();
 for(const [side,rows] of [['bid',bids],['ask',asks]] as const){
  for(const row of rows){
   const key=`${side}:${row.price_ticks}`,before=prevQuantities.current.get(key);
   if(before===undefined&&prevQuantities.current.size>0)changed.set(key,'new');
   else if(before!==undefined&&before!==row.quantity)changed.set(key,BigInt(row.quantity)>BigInt(before)?'up':'down');
  }
 }
 useEffect(()=>{
  const next=new Map<string,string>();
  for(const row of bids)next.set(`bid:${row.price_ticks}`,row.quantity);
  for(const row of asks)next.set(`ask:${row.price_ticks}`,row.quantity);
  prevQuantities.current=next;
 },[state.revision,state.position,state.instrument,state.provider]);

 const nativeCounts=(state.feed as {native_depth_counts?:{bids?:number;asks?:number}}).native_depth_counts;
 const admittedBids=nativeCounts?.bids??state.book.bids.length;
 const admittedAsks=nativeCounts?.asks??state.book.asks.length;
 const activeInspected=inspected
  ?(inspected.side==='bid'?bids:asks).find(r=>r.price_ticks===inspected.row.price_ticks)??null
  :null;
 const defaultInspected=activeInspected
  ?{side:inspected!.side,row:activeInspected}
  :bids[0]?{side:'bid' as const,row:bids[0]}:asks[0]?{side:'ask' as const,row:asks[0]}:null;

 const ladder=(rows:typeof bids,side:'bid'|'ask')=><div className={'ladder-side '+side}>
  <div className="ladder-title">
   <span><i className={'dot '+side}/>{side==='bid'?'Bids':'Asks'}</span>
   <span>{rows.length} / {side==='bid'?admittedBids:admittedAsks}</span>
  </div>
  <div className="ladder-scroll" role="region" tabIndex={0} aria-label={side+' price ladder'}>
   <table className="book-table"><caption className="sr-only">{side==='bid'?'Bid':'Ask'} prices, size and cumulative displayed quantity</caption>
    <thead><tr><th scope="col">Price</th><th scope="col">Size</th><th scope="col">Cumulative</th></tr></thead>
    <tbody>{rows.map(row=>{
     const key=`${side}:${row.price_ticks}`,delta=changed.get(key);
     const isSelected=defaultInspected?.side===side&&defaultInspected.row.price_ticks===row.price_ticks;
     return <tr key={row.price_ticks}
      className={`book-row ${side}${delta?` delta-${delta}`:''}${isSelected?' is-selected':''}`}
      style={{'--row-depth':`${chartRatio(BigInt(row.quantity),maximum)*100}%`} as CSSProperties}>
      <th scope="row">
       <button type="button" className="book-price-btn" aria-pressed={isSelected}
        aria-label={`Inspect exact ${side} level at ${row.price_ticks} price ticks`}
        onClick={()=>setInspected({side,row})}>{price(row.price_ticks,state.price_scale)}</button>
      </th>
      <td>{price(row.quantity,quantities)}</td>
      <td>{price(row.cumulative,quantities)}</td>
     </tr>;
    })}</tbody>
   </table>
   {!rows.length&&<p className="empty-state">No accepted {side} levels</p>}
  </div>
 </div>;

 return <section className="panel orderbook-panel" aria-label="Displayed order book">
  <header className="panel-header">
   <h2>Order book</h2>
   <div className="book-header-tags">
    <span className="tag">{state.origin}</span>
    <span className="tag">{state.feed_type==='L2_AGGREGATE'?'L2':'L3'}</span>
    <span className={'tag '+(state.feed.state==='LIVE_VERIFIED'?'healthy':'')}>{state.feed.state.replaceAll('_',' ')}</span>
   </div>
  </header>
  <div className="book-market-summary">
   <div><span>Best Bid</span><strong className="bid-text">{price(state.book.bids[0]?.price_ticks,state.price_scale)}</strong></div>
   <div><span>Spread</span><strong>{rational(state.metrics.spread,state.price_scale)}</strong></div>
   <div><span>Midprice</span><strong>{rational(state.metrics.midprice,state.price_scale)}</strong></div>
   <div><span>Imbalance</span><strong>{researchFraction(state.metrics.imbalance,'return')}</strong></div>
   <div><span>Best Ask</span><strong className="ask-text">{price(state.book.asks[0]?.price_ticks,state.price_scale)}</strong></div>
  </div>
  <div className="book-ladders">{ladder(bids,'bid')}{ladder(asks,'ask')}</div>
  {defaultInspected&&<div className="book-exact-bar" aria-label="Selected level exact native values">
   <span className={'exact-side '+defaultInspected.side}>{defaultInspected.side.toUpperCase()}</span>
   <dl>
    <div><dt>Price ticks</dt><dd>{defaultInspected.row.price_ticks}</dd></div>
    <div><dt>Quantity integer</dt><dd>{defaultInspected.row.quantity}</dd></div>
    <div><dt>Displayed cumulative</dt><dd>{defaultInspected.row.cumulative}</dd></div>
   </dl>
  </div>}
  <div className="book-foot">
   <span>Showing {bids.length}/{admittedBids} bids · {asks.length}/{admittedAsks} asks</span>
   <span>Price scale {state.price_scale} · Qty scale {quantities} · Displayed totals only</span>
  </div>
 </section>;
}
