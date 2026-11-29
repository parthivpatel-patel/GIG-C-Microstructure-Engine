import {validateState} from './contracts';import type {TerminalState} from './contracts';
import {decoded} from './response';
import {parseBoundedOfflineJson,parseLiveMarketJson,parseOfflineJson,parseTerminalStateJson} from './offlineJson';
export async function request<T=unknown>(path:string,body?:unknown,timeoutMs=10000,signal?:AbortSignal):Promise<T>{
 const controller=new AbortController(),cancel=()=>controller.abort();
 const timer=setTimeout(cancel,Math.min(30000,Math.max(1000,timeoutMs)));
 signal?.addEventListener('abort',cancel,{once:true});if(signal?.aborted)cancel();
 try{
 const headers:Record<string,string>={'Content-Type':'application/json'};
 if(body!==undefined){
  // Same-origin custom-header read;cross-origin callers cannot pass its preflight.
  const capability=await decoded(await fetch('/api/v1/request-proof',{headers:{'X-GIG-Bootstrap':'same-origin-v1','X-GIG-Browser-Origin':location.origin,'X-GIG-Target':'/api/v1'+path},signal:controller.signal}),controller.signal);
  if(!/^[A-Za-z0-9_-]{43}$/.test(capability.proof))throw new Error('Invalid request proof');
  headers['X-GIG-Request-Proof']=capability.proof;
 }
 return await decoded(
  await fetch('/api/v1'+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:headers,body:body===undefined?undefined:JSON.stringify(body),signal:controller.signal}),
  controller.signal,path==='/stocks/live'?parseLiveMarketJson:
   path==='/stocks/live-backfill'?(text:string)=>parseBoundedOfflineJson(text,1024*1024,160000):
   path==='/research/itch-executions'||path==='/stocks/live-health'?parseOfflineJson:
   path==='/state'?parseTerminalStateJson:undefined,
 ) as T;
 }finally{clearTimeout(timer);signal?.removeEventListener('abort',cancel)}}
export async function getState(signal?:AbortSignal):Promise<TerminalState>{return validateState(await request('/state',undefined,10000,signal))}
/** Cache-only v2 reads; caller cannot provide an arbitrary host or mutation. */
export async function readCompanyV2(symbol:string,filings=false,offset=0,form?:string):Promise<unknown>{
 if(!/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(symbol))throw Error('Invalid company identity');
 if(!Number.isInteger(offset)||offset<0||offset>1024||(form!==undefined&&!['10-K','10-K/A','10-Q','10-Q/A','8-K','8-K/A','13F-HR','13F-HR/A'].includes(form)))throw Error('Invalid bounded filing query');
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),10000);
 try{return await decoded(await fetch('/api/v2/companies/'+encodeURIComponent(symbol)+(filings?'/filings?limit=50&offset='+offset+(form?'&form='+encodeURIComponent(form):''):''),{signal:controller.signal}),controller.signal);}finally{clearTimeout(timer);}
}

/** Endpoint-bound proof retains Codespaces rewrite protection for stock push. */
export async function openMarketStream(signal:AbortSignal):Promise<Response>{
 const target='/api/v1/stocks/events';
 const proof=await decoded(await fetch('/api/v1/request-proof',{headers:{'X-GIG-Bootstrap':'same-origin-v1','X-GIG-Browser-Origin':location.origin,'X-GIG-Target':target},signal}),signal);
 if(!/^[A-Za-z0-9_-]{43}$/.test(proof.proof))throw Error('Invalid stock push proof');
 const response=await fetch(target,{method:'POST',headers:{'Content-Type':'application/json','X-GIG-Request-Proof':proof.proof},body:JSON.stringify({profile:'delta-v1'}),signal});
 if(!response.ok){await decoded(response,signal);throw Error('Stock push unavailable')}
 if(!response.headers.get('content-type')?.startsWith('text/event-stream'))throw Error('Invalid stock push content type');
 return response;
}

export async function readAcceptance<T>(symbol:string,at:string,signal?:AbortSignal):Promise<T>{
 if(!/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(symbol)||!at||at.length>40)throw Error('Invalid acceptance query');
 return await readBoundedFinancial('/api/v2/companies/'+encodeURIComponent(symbol)+'/acceptance-view?at='+encodeURIComponent(at),signal??new AbortController().signal) as T;
}

export async function readRatioHistory(symbol:string,period:string,signal:AbortSignal):Promise<unknown>{
 if(!/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(symbol)||!['annual','quarter','ytd','all'].includes(period))throw Error('Invalid reported ratio history query');
 return await readBoundedFinancial('/api/v2/companies/'+encodeURIComponent(symbol)+'/ratio-history?period='+period,signal);
}
export async function readStatements(symbol:string,statement:string,period:string,signal:AbortSignal):Promise<unknown>{
 if(!/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(symbol)||!['income','balance','cash'].includes(statement)||!['annual','quarter','ytd','all'].includes(period))throw Error('Invalid statements query');
 return await readBoundedFinancial('/api/v2/companies/'+encodeURIComponent(symbol)+'/statements?statement='+statement+'&period='+period,signal);
}
async function readBoundedFinancial(path:string,signal:AbortSignal,parse?:(text:string)=>unknown,conflict?:()=>Error):Promise<unknown>{
 const c=new AbortController(),cancel=()=>c.abort();signal.addEventListener('abort',cancel,{once:true});if(signal.aborted)c.abort();const timer=setTimeout(cancel,10000);
 try{
  const response=await fetch(path,{signal:c.signal});
  if(response.status===409&&conflict){void response.body?.cancel().catch(()=>{});throw conflict()}
  return await decoded(response,c.signal,parse);
 }finally{clearTimeout(timer);signal.removeEventListener('abort',cancel)}
}

export class DirectoryPageChanged extends Error {}
export async function readSecurities(query:string,offset:number,signal:AbortSignal,filters:Record<string,string>={},revision?:string):Promise<unknown>{
 if(Object.entries(filters).some(([k,v])=>!['exchange','security_type','listing_status'].includes(k)||typeof v!=='string'||v.length>64)||query.length>80||!Number.isInteger(offset)||offset<0||offset>150000||revision!==undefined&&!/^[a-f0-9]{64}$/.test(revision))throw Error('Invalid directory page');
 const params=new URLSearchParams({q:query,offset:String(offset),limit:'20',...filters,...(revision?{revision}:{})});
 return await readBoundedFinancial('/api/v2/securities?'+params,signal,undefined,()=>new DirectoryPageChanged('Listing source changed'));
}
export async function readDirectoryStatus(signal:AbortSignal):Promise<unknown>{return await readBoundedFinancial('/api/v2/securities/status',signal)}
export async function readCompanyAvailability(symbol:string,signal:AbortSignal):Promise<unknown>{if(!/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(symbol))throw Error('Invalid issuer');return await readBoundedFinancial('/api/v2/companies/'+encodeURIComponent(symbol)+'/availability',signal)}

/** Explicit v2 market/paper paths;credentials and provider destinations are server-owned. */
export async function requestV2<T=unknown>(path:string,body?:unknown,signal?:AbortSignal):Promise<T>{
 if(!['/sec-filings/acquire','/sec-filings/analyze','/market/history','/market/history/readiness','/market/history/cache','/market/research','/paper/status','/paper/control'].includes(path))throw Error('Invalid versioned research endpoint');
 const target='/api/v2'+path,c=new AbortController(),cancel=()=>c.abort(),timer=setTimeout(cancel,30000);
 signal?.addEventListener('abort',cancel,{once:true});
 if(signal?.aborted)cancel();
 try{const headers:Record<string,string>={'Content-Type':'application/json'};
 if(body!==undefined){const proof=await decoded(await fetch('/api/v1/request-proof',{headers:{'X-GIG-Bootstrap':'same-origin-v1','X-GIG-Browser-Origin':location.origin,'X-GIG-Target':target},signal:c.signal}),c.signal);if(!/^[A-Za-z0-9_-]{43}$/.test(proof.proof))throw Error('Invalid research request proof');headers['X-GIG-Request-Proof']=proof.proof}
 const parse=path==='/sec-filings/analyze'?(text:string)=>parseBoundedOfflineJson(text,2*1024*1024,320000,36):undefined;
 return await decoded(await fetch(target,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:headers,body:body===undefined?undefined:JSON.stringify(body),signal:c.signal}),c.signal,parse) as T;
 }finally{clearTimeout(timer);signal?.removeEventListener('abort',cancel)}
}

export async function readSecFilingReadiness(symbol:string,signal:AbortSignal):Promise<unknown>{
 if(!/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(symbol))throw Error('Invalid issuer');
 return readBoundedFinancial('/api/v2/sec-filings/readiness?symbol='+encodeURIComponent(symbol),signal,parseOfflineJson);
}

/** Separate cache-only supplied-XBRL view;no source acquisition or mutations. */
export async function readXbrlStatements(symbol:string,at:string,role:string|null,form:string,signal:AbortSignal,profile='legacy-v1'):Promise<unknown>{
 if(!['legacy-v1','accuracy-extension-v2'].includes(profile))throw Error('Invalid XBRL profile');
 if(!/^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$/.test(symbol)||!at||at.length>40||(role!==null&&(!role||role.length>512))||!['10-K','10-Q'].includes(form))throw Error('Invalid XBRL statement query');
 const q=new URLSearchParams({at,form,...(profile==='legacy-v1'?{}:{profile})});if(role!==null)q.set('role',role);
 return readBoundedFinancial('/api/v2/companies/'+encodeURIComponent(symbol)+'/xbrl-statements?'+q,signal,parseOfflineJson);
}
