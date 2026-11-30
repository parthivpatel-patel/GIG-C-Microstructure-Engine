import {useEffect,useRef,useState} from 'react';

export function useScopedCalculation<T>(scope:string){
 const active=useRef<AbortController|null>(null);
 const [state,setState]=useState<{scope:string;pending:boolean;result:T|null;error:string}>({
  scope,pending:false,result:null,error:'',
 });
 if(state.scope!==scope)setState({scope,pending:false,result:null,error:''});
 useEffect(()=>()=>{
  active.current?.abort();
  active.current=null;
 },[scope]);
 async function run(calculate:(signal:AbortSignal)=>Promise<T>){
  active.current?.abort();
  const current=new AbortController();
  active.current=current;
  setState({scope,pending:true,result:null,error:''});
  try{
   const result=await calculate(current.signal);
   if(active.current===current)setState({scope,pending:false,result,error:''});
  }catch(error){
   if(active.current===current)setState({
    scope,pending:false,result:null,error:error instanceof Error?error.message:'Calculation unavailable.',
   });
  }finally{
   if(active.current===current)active.current=null;
  }
 }
 return {
  result:state.scope===scope?state.result:null,
  busy:state.scope===scope&&state.pending,
  error:state.scope===scope?state.error:'',
  run,
 };
}
