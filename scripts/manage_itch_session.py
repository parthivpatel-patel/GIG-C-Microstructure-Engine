#!/usr/bin/env python3
"""Explicit private authored ITCH session operations. Never starts an application.

Expected hashes are mandatory independent admission,not hashes learned from the
same untrusted file. Schema/code migration is explicit and creates a new revision.
"""
import argparse,dataclasses,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from terminal.itch_product import load,migrate,save_new,digest,read_private,continue_source,continue_partial_source,complete_product_source,persist_product_partial_source
from gig_microstructure.itch_recovery import ItchSourceAdmission,MAX_BYTES,SOURCE_CONTAINERS

def main(argv=None):
 p=argparse.ArgumentParser()
 source_actions=('continue-source','continue-partial-source','complete-source','seal-partial-source')
 p.add_argument('action',choices=['inspect','migrate','open-partial-source',*source_actions])
 p.add_argument('--input',required=True);p.add_argument('--expected-sha256',required=True)
 p.add_argument('--output');p.add_argument('--admission-output')
 p.add_argument('--admission-input');p.add_argument('--admission-sha256')
 p.add_argument('--source');p.add_argument('--source-sha256');p.add_argument('--container',choices=SOURCE_CONTAINERS)
 p.add_argument('--first-frame',type=int);p.add_argument('--first-ordinal',type=int)
 a=p.parse_args(argv)
 if a.action not in source_actions and any(v is not None for v in(a.source,a.source_sha256,a.container,a.first_frame,a.first_ordinal)):
  p.error('source arguments require a continuation action')
 if a.admission_output is not None and a.action not in ('complete-source','seal-partial-source'):
  p.error('--admission-output requires an immutable capsule operation')
 if a.action!='open-partial-source' and any(v is not None for v in (a.admission_input,a.admission_sha256)):
  p.error('admission input requires open-partial-source')
 try:
  if a.action=='inspect':
   if a.output:p.error('inspect does not write an output')
   product=load(a.input,a.expected_sha256);s=product.owner.status();result={'schema':'gig.itch.product_operation.v1','status':'VALID','source_records':s['source_records'],'capture':s['capture'],'generation':s['generation'],'selected_book':product.selected_book,'playing':False,'provider_connected':False}
  elif a.action=='open-partial-source':
   if a.output or not a.admission_input or not a.admission_sha256:
    p.error('open-partial-source requires an independently pinned admission input and no output')
   from terminal.itch_completed_product import load_partial
   owner,tail=load_partial(a.input,a.admission_input,a.admission_sha256,a.expected_sha256)
   status=owner.status()
   result={'schema':'gig.itch.product_operation.v1','status':'PARTIAL_SOURCE_OPENED',
           'capsule_sha256':a.expected_sha256,'source_records':status['source_records'],'capture':status['capture'],
           'generation':status['generation'],'pending_frame':dataclasses.asdict(tail),
           'coordinate_space':'BINARY_FILE' if hasattr(tail,'source_offset') else 'DECOMPRESSED_BINARY_FILE',
           'provider_connected':False}
  elif a.action=='migrate':
   if not a.output:p.error('migrate requires a new immutable output path')
   raw=read_private(a.input);new=migrate(raw,a.expected_sha256);sha=digest(new);save_new(a.output,new,sha);result={'schema':'gig.itch.product_operation.v1','status':'MIGRATED','output_sha256':sha,'source_sha256':a.expected_sha256,'provider_connected':False}
  else:
   if not a.output or any(v is None for v in(a.source,a.source_sha256,a.container,a.first_frame,a.first_ordinal)):p.error('continue-source requires source/hash/container/boundary and a new output')
   raw=read_private(a.input)
   from terminal.itch_product import ItchProduct
   status=ItchProduct.restore(raw,a.expected_sha256).owner.status()
   admission=ItchSourceAdmission(a.source_sha256,status['capture'],int(status['generation']),a.container,a.first_frame,a.first_ordinal)
   source=read_private(a.source,limit=MAX_BYTES)
   if a.action in ('complete-source','seal-partial-source'):
    from terminal.itch_completed_product import publish_completed,publish_partial
    partial=a.action=='seal-partial-source'
    seal=persist_product_partial_source if partial else complete_product_source
    publish=publish_partial if partial else publish_completed
    capsule,trust=seal(raw,a.expected_sha256,source,admission)
    result=publish(a.output,capsule,trust,admission_path=a.admission_output)
    result.update(schema='gig.itch.product_operation.v1',from_bundle_sha256=a.expected_sha256,
                  source_sha256=a.source_sha256,provider_connected=False)
    print(json.dumps(result,sort_keys=True))
    return 0 if result['status'] in ('COMPLETED_SOURCE_PUBLISHED','PARTIAL_SOURCE_PUBLISHED') else 1
   tail=None
   if a.action=='continue-partial-source':
    new,tail=continue_partial_source(raw,a.expected_sha256,source,admission)
   else:
    new=continue_source(raw,a.expected_sha256,source,admission)
   sha=digest(new);save_new(a.output,new,sha)
   result={'schema':'gig.itch.product_operation.v1','status':'SOURCE_CONTINUED','output_sha256':sha,'from_bundle_sha256':a.expected_sha256,'source_sha256':a.source_sha256,'provider_connected':False}
   if tail is not None:
    result['status']='PARTIAL_SOURCE_CONTINUED'
    key='partial_gzip_tail' if a.container!='binary_file' else 'partial_binary_tail'
    result[key]=dataclasses.asdict(tail)
  print(json.dumps(result,sort_keys=True));return 0
 except (ValueError,OSError,RuntimeError):
  print(json.dumps({'schema':'gig.itch.product_operation.v1','status':'REJECTED','reason':'private_input_integrity_schema_or_migration_admission','raw_retained':False,'provider_connected':False}));return 1
if __name__=='__main__':raise SystemExit(main())
