import {test} from 'node:test';import assert from 'node:assert/strict';import {validatePage,validateDirectoryStatus} from './directoryContract.ts';
const packet=()=>({schema:'gig.security.discovery.v2',results:[{symbol:'APLD',name:'Authored Applied Digital',exchange:'NASDAQ'}],catalog_count:100,matches:1,source:{authority:'AUTHORED'},next_offset:null});
test('valid directory identity does not invent CIK or authorization',()=>{const p=validatePage(packet());assert.equal(p.results[0].symbol,'APLD');assert.equal('cik' in p.results[0],false)});
test('invalid identity,count and pagination rejected',()=>{for(const mutate of [(p:any)=>p.results[0].symbol='bad*',(p:any)=>p.catalog_count=-1,(p:any)=>p.next_offset='20',(p:any)=>p.results=Array(21).fill(p.results[0])]){const p=packet();mutate(p);assert.throws(()=>validatePage(p))}});
test('source approval cannot be inferred from strings or counts',()=>{assert.throws(()=>validateDirectoryStatus({approved:'1',catalog_count:0,actual_official_count:1}));assert.equal(validateDirectoryStatus({approved:false,catalog_count:13,actual_official_count:0,status:'NOT_LOADED',last_success:null,last_error:null}).approved,false)});

test('asset identity coverage and filter values cannot invent permissions or shape',()=>{const p={...packet(),available_filters:{exchange:['NASDAQ']}};assert.deepEqual(validatePage(p).available_filters?.exchange,['NASDAQ']);assert.throws(()=>validatePage({...p,available_filters:{exchange:'NASDAQ'}}));const s={approved:false,catalog_count:13,actual_official_count:0,status:'NOT_LOADED',last_success:null,last_error:null,asset_reference:{ready:false,status:'NOT_REQUESTED',accepted_count:0,observed_provider_count:0}};assert.equal(validateDirectoryStatus(s).asset_reference?.ready,false);assert.throws(()=>validateDirectoryStatus({...s,asset_reference:{...s.asset_reference,ready:'true'}}))});

test('SEC reference exclusions remain explicit and cannot inflate supported identity coverage',()=>{const s={approved:false,catalog_count:13,actual_official_count:0,status:'NOT_LOADED',last_success:null,last_error:null,sec_identity_count:2,sec_identity_source:{integrity:{input_rows:3,accepted_rows:2,excluded_rows:1,coverage:'ACCEPTED_ROUTABLE_SUBSET'}}};assert.equal(validateDirectoryStatus(s).sec_identity_source?.integrity?.excluded_rows,1);for(const change of [{input_rows:4},{accepted_rows:3},{excluded_rows:-1},{input_rows:50001},{coverage:'ALL_SOURCE_ROWS_REPRESENTABLE'}])assert.throws(()=>validateDirectoryStatus({...s,sec_identity_source:{integrity:{...s.sec_identity_source.integrity,...change}}}))});

test('exact ticker coverage must bind both source receipts and partition admitted totals',()=>{
 const classification='HISTORICAL_SYNTHETIC', listing='a'.repeat(64), sec='b'.repeat(64);
 const coverage={schema:'gig.market.directory_sec_coverage.v1',classification,
  directory_snapshot_sha256:listing,sec_reference_sha256:sec,exact_ticker_matches:2,directory_only:3,
  sec_reference_only:1,scope:'Admitted routable ticker overlap only; aliases and company names are excluded'};
 const status={approved:false,catalog_count:5,actual_official_count:0,status:'ACCEPTED',
  last_success:null,last_error:null,sec_identity_count:3,source:{classification,snapshot_sha256:listing},
  sec_identity_source:{classification,sha256:sec},issuer_coverage:coverage};
 assert.equal(validateDirectoryStatus(status).issuer_coverage?.exact_ticker_matches,2);
 for(const mutation of [{classification:'OBSERVED_OFFICIAL_RESPONSE'},{directory_snapshot_sha256:sec},
  {sec_reference_sha256:listing},{exact_ticker_matches:3},{sec_reference_only:2},{directory_only:-1}]){
  assert.throws(()=>validateDirectoryStatus({...status,issuer_coverage:{...coverage,...mutation}}),/ticker comparison/);
 }
});
