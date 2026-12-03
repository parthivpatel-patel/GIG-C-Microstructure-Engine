import {ArrowIcon} from './WorkspaceIcon';
import type {TerminalState} from './contracts';
import type {Workspace} from './Navigation';
import {price,rational,chartRatio} from './format';
export function WorkspaceLaunchpad({state,onNavigate}:{state:TerminalState|null;onNavigate:(name:Workspace)=>void}){
 const levels=[...(state?.book.bids||[]).slice(0,10),...(state?.book.asks||[]).slice(0,10)];
 const max=levels.reduce((v,row)=>BigInt(row.quantity)>v?BigInt(row.quantity):v,1n);
 const isLive=state?.mode==='LIVE';
 const counter=state?(isLive?`Rev ${state.revision||'0'}`:`${state.position} / ${state.event_count}`):'Unavailable';
 return <section className="gig-launchpad" aria-label="Market snapshot overview">
  <div className="launchpad-intro">
   <div className="launchpad-native-heading">
    <h2>{state?.instrument||'Awaiting engine'}</h2>
    <span className="tag">{state?.origin||'UNAVAILABLE'}</span>
   </div>
   <div className="launchpad-quote">
    <div><span>Best bid</span><strong className="bid-text">{price(state?.book.bids[0]?.price_ticks,state?.price_scale||'1')}</strong></div>
    <div><span>Spread</span><strong>{rational(state?.metrics.spread,state?.price_scale||'1')}</strong></div>
    <div><span>Best ask</span><strong className="ask-text">{price(state?.book.asks[0]?.price_ticks,state?.price_scale||'1')}</strong></div>
   </div>
   <div className="desk-actions">
    <button className="primary-button" onClick={()=>onNavigate('Order Book')}>Order Book <span aria-hidden="true"><ArrowIcon/></span></button>
    <button onClick={()=>onNavigate('Market Depth')}>3D Depth</button>
    <button onClick={()=>onNavigate('Live Markets')}>Live Equities</button>
    <button onClick={()=>onNavigate('Securities Universe')}>Universe</button>
   </div>
  </div>
  <div className="launchpad-native">
   <figure className="snapshot-profile"><svg viewBox="0 0 500 76" role="img" aria-label="Current displayed quantities by price-level rank">{levels.map((row,i)=><rect key={i} x={i*24+6} y={72-chartRatio(BigInt(row.quantity),max)*62} width="17" height={chartRatio(BigInt(row.quantity),max)*62} rx="2" fill={i<Math.min(10,state?.book.bids.length||0)?'var(--bid)':'var(--ask)'}><title>Rank {i+1} · qty {row.quantity} · {state?.origin}</title></rect>)}</svg></figure>
   <dl>
    <div><dt>{isLive?'Revision':'Position'}</dt><dd>{counter}</dd></div>
    <div><dt>Displayed levels</dt><dd>{state?state.book.bids.length+state.book.asks.length:'—'}</dd></div>
    <div><dt>Feed</dt><dd>{state?.feed.state||'DISCONNECTED'}</dd></div>
   </dl>
  </div>
 </section>;
}
