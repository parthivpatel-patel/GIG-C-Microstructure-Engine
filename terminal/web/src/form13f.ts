import {acceptanceNanoseconds} from './acceptanceContract';
import {verifyXbrlDigest} from './xbrlStatements';

type Source={schema:string;manager_cik:string;report_date:string;filed:string;accession:string;form:'13F-HR'|'13F-HR/A';
 value_unit:'USD'|'USD_THOUSANDS';accepted_at:string|null;source_sha256:string;manifest_sha256:string};
type Holding={row:number;issuer:string;security_class:string;cusip:string;figi:string|null;reported_value:string;
 value_usd:string;amount:string;amount_unit:'SH'|'PRN';put_call:'Put'|'Call'|null;investment_discretion:'SOLE'|'DFND'|'OTR';
 other_managers:string|null;voting_authority:{sole:string;shared:string;none:string}};
export type Form13f={schema:string;source:Source;holdings:Holding[];complete_holder_registry:false;
 independent_source_authentication:false;provider_requested:false;sha256:string};

export const form13fDigest=(value:unknown):value is string=>typeof value==='string'&&/^[0-9a-f]{64}$/.test(value);
const amount=(value:unknown):value is string=>typeof value==='string'&&/^[0-9]{1,18}$/.test(value);
const name=(value:unknown)=>typeof value==='string'&&value.length>0&&Array.from(value).length<=256&&!/[\u0000-\u001f\u007f]/.test(value);
const shape=(value:unknown,keys:string)=>!!value&&typeof value==='object'&&!Array.isArray(value)&&Object.keys(value).sort().join(',')===keys;
const date=(value:unknown):value is string=>{
 if(typeof value!=='string'||!/^\d{4}-\d\d-\d\d$/.test(value)||value.startsWith('0000'))return false;
 const epoch=Date.parse(value+'T00:00:00Z');
 return Number.isFinite(epoch)&&new Date(epoch).toISOString().slice(0,10)===value;
};

export async function admitForm13f(raw:unknown,expected:string):Promise<Form13f>{
 const bad=():never=>{throw Error('Supplied Form 13F export or source identity rejected.')};
 const packet=raw as Form13f;
 if(!shape(packet,'complete_holder_registry,holdings,independent_source_authentication,provider_requested,schema,sha256,source')||
    packet.schema!=='gig.sec.form13f_information_table.v1'||!form13fDigest(expected)||packet.sha256!==expected||
    packet.complete_holder_registry!==false||packet.independent_source_authentication!==false||packet.provider_requested!==false||
    !Array.isArray(packet.holdings)||!packet.holdings.length||packet.holdings.length>256)bad();
 const s=packet.source;
 if(!shape(s,'accepted_at,accession,filed,form,manager_cik,manifest_sha256,report_date,schema,source_sha256,value_unit')||
    s.schema!=='gig.sec.form13f_information_table_manifest.v1'||!['13F-HR','13F-HR/A'].includes(s.form)||
    !['USD','USD_THOUSANDS'].includes(s.value_unit)||typeof s.manager_cik!=='string'||!/^\d{10}$/.test(s.manager_cik)||
    s.manager_cik==='0000000000'||typeof s.accession!=='string'||!/^\d{10}-\d{2}-\d{6}$/.test(s.accession)||
    !date(s.report_date)||!date(s.filed)||s.filed<s.report_date||!['03-31','06-30','09-30','12-31'].includes(s.report_date.slice(5))||
    !form13fDigest(s.manifest_sha256)||!form13fDigest(s.source_sha256))bad();
 if(s.accepted_at!==null)acceptanceNanoseconds(s.accepted_at);
 const multiplier=s.value_unit==='USD_THOUSANDS'?1000n:1n;
 for(const [i,row]of packet.holdings.entries()){
  if(!shape(row,'amount,amount_unit,cusip,figi,investment_discretion,issuer,other_managers,put_call,reported_value,row,security_class,value_usd,voting_authority')||
     row.row!==i+1||!name(row.issuer)||!name(row.security_class)||typeof row.cusip!=='string'||!/^[0-9A-Z]{9}$/.test(row.cusip)||
     row.figi!==null&&(typeof row.figi!=='string'||!/^[0-9A-Z]{12}$/.test(row.figi))||
     !amount(row.reported_value)||!amount(row.amount)||!['SH','PRN'].includes(row.amount_unit)||
     !['SOLE','DFND','OTR'].includes(row.investment_discretion)||![null,'Put','Call'].includes(row.put_call)||
     row.other_managers!==null&&!name(row.other_managers)||!shape(row.voting_authority,'none,shared,sole')||
     Object.values(row.voting_authority).some(value=>!amount(value))||
     row.value_usd!==(BigInt(row.reported_value)*multiplier).toString())bad();
 }
 await verifyXbrlDigest(packet as unknown as Record<string,unknown>);
 return packet;
}
