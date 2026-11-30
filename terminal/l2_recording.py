"""Bounded permission-aware L2 source log and deterministic replay, private only.

No web input paths. Uncommitted directories are explicitly incomplete. No observed
log is ever created unless operator permission and recording are separately enabled.
"""
import hashlib
from itertools import islice
import os
from pathlib import Path
import shutil
import tempfile
import time
from .providers.kraken import Permission,ProviderError,decode
from .recording import canonical,root_path,safe_id,sync_directory,publish_directory,DirectoryPublicationUncertain
from .verification.artifacts import read_bytes_at,decode as decode_object

MAX_RECORDS=512
MAX_BYTES=2*1024*1024
MAX_AGE=86400
SCHEMA='gig.terminal.l2_log.v1'
SCHEMA2='gig.terminal.l2_log.v2'
JOINT_SCHEMA='gig.terminal.kraken_joint_log.v1'
JOINT_DEPTH_SCHEMA='gig.terminal.kraken_joint_log.v2'
JOINT_SCHEMAS=(JOINT_SCHEMA,JOINT_DEPTH_SCHEMA)

def recording_object(raw):
    try:return decode_object(raw)
    except ValueError as error:
        # Preserve the existing public duplicate-key classification.
        if getattr(error,'code',None)=='duplicate_json_field':
            raise ProviderError('duplicate_json_key') from None
        raise

def bounded_entries(path,limit):
    with os.scandir(path) as scan:return [Path(e.path) for e in islice(scan,limit)]

def optional_ns(value):
    if value is None:return
    if type(value) is not str or len(value)>19 or not value.isascii() or not value.isdecimal() or str(int(value))!=value or int(value)>2**63-1:
        raise ValueError('recording_timestamp')

class L2Writer:
    def __init__(self,directory,identity,*,symbol='BTC/USD',origin='HISTORICAL_SYNTHETIC',
                 enabled=False,permission=None,retention_seconds=MAX_AGE,clock=time.time,version=1):
        if enabled is not True:raise ValueError('recording_disabled')
        if type(version) is not int or version not in (1,2):raise ValueError('recording_version')
        self.version=version
        if origin not in ('HISTORICAL_SYNTHETIC','LIVE_OBSERVED'):raise ValueError('recording_origin')
        if origin=='LIVE_OBSERVED':
            if not isinstance(permission,Permission):raise ValueError('recording_permission')
            permission.require_live()
            if not permission.recording_approved:raise ValueError('retention_permission_unverified')
        if symbol not in ('BTC/USD','ETH/USD') or type(retention_seconds) is not int or not 1<=retention_seconds<=MAX_AGE:
            raise ValueError('recording_configuration')
        root=root_path(directory);self.identity=safe_id(identity);self.target=root/self.identity
        if self.target.exists() or self.target.is_symlink():raise ValueError('recording_exists')
        if len(bounded_entries(root,8))>=8:raise ValueError('recording_dataset_budget')
        self.origin,self.symbol,self.clock=origin,symbol,clock
        self.created=int(clock())
        if not 0<=self.created<=2**63-1:raise ValueError('recording_clock')
        self.retention=retention_seconds;self.count=self.size=0;self.previous=None
        self.digest=hashlib.sha256();self.closed=False;self._published=False
        self.stage=Path(tempfile.mkdtemp(prefix='.pending-l2-',dir=root))
        try:
            fd=os.open(self.stage/'pending.json',os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,'wb') as stream:
                stream.write(canonical({'schema':'gig.l2.pending.v1','created_unix_seconds':self.created,'retention_seconds':self.retention}))
                stream.flush();os.fsync(stream.fileno())
            sync_directory(self.stage)
            sync_directory(root)  # Durable stage name and deadline precede raw-source writes.
            fd=os.open(self.stage/'events.jsonl',os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            self.stream=os.fdopen(fd,'wb')
        except BaseException:shutil.rmtree(self.stage,ignore_errors=True);raise
    def append(self,raw,receive_ns,*,receive_unix_ns=None,normalized=None):
        if self.closed:raise ValueError('recording_closed')
        try:
            self._decode_source(raw)
            if type(receive_ns) is not int or not 0<=receive_ns<=2**63-1 or (self.previous is not None and receive_ns<self.previous):
                raise ValueError('recording_receive_clock')
            value={'ordinal':self.count,'receive_monotonic_ns':str(receive_ns),'raw':raw}
            if self.version==2:
                optional_ns(receive_unix_ns)
                if type(normalized) is not dict or len(canonical(normalized))>65536:raise ValueError('recording_normalized')
                value.update(receive_unix_ns=receive_unix_ns,normalized=normalized)
            elif normalized is not None or receive_unix_ns is not None:raise ValueError('recording_version')
            row=canonical(value)+b'\n'
            if self.count>=MAX_RECORDS or self.size+len(row)>MAX_BYTES:raise ValueError('recording_budget')
            written=self.stream.write(row)
            if written!=len(row):raise OSError('short_recording_write')
            self.digest.update(row);self.count+=1;self.size+=len(row);self.previous=receive_ns
        except BaseException:
            self.abort();raise
    def _decode_source(self,raw):
        return decode(raw)
    def finish(self,reason='operator_stopped',*,before_publish=None):
        if self.closed:raise ValueError('recording_closed')
        if self.clock()>self.created+self.retention:
            self.abort();raise ValueError('recording_expired')
        if reason not in ('operator_stopped','fixture_complete','record_budget','disconnected'):raise ValueError('recording_end_reason')
        manifest=self._manifest(reason)
        try:
            self.stream.flush();os.fsync(self.stream.fileno())
            self._validate_finish(manifest)
            self.stream.close()
            fd=os.open(self.stage/'manifest.json',os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,'wb') as stream:stream.write(canonical(manifest));stream.flush();os.fsync(stream.fileno())
            (self.stage/'pending.json').unlink()
            sync_directory(self.stage)
            if self.clock()>self.created+self.retention:raise ValueError('recording_expired')
            if before_publish is not None:before_publish()
            try:
                publish_directory(self.stage,self.target)
            except DirectoryPublicationUncertain:
                self._published=True
                self.closed=True
                raise
            self._published=True
            self.closed=True
            return manifest
        except BaseException:self.abort();raise
    def _validate_finish(self,manifest):
        pass
    def _manifest(self,reason):
        manifest={'schema':SCHEMA if self.version==1 else SCHEMA2,'identity':self.identity,'origin':self.origin,'provider':'kraken',
            'profile':'provisional_kraken_v2','symbol':self.symbol,'records':self.count,'bytes':self.size,
            'sha256':self.digest.hexdigest(),'complete':True,'created_unix_seconds':self.created,
            'retention_seconds':self.retention,'price_scale':100000000,'quantity_scale':100000000,
            'initialization':'first_valid_subscribed_L2_snapshot_required_not_L3'}
        if self.version==2:manifest.update(venue='Kraken',interval_end_reason=reason,market_session_complete=False)
        return manifest
    def abort(self):
        if not self.closed:
            self.closed=True;self.stream.close();shutil.rmtree(self.stage,ignore_errors=True)


def recording_members(directory,identity,*,expected_manifest=None,allow_observed=True):
    from gig_microstructure.itch_capsule_store import _parent
    target=root_path(directory)/safe_id(identity)
    descriptor,name=_parent(target/'manifest.json',private_directory=True)
    try:
        raw=read_bytes_at(descriptor,name,8192)
        manifest=recording_object(raw)
        if type(manifest) is not dict:raise ValueError('recording_manifest')
        if manifest.get('schema') in JOINT_SCHEMAS:
            from .kraken_joint_recording import joint_object
            manifest=joint_object(raw)
        if (manifest.get('schema') not in (SCHEMA,SCHEMA2,*JOINT_SCHEMAS) or
            manifest.get('identity')!=identity or manifest.get('complete') is not True or
            manifest.get('origin') not in ('HISTORICAL_SYNTHETIC','LIVE_OBSERVED')):
            raise ValueError('recording_manifest')
        if expected_manifest is not None and manifest!=expected_manifest:
            raise ValueError('recording_manifest_changed')
        if manifest['origin']=='LIVE_OBSERVED' and not allow_observed:
            raise ValueError('observed_processing_permission_required')
        return manifest,read_bytes_at(descriptor,'events.jsonl',MAX_BYTES)
    finally:
        os.close(descriptor)


def load_l2(directory,identity,*,clock=time.time,expected_manifest=None,allow_observed=True):
    m,body=recording_members(directory,identity,expected_manifest=expected_manifest,allow_observed=allow_observed)
    if m.get('schema') in JOINT_SCHEMAS:
        from .kraken_joint_recording import validate_log
        return validate_log(identity,m,body,clock=clock)
    if (m.get('schema') not in (SCHEMA,SCHEMA2) or m.get('identity')!=identity or m.get('complete') is not True
            or m.get('origin') not in ('HISTORICAL_SYNTHETIC','LIVE_OBSERVED') or m.get('provider')!='kraken'
            or m.get('profile')!='provisional_kraken_v2' or m.get('symbol') not in ('BTC/USD','ETH/USD')
            or m.get('price_scale')!=100000000 or m.get('quantity_scale')!=100000000):raise ValueError('recording_manifest')
    if m.get('initialization')!='first_valid_subscribed_L2_snapshot_required_not_L3' or m.get('market_session_complete',False) is not False or m.get('complete_initialization',False) is not False:
        raise ValueError('recording_false_completeness')
    if m['schema']==SCHEMA2 and (m.get('venue')!='Kraken' or m.get('interval_end_reason') not in ('operator_stopped','fixture_complete','record_budget','disconnected')):
        raise ValueError('recording_manifest')
    for key,minimum,maximum in [('created_unix_seconds',0,2**63-1),('retention_seconds',1,MAX_AGE),('records',0,MAX_RECORDS),('bytes',0,MAX_BYTES)]:
        if type(m.get(key)) is not int or not minimum<=m[key]<=maximum:raise ValueError('recording_manifest')
    if clock()<m['created_unix_seconds'] or clock()-m['created_unix_seconds']>m['retention_seconds']:raise ValueError('recording_expired')
    if len(body)!=m['bytes'] or hashlib.sha256(body).hexdigest()!=m['sha256']:raise ValueError('recording_digest')
    if body and not body.endswith(b'\n'):raise ValueError('recording_truncated')
    rows=[];previous=None
    for i,line in enumerate(body.splitlines()):
        row=recording_object(line)
        keys={'ordinal','receive_monotonic_ns','raw'}
        if m['schema']==SCHEMA2:keys|={'receive_unix_ns','normalized'}
        if type(row) is not dict or set(row)!=keys or type(row['ordinal']) is not int or row['ordinal']!=i:
            raise ValueError('recording_ordinal')
        ns=row['receive_monotonic_ns']
        if type(ns) is not str or not ns.isascii() or not ns.isdecimal() or str(int(ns))!=ns or not 0<=int(ns)<=2**63-1:
            raise ValueError('recording_receive_clock')
        if previous is not None and int(ns)<previous:raise ValueError('recording_receive_clock')
        if m['schema']==SCHEMA2:
            optional_ns(row['receive_unix_ns'])
            if type(row['normalized']) is not dict or len(canonical(row['normalized']))>65536:raise ValueError('recording_normalized')
        decode(row['raw']);previous=int(ns);rows.append(row)
        if len(rows)>MAX_RECORDS:raise ValueError('recording_budget')
    if len(rows)!=m['records']:raise ValueError('recording_count')
    return m,rows


def replay_l2(manifest,rows,position=None):
    """Fresh native state at every seek. No source order, timestamp or L3 inference."""
    if manifest.get('schema') in JOINT_SCHEMAS:
        from .kraken_joint_recording import replay_joint
        return replay_joint(manifest,rows,position)
    import gig_microstructure as gig
    from .providers.kraken import KrakenBookAdapter
    if position is None:position=len(rows)
    if type(position) is not int or not 0<=position<=len(rows)<=MAX_RECORDS:raise ValueError('replay_position')
    book=gig._native.AggregateDepth(32,1048576)
    def apply(**e):gig._checked((book.snapshot if e['snapshot'] else book.update)(e['bids'],e['asks'],e['sequence']))
    origin='HISTORICAL_SYNTHETIC' if manifest['origin']=='HISTORICAL_SYNTHETIC' else 'LIVE_OBSERVED'
    adapter=KrakenBookAdapter(apply,symbol=manifest['symbol'],price_scale=manifest['price_scale'],quantity_scale=manifest['quantity_scale'],origin=origin)
    for row in rows[:position]:
        receipt=adapter.feed(row['raw'],int(row['receive_monotonic_ns']))
        if 'normalized' in row and receipt!=row['normalized']:raise ValueError('recording_normalization_mismatch')
    state=gig._checked(book.state())
    return {'schema_version':'1','mode':'HISTORICAL_REPLAY','origin':'HISTORICAL_SYNTHETIC' if origin=='HISTORICAL_SYNTHETIC' else 'HISTORICAL_OBSERVED',
        'position':position,'event_count':len(rows),'native':state,'source_sha256':manifest['sha256'],
        'complete_initialization':False,'initialization_scope':'aggregate_subscribed_L2_only',
        'trades':list(adapter.trades),'exchange_sequence':None}
