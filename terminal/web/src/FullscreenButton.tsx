import {useEffect,useState,type RefObject} from 'react';

export function FullscreenButton({target,label,disabled=false,onUnavailable}:{
 target:RefObject<HTMLElement|null>;
 label:string;
 disabled?:boolean;
 onUnavailable:()=>void;
}){
 const [active,setActive]=useState(false);
 const [busy,setBusy]=useState(false);
 useEffect(()=>{
  const update=()=>setActive(target.current!==null&&document.fullscreenElement===target.current);
  document.addEventListener('fullscreenchange',update);
  update();
  return()=>document.removeEventListener('fullscreenchange',update);
 },[target]);
 async function toggle(){
  const element=target.current;
  if(!element)return onUnavailable();
  setBusy(true);
  try{
   if(document.fullscreenElement===element){
    if(typeof document.exitFullscreen!=='function')return onUnavailable();
    await document.exitFullscreen();
   }else{
    if(document.fullscreenElement||typeof element.requestFullscreen!=='function')return onUnavailable();
    await element.requestFullscreen();
   }
  }catch{onUnavailable();}
  finally{setBusy(false);}
 }
 return <button type="button" aria-pressed={active} disabled={busy||disabled&&!active} onClick={()=>void toggle()}>
  {active?'Exit fullscreen':label}
 </button>;
}
