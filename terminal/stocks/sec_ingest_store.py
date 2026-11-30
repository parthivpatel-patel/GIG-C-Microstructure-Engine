"""Explicit permission-gated private immutable source revisions. No auto retention.

Uses the existing native/source immutable writer,not a new journal algorithm.
Quotas include orphan temp files;publication uncertainty requires explicit reopen.
"""
import fcntl,hashlib,os,re,stat
from pathlib import Path
from contextlib import contextmanager
from terminal.verification.artifacts import read_bytes_at
from .sec_filing_ingest import MAX_IMAGE,IngestError
class FilingCheckpointStore:
 def __init__(self,root,*,enabled=False,retention_approved=False,max_revisions=16,max_bytes=64*1024*1024,before_publish=None,after_publish=None):
  if enabled is not True or retention_approved is not True:raise IngestError('sec_ingest_retention_disabled')
  if type(max_revisions)is not int or not 1<=max_revisions<=16 or type(max_bytes)is not int or not 1<=max_bytes<=64*1024*1024:raise IngestError('sec_ingest_store_budget')
  self.root=Path(root).absolute();self.max_revisions=max_revisions;self.max_bytes=max_bytes;self.before=before_publish;self.after=after_publish
  with self._directory() as descriptor:
   info=os.fstat(descriptor)
   self.directory_identity=info.st_dev,info.st_ino

 @contextmanager
 def _directory(self):
  from gig_microstructure.itch_capsule_store import ItchCapsulePersistenceError,_parent
  try:descriptor,_=_parent(self.root/'checkpoint',private_directory=True)
  except ItchCapsulePersistenceError:
   if any(path.is_symlink() for path in (self.root,*self.root.parents)):
    raise IngestError('sec_ingest_store_directory_symlink')from None
   raise IngestError('sec_ingest_store_private_directory_required')from None
  try:
   info=os.fstat(descriptor)
   pinned=getattr(self,'directory_identity',(info.st_dev,info.st_ino))
   if (info.st_dev,info.st_ino)!=pinned:raise IngestError('sec_ingest_store_directory_changed')
   yield descriptor
  finally:os.close(descriptor)

 @staticmethod
 def _file(info):
  if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid()
      or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)&0o077):
   raise IngestError('sec_ingest_store_private_required')
  return info

 @contextmanager
 def _lock(self):
  with self._directory() as descriptor:
   fd=os.open('.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=descriptor)
   try:
    self._file(os.fstat(fd))
    try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:raise IngestError('sec_ingest_store_busy')from None
    yield descriptor
   finally:os.close(fd)

 def _read_member(self,descriptor,leaf):
  before=self._file(os.stat(leaf,dir_fd=descriptor,follow_symlinks=False))
  raw=read_bytes_at(descriptor,leaf,MAX_IMAGE)
  after=self._file(os.stat(leaf,dir_fd=descriptor,follow_symlinks=False))
  signature=lambda info:(info.st_dev,info.st_ino,info.st_size,info.st_ctime_ns,info.st_mtime_ns)
  if signature(before)!=signature(after):raise IngestError('sec_ingest_store_member_changed')
  return raw

 def _scope_hook(self,hook):
  with self._directory():
   if hook:hook()
  with self._directory():
   pass

 def save(self,raw):
  if type(raw)is not bytes or not 1<=len(raw)<=MAX_IMAGE:raise IngestError('sec_ingest_store_payload')
  sha=hashlib.sha256(raw).hexdigest();leaf=sha+'.json'
  with self._lock() as descriptor:
   try:
    existing=self._read_member(descriptor,leaf)
   except FileNotFoundError:
    existing=None
   if existing is not None:
    if existing!=raw:raise IngestError('sec_ingest_store_existing_corrupt')
    return sha
   count=total=0
   with os.scandir(descriptor) as entries:
    for entry in entries:
     if entry.name=='.lock':continue
     count+=1
     if count>self.max_revisions:raise IngestError('sec_ingest_store_revisions')
     total+=self._file(entry.stat(follow_symlinks=False)).st_size
     if total+len(raw)>self.max_bytes:raise IngestError('sec_ingest_store_bytes')
   if count>=self.max_revisions or len(raw)>self.max_bytes:raise IngestError('sec_ingest_store_exhausted')
   from terminal.itch_recovery import publish_new
   publish_new(self.root/leaf,raw,before_publish=lambda:self._scope_hook(self.before),
               after_publish=lambda:self._scope_hook(self.after))
  return sha

 def load(self,sha):
  if type(sha)is not str or not re.fullmatch('[0-9a-f]{64}',sha):raise IngestError('sec_ingest_store_identity')
  with self._directory() as descriptor:
   raw=self._read_member(descriptor,sha+'.json')
  if hashlib.sha256(raw).hexdigest()!=sha:raise IngestError('sec_ingest_store_integrity')
  return raw
