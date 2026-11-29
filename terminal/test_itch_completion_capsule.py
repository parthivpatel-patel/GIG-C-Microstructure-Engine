"""Separate native finished-source replay capsule;authored immutable originals only."""
import dataclasses,gzip,json,os,subprocess,sys,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
import gig_microstructure as gig
from gig_microstructure.itch_recovery import ItchRecovery,ItchAdmission,ItchSourceAdmission,ItchCompletionAdmission,MAX_BYTES
from terminal import test_itch_source_product as fixtures

class CompletionCapsule(unittest.TestCase):
 @classmethod
 def setUpClass(cls):fixtures.SourceProduct.setUpClass.__func__(cls)
 @classmethod
 def tearDownClass(cls):cls.directory.cleanup()
 def create(self,*,compressed=False,**kwargs):
  raw=self.source+b'\0\0';raw=gzip.compress(raw,mtime=0)if compressed else raw
  spec=dataclasses.replace(self.source_a,source_sha256=fixtures.digest(raw),container='single_gzip'if compressed else'binary_file')
  return ItchRecovery.create_completion_capsule(self.image,self.admission,raw,spec,**kwargs)
 def test_plain_and_gzip_reconstruct_exact_finished_state(self):
  for compressed in(False,True):
   capsule,admission=self.create(compressed=compressed);owner=ItchRecovery.restore_completion_capsule(capsule,admission)
   self.assertEqual(capsule[:8],b'GIGSCAP1');self.assertEqual(int.from_bytes(capsule[8:16],'little'),len(self.image));self.assertEqual(capsule[24:24+len(self.image)],self.image);self.assertEqual(admission.capsule_sha256,fixtures.digest(capsule));self.assertTrue(owner.status()['finished']);self.assertTrue(owner.status()['input_complete']);self.assertTrue(owner.status()['session_incomplete']);self.assertEqual(owner.status()['source_records'],'10');self.assertEqual(owner.book(0)['snapshot']['data']['book']['bids'][0]['quantity'],'7');self.assertEqual(owner.original_admission,self.admission);self.assertEqual(owner.source_admission,admission.source)
 def test_capsule_is_deterministic_and_original_owner_unchanged(self):
  prior=ItchRecovery.restore(self.image,self.admission);before=(prior.checkpoint(),prior.canonical());capsule,a=self.create();again,b=self.create();self.assertEqual((capsule,a),(again,b));left=ItchRecovery.restore_completion_capsule(capsule,a);right=ItchRecovery.restore_completion_capsule(capsule,a);self.assertEqual(left.canonical(),right.canonical());self.assertEqual((prior.checkpoint(),prior.canonical()),before);self.assertEqual(a.checkpoint.artifact_sha256,fixtures.digest(self.image))
 def test_explicit_migration_retains_exact_source_and_finished_state(self):
  complete=self.source+b'\0\0'
  members=gzip.compress(complete[:17],mtime=0)+gzip.compress(complete[17:],mtime=0)
  multi_spec=dataclasses.replace(self.source_a,source_sha256=fixtures.digest(members),container='gzip_members')
  multi=ItchRecovery.create_completion_capsule(self.image,self.admission,members,multi_spec)
  for raw,admission in (self.create(),self.create(compressed=True),multi):
   target='e'*64
   migrated,new=ItchRecovery.migrate_completion_capsule(raw,admission,target)
   self.assertEqual(new.source,admission.source)
   self.assertEqual(new.checkpoint.implementation_sha256,target)
   self.assertNotEqual(new.capsule_sha256,admission.capsule_sha256)
   for capsule in (raw,migrated):
    start=24+int.from_bytes(capsule[8:16],'little')
    self.assertEqual(fixtures.digest(capsule[start:]),admission.source.source_sha256)
   before=ItchRecovery.restore_completion_capsule(raw,admission)
   after=ItchRecovery.restore_completion_capsule(migrated,new)
   self.assertEqual((after.status(),after.canonical()),(before.status(),before.canonical()))
   with self.assertRaisesRegex(ValueError,'capsule_digest'):
    ItchRecovery.migrate_completion_capsule(migrated,admission,target)
 def test_partial_migration_preserves_pending_frame_gate(self):
  prefix=self.source[:-1]
  for kind,source in (
      ('binary_file',prefix),('single_gzip',gzip.compress(prefix,mtime=0)),
      ('gzip_members',gzip.compress(prefix[:17],mtime=0)+gzip.compress(prefix[17:],mtime=0))):
   spec=dataclasses.replace(self.source_a,source_sha256=fixtures.digest(source),container=kind)
   raw,admission=ItchRecovery.create_partial_source_capsule(self.image,self.admission,source,spec)
   target='c'*64
   migrated,new=ItchRecovery.migrate_partial_source_capsule(raw,admission,target)
   before,old_tail=ItchRecovery.restore_partial_source_capsule(raw,admission)
   after,tail=ItchRecovery.restore_partial_source_capsule(migrated,new)
   self.assertEqual(new.source,spec)
   self.assertEqual(new.checkpoint.implementation_sha256,target)
   self.assertEqual((after.canonical(),tail),(before.canonical(),old_tail))
   first=tail.next_frame
   frame=self.source[first:]
   wrong=bytes([frame[2]^1])+frame[3:]
   with self.assertRaisesRegex(gig.EngineError,'partial_tail_identity'):
    after.process(wrong,frame_offset=first,ordinal=tail.next_ordinal)
   self.assertTrue(after.process(frame[2:],frame_offset=first,ordinal=tail.next_ordinal)['committed'])
 def test_corruption_rejects_before_trusting_internal_data(self):
  raw,a=self.create()
  for offset in(0,7,8,16,24,len(raw)-1):
   bad=bytearray(raw);bad[offset]^=1;bad=bytes(bad)
   with self.subTest(offset=offset),self.assertRaisesRegex(ValueError,'capsule_digest'):ItchRecovery.restore_completion_capsule(bad,a)
   forged=dataclasses.replace(a,capsule_sha256=fixtures.digest(bad))
   with self.subTest(rehashed=offset),self.assertRaises(gig.EngineError):ItchRecovery.restore_completion_capsule(bad,forged)
 def test_trailing_truncated_and_overflow_lengths_reject_after_rehash(self):
  raw,a=self.create();overflow=raw[:8]+(2**64-1).to_bytes(8,'little')+raw[16:]
  for bad in(raw[:-1],raw+b'x',overflow,raw[:16]+(2**64-1).to_bytes(8,'little')+raw[24:]):
   with self.assertRaises(gig.EngineError):ItchRecovery.restore_completion_capsule(bad,dataclasses.replace(a,capsule_sha256=fixtures.digest(bad)))
 def test_finished_owner_remains_read_only_and_active_codec_refuses_capsule(self):
  raw,a=self.create();owner=ItchRecovery.restore_completion_capsule(raw,a);self.assertFalse(hasattr(owner,'process'));self.assertFalse(hasattr(owner,'checkpoint'))
  with self.assertRaises(gig.EngineError):gig._checked(owner._owner.checkpoint())
  with self.assertRaises(gig.EngineError):ItchRecovery.restore(raw,dataclasses.replace(self.admission,artifact_sha256=fixtures.digest(raw)))
 def test_stale_nested_admission_and_generation_fail_closed(self):
  raw,a=self.create()
  with self.assertRaisesRegex(ValueError,'source_scope'):ItchRecovery.restore_completion_capsule(raw,dataclasses.replace(a,source=dataclasses.replace(a.source,generation=8)))
  stale=dataclasses.replace(a,checkpoint=dataclasses.replace(a.checkpoint,generation=8),source=dataclasses.replace(a.source,generation=8))
  with self.assertRaises(gig.EngineError):ItchRecovery.restore_completion_capsule(raw,stale)
  with self.assertRaises(gig.EngineError):ItchRecovery.restore_completion_capsule(raw,dataclasses.replace(a,checkpoint=dataclasses.replace(a.checkpoint,contract_sha256='0'*64)))
 def test_exact_types_bounds_and_nested_admission_required(self):
  raw,a=self.create()
  for value in(None,{},self.admission):
   with self.assertRaises(ValueError):ItchRecovery.restore_completion_capsule(raw,value)
  for value in(bytearray(raw),'bad',b'x'*81,b'x'*(MAX_BYTES+1)):
   with self.assertRaises(ValueError):ItchRecovery.restore_completion_capsule(value,a)
  for budget in(True,0,-1,2**63):
   with self.assertRaises(ValueError):ItchRecovery.restore_completion_capsule(raw,a,resource_budget_bytes=budget)
  for bad in(dataclasses.replace(a,capsule_sha256='bad'),dataclasses.replace(a,checkpoint={}),dataclasses.replace(a,source={})):
   with self.assertRaises(ValueError):ItchRecovery.restore_completion_capsule(raw,bad)
 def test_small_resource_budgets_do_not_publish_a_candidate(self):
  raw,a=self.create()
  with self.assertRaises(gig.EngineError):self.create(resource_budget_bytes=1)
  with self.assertRaises(gig.EngineError):ItchRecovery.restore_completion_capsule(raw,a,resource_budget_bytes=1)
 def test_encoder_requires_original_complete_source_and_original_hashes(self):
  for raw in(self.source,self.source+b'\0',self.source+b'\0\0x'):
   spec=dataclasses.replace(self.source_a,source_sha256=fixtures.digest(raw))
   with self.assertRaises(gig.EngineError):ItchRecovery.create_completion_capsule(self.image,self.admission,raw,spec)
  with self.assertRaises(ValueError):ItchRecovery.create_completion_capsule(self.image,self.admission,b'\0\0',self.source_a)
 def test_default_sdk_without_capability_never_falls_back(self):
  raw,a=self.create()
  with patch('gig_microstructure.itch_recovery._native',types.SimpleNamespace()):
   with self.assertRaisesRegex(ValueError,'sdk_streaming_disabled'):self.create()
   with self.assertRaisesRegex(ValueError,'sdk_streaming_disabled'):ItchRecovery.restore_completion_capsule(raw,a)
 def test_actual_new_process_restores_retained_capsule(self):
  raw,a=self.create(compressed=True)
  with tempfile.TemporaryDirectory()as directory:
   p=Path(directory);(p/'capsule').write_bytes(raw);(p/'admission').write_text(json.dumps(dataclasses.asdict(a)))
   script="""import json,socket,sys
from pathlib import Path
def no(*a,**k):raise AssertionError('NO_APPLICATION_OR_NETWORK')
socket.socket.bind=no;socket.socket.connect=no;socket.socket.connect_ex=no
from gig_microstructure.itch_recovery import ItchRecovery,ItchAdmission,ItchSourceAdmission,ItchCompletionAdmission
p=Path(sys.argv[1]);v=json.loads((p/'admission').read_text());a=ItchCompletionAdmission(v['capsule_sha256'],ItchAdmission(**v['checkpoint']),ItchSourceAdmission(**v['source']));o=ItchRecovery.restore_completion_capsule((p/'capsule').read_bytes(),a);print(json.dumps({'status':o.status(),'canonical':o.canonical()}))
"""
   out=subprocess.run([sys.executable,'-c',script,str(p)],env=os.environ.copy(),capture_output=True,text=True,check=True,timeout=30);value=json.loads(out.stdout);self.assertEqual(value['canonical'],ItchRecovery.restore_completion_capsule(raw,a).canonical());self.assertTrue(value['status']['finished']);self.assertEqual(value['status']['source_records'],'10')
 def test_operator_migration_publishes_new_private_capsule_and_admission(self):
  from terminal.itch_completed_product import load_completed
  raw,admission=self.create(compressed=True)
  receipt=json.dumps(dataclasses.asdict(admission)).encode()
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);original=root/'capsule';metadata=root/'admission'
   target=root/'new-capsule';target_metadata=root/'new-admission'
   for path,content in ((original,raw),(metadata,receipt)):
    path.write_bytes(content);path.chmod(0o600)
   cmd=[sys.executable,'scripts/manage_itch_session.py','migrate-completed-source',
        '--input',str(original),'--expected-sha256',fixtures.digest(raw),'--admission-input',str(metadata),
        '--admission-sha256',fixtures.digest(receipt),'--output',str(target),'--admission-output',str(target_metadata)]
   result=subprocess.run(cmd,capture_output=True,text=True,check=True,timeout=30)
   info=json.loads(result.stdout)
   self.assertEqual(info['status'],'COMPLETED_SOURCE_PUBLISHED')
   self.assertEqual(info['from_capsule_sha256'],fixtures.digest(raw))
   self.assertFalse(info['provider_connected'])
   restored=load_completed(str(target),str(target_metadata),info['admission_sha256'])
   self.assertEqual(restored.owner.canonical(),ItchRecovery.restore_completion_capsule(raw,admission).canonical())
   self.assertEqual((original.read_bytes(),metadata.read_bytes()),(raw,receipt))
   self.assertEqual((target.stat().st_mode&0o777,target_metadata.stat().st_mode&0o777),(0o600,0o600))
   before=(target.read_bytes(),target_metadata.read_bytes())
   self.assertEqual(subprocess.run(cmd,capture_output=True,timeout=30).returncode,1)
   self.assertEqual((target.read_bytes(),target_metadata.read_bytes()),before)
