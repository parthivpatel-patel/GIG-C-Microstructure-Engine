import {useId,useState} from 'react';
import type {KeyboardEvent,ReactNode} from 'react';

export function TabbedViews<T extends string>({tabs,active,onChange,label,className,children}:{
 tabs:readonly T[];active:T;onChange:(tab:T)=>void;label:string;className?:string;children:ReactNode;
}){
 const id=useId();
 const selected=tabs.indexOf(active);
 const [focused,setFocused]=useState<number|null>(null);
 const tabId=(index:number)=>id+'-tab-'+index;
 const panelId=(index:number)=>id+'-panel-'+index;

 function navigate(event:KeyboardEvent<HTMLButtonElement>,index:number){
  let next:number;
  switch(event.key){
   case 'ArrowLeft':next=(index+tabs.length-1)%tabs.length;break;
   case 'ArrowRight':next=(index+1)%tabs.length;break;
   case 'Home':next=0;break;
   case 'End':next=tabs.length-1;break;
   default:return;
  }
  event.preventDefault();
  const button=event.currentTarget.parentElement?.children[next];
  if(button instanceof HTMLElement)button.focus();
 }

 return <>
  <div role="tablist" aria-label={label} className={className} onBlur={event=>{
   if(!event.currentTarget.contains(event.relatedTarget))setFocused(null);
  }}>
   {tabs.map((tab,index)=><button
    key={tab}
    id={tabId(index)}
    type="button"
    role="tab"
    aria-controls={panelId(index)}
    aria-selected={tab===active}
    tabIndex={index===(focused??selected)?0:-1}
    onFocus={()=>setFocused(index)}
    onKeyDown={event=>navigate(event,index)}
    onClick={()=>onChange(tab)}
   >{tab}</button>)}
  </div>
  {tabs.map((tab,index)=><div
   key={tab}
   id={panelId(index)}
   role="tabpanel"
   aria-labelledby={tabId(index)}
   hidden={tab!==active}
   tabIndex={tab===active?0:undefined}
  >{tab===active?children:null}</div>)}
 </>;
}
