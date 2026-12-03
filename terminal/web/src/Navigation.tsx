import {WorkspaceIcon} from './WorkspaceIcon';
export type Workspace = 'Command Center'|'Securities Universe'|'Stock Intelligence'|'Live Markets'|'Multi-Stock Comparison'|'Order Book'|'Market Depth'|'Order Flow'|'Historical Replay'|'Execution Simulator'|'Research & Validation'|'Operations';
const groups: {label:string;items:Workspace[]}[] = [
 {label:'Overview',items:['Command Center']},
 {label:'Markets',items:['Securities Universe','Stock Intelligence','Live Markets','Multi-Stock Comparison']},
 {label:'Microstructure',items:['Order Book','Market Depth','Order Flow']},
 {label:'Laboratory',items:['Historical Replay','Execution Simulator','Research & Validation']},
 {label:'System',items:['Operations']}
];
export function Navigation({selected,onSelect}:{selected:Workspace;onSelect:(name:Workspace,focusHeading:boolean)=>void}){
 return <aside className="sidebar gig-navigation">
  <a className="brand" href="#workspace-main" aria-label="GIG Microstructure Workstation">
   <span className="brand-mark" aria-hidden="true"><i/><i/><i/></span>
   <span><strong>GIG</strong><span className="brand-sub">WORKSTATION</span></span>
  </a>
  <nav id="atlas-sections" aria-label="Research sections">
   {groups.map(group=><div className="navigation-group" key={group.label}>
    <span className="navigation-heading">{group.label}</span>
    {group.items.map(name=><button key={name} title={name} aria-label={name}
      aria-current={selected===name?'page':undefined} className={selected===name?'active':''}
      onClick={e=>onSelect(name,e.detail===0)}>
     <span className="nav-icon"><WorkspaceIcon name={name}/></span>
     <span className="navigation-label">{name}</span>
    </button>)}
   </div>)}
  </nav>
 </aside>;
}
