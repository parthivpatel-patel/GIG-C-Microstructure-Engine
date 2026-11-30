#!/usr/bin/env python3
"""Explicit private authored ITCH session operations. Never starts an application.

Expected hashes are mandatory independent admission,not hashes learned from the
same untrusted file. Schema/code migration is explicit and creates a new revision.
"""
import argparse,dataclasses,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from terminal.itch_product import load,migrate,save_new,digest,read_private,continue_source,continue_partial_source,complete_product_source,persist_product_partial_source
from gig_microstructure.itch_recovery import ItchAdmission,ItchRecovery,ItchSourceAdmission,MAX_BYTES,SOURCE_CONTAINERS

def finish_partial_frame(args,owner,tail):
    from gig_microstructure.itch_capsule_store import ItchCapsulePersistenceError
    from terminal.itch_recovery import publish_new
    from terminal.itch_product import encoded

    checkpoint_path=Path(args.output).absolute()
    receipt_path=Path(args.admission_output).absolute()
    if checkpoint_path==receipt_path or receipt_path.exists() or receipt_path.is_symlink():
        raise ValueError('itch_partial_frame_receipt_output_exists')
    frame=read_private(args.source,limit=65537)
    frame_sha256=digest(frame)
    if frame_sha256!=args.source_sha256 or len(frame)<3 or int.from_bytes(frame[:2],'big')!=len(frame)-2:
        raise ValueError('itch_partial_frame_digest_or_length')

    step=owner.process(frame[2:],frame_offset=tail.next_frame,ordinal=tail.next_ordinal)
    if step['committed'] is not True:
        raise ValueError('itch_partial_frame_not_committed')
    checkpoint=owner.checkpoint()
    admission=dataclasses.replace(owner.admission,artifact_sha256=digest(checkpoint))
    receipt={'schema':'gig.itch.partial_frame_continuation.v1','checkpoint':dataclasses.asdict(admission),
             'parent_capsule_sha256':args.expected_sha256,'parent_admission_sha256':args.admission_sha256,
             'frame_sha256':frame_sha256,'frame_offset':str(tail.next_frame),'ordinal':str(tail.next_ordinal),
             'retained_prefix':dataclasses.asdict(tail),'provider_connected':False}
    receipt_bytes=encoded(receipt)
    receipt['receipt_sha256']=digest(receipt_bytes)
    try:
        ItchRecovery.persist_checkpoint_file(str(checkpoint_path),checkpoint,admission)
    except ItchCapsulePersistenceError as error:
        if not error.published and not error.publication_unknown:
            raise
        return {**receipt,'status':'CHECKPOINT_PUBLICATION_REQUIRES_REOPEN',
                'checkpoint_published':error.published,'publication_unknown':error.publication_unknown,
                'directory_fsync_completed':error.directory_fsync_completed}
    try:
        publish_new(receipt_path,receipt_bytes)
    except (ValueError,OSError,RuntimeError):
        return {**receipt,'status':'CHECKPOINT_PUBLISHED_RECEIPT_OUTPUT_UNAVAILABLE'}
    return {**receipt,'status':'PARTIAL_FRAME_COMMITTED'}


def open_finished_frame(args):
    from terminal.verification.artifacts import decode
    raw=read_private(args.admission_input,limit=8192)
    if digest(raw)!=args.admission_sha256:
        raise ValueError('itch_partial_frame_receipt_digest')
    receipt=decode(raw,numeric_policy='exact-integer')
    if receipt.get('schema')!='gig.itch.partial_frame_continuation.v1' or receipt.get('provider_connected') is not False:
        raise ValueError('itch_partial_frame_receipt_profile')
    fields=receipt.get('checkpoint')
    if type(fields)is not dict or set(fields)!={field.name for field in dataclasses.fields(ItchAdmission)}:
        raise ValueError('itch_partial_frame_checkpoint_admission')
    admission=ItchAdmission(**fields)
    if admission.artifact_sha256!=args.expected_sha256:
        raise ValueError('itch_partial_frame_checkpoint_digest')
    owner=ItchRecovery.restore_checkpoint_file(str(Path(args.input).absolute()),admission)
    return {'status':'ACTIVE_CHECKPOINT_OPENED','source_records':owner.status()['source_records'],
            'checkpoint':fields,'receipt_sha256':args.admission_sha256,'provider_connected':False}

def main(argv=None):
 p=argparse.ArgumentParser()
 source_actions=('continue-source','continue-partial-source','complete-source','seal-partial-source')
 migration_actions=('migrate-completed-source','migrate-partial-source')
 capsule_actions=('open-partial-source','finish-partial-frame')
 p.add_argument('action',choices=['inspect','migrate','open-finished-frame',*migration_actions,*capsule_actions,*source_actions])
 p.add_argument('--input',required=True);p.add_argument('--expected-sha256',required=True)
 p.add_argument('--output');p.add_argument('--admission-output')
 p.add_argument('--admission-input');p.add_argument('--admission-sha256')
 p.add_argument('--source');p.add_argument('--source-sha256');p.add_argument('--container',choices=SOURCE_CONTAINERS)
 p.add_argument('--first-frame',type=int);p.add_argument('--first-ordinal',type=int)
 a=p.parse_args(argv)
 if a.action not in source_actions:
  if any(v is not None for v in (a.container,a.first_frame,a.first_ordinal)) or a.action!='finish-partial-frame' and any(v is not None for v in (a.source,a.source_sha256)):
   p.error('source arguments require a continuation action')
 if a.admission_output is not None and a.action not in ('complete-source','seal-partial-source','finish-partial-frame',*migration_actions):
  p.error('--admission-output requires an immutable capsule operation')
 if a.action not in (*capsule_actions,*migration_actions,'open-finished-frame') and any(v is not None for v in (a.admission_input,a.admission_sha256)):
  p.error('admission input requires a capsule or continuation action')
 try:
  if a.action=='inspect':
   if a.output:p.error('inspect does not write an output')
   product=load(a.input,a.expected_sha256);s=product.owner.status();result={'schema':'gig.itch.product_operation.v1','status':'VALID','source_records':s['source_records'],'capture':s['capture'],'generation':s['generation'],'selected_book':product.selected_book,'playing':False,'provider_connected':False}
  elif a.action=='open-finished-frame':
   if a.output or not a.admission_input or not a.admission_sha256:
    p.error('open-finished-frame requires an independently pinned continuation receipt and no output')
   result={'schema':'gig.itch.product_operation.v1',**open_finished_frame(a)}
  elif a.action in capsule_actions:
   if not a.admission_input or not a.admission_sha256:
    p.error('a partial capsule action requires an independently pinned admission input')
   if a.action=='open-partial-source' and a.output:
    p.error('open-partial-source does not write an output')
   if a.action=='finish-partial-frame' and not all((a.source,a.source_sha256,a.output,a.admission_output)):
    p.error('finish-partial-frame requires a pinned full BinaryFile frame and new checkpoint and receipt paths')
   from terminal.itch_completed_product import load_partial
   owner,tail=load_partial(a.input,a.admission_input,a.admission_sha256,a.expected_sha256)
   if a.action=='finish-partial-frame':
    result=finish_partial_frame(a,owner,tail)
    print(json.dumps(result,sort_keys=True))
    return 0 if result['status']=='PARTIAL_FRAME_COMMITTED' else 1
   status=owner.status()
   result={'schema':'gig.itch.product_operation.v1','status':'PARTIAL_SOURCE_OPENED',
           'capsule_sha256':a.expected_sha256,'source_records':status['source_records'],'capture':status['capture'],
           'generation':status['generation'],'pending_frame':dataclasses.asdict(tail),
           'coordinate_space':'BINARY_FILE' if hasattr(tail,'source_offset') else 'DECOMPRESSED_BINARY_FILE',
           'provider_connected':False}
  elif a.action=='migrate':
   if not a.output:p.error('migrate requires a new immutable output path')
   raw=read_private(a.input);new=migrate(raw,a.expected_sha256);sha=digest(new);save_new(a.output,new,sha);result={'schema':'gig.itch.product_operation.v1','status':'MIGRATED','output_sha256':sha,'source_sha256':a.expected_sha256,'provider_connected':False}
  elif a.action in migration_actions:
   if not all((a.admission_input,a.admission_sha256,a.output,a.admission_output)):
    p.error('capsule migration requires pinned admission and new capsule and admission paths')
   from gig_microstructure.itch_recovery import ItchCompletionAdmission,ItchPartialCapsuleAdmission,ItchRecovery
   from terminal.itch_completed_product import _read_admission,publish_completed,publish_partial
   from terminal.itch_product import implementation_identity
   partial=a.action=='migrate-partial-source'
   admission_type=ItchPartialCapsuleAdmission if partial else ItchCompletionAdmission
   admission=_read_admission(a.admission_input,a.admission_sha256,admission_type)
   if admission.capsule_sha256!=a.expected_sha256:
    raise ValueError('itch_capsule_digest')
   target=implementation_identity()
   if target==admission.checkpoint.implementation_sha256:
    raise ValueError('itch_product_no_migration_needed')
   migrate_capsule=ItchRecovery.migrate_partial_source_capsule if partial else ItchRecovery.migrate_completion_capsule
   publish=publish_partial if partial else publish_completed
   capsule,trust=migrate_capsule(read_private(a.input,limit=MAX_BYTES),admission,target)
   result=publish(a.output,capsule,trust,admission_path=a.admission_output)
   result.update(schema='gig.itch.product_operation.v1',from_capsule_sha256=a.expected_sha256,
                 from_admission_sha256=a.admission_sha256,provider_connected=False)
   print(json.dumps(result,sort_keys=True))
   return 0 if result['status'] in ('COMPLETED_SOURCE_PUBLISHED','PARTIAL_SOURCE_PUBLISHED') else 1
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
