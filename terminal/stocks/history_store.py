"""Opt-in private SQLite snapshots:bounded immutable revisions,not an exchange archive."""
import hashlib,json,os,re,sqlite3,stat,time,threading
from terminal.verification.artifacts import decode,sync_private_parent
from pathlib import Path
from contextlib import contextmanager
from .history import HistorySource,normalize

MAX_SNAPSHOTS=32
MAX_PAYLOAD=512*1024
RETENTION_SECONDS=7*86400


def canonical(core):
    return json.dumps(core,sort_keys=True,separators=(',',':')).encode()

def require_schema(db):
    if (db.execute('PRAGMA user_version').fetchone()!=(1,) or
            db.execute('PRAGMA application_id').fetchone()!=(1195984712,)):
        raise ValueError('history_storage_schema_version')
    objects=db.execute('SELECT type,name,tbl_name FROM sqlite_master ORDER BY type,name LIMIT 3').fetchall()
    if objects!=[('index','sqlite_autoindex_snapshots_1','snapshots'),('table','snapshots','snapshots')]:
        raise ValueError('history_storage_schema_objects')
    columns=db.execute('PRAGMA table_info(snapshots)').fetchall()
    if [(r[1],r[2],r[5]) for r in columns]!=[
        ('revision','TEXT',1),('symbol','TEXT',0),('timeframe','TEXT',0),('created','REAL',0),('payload','BLOB',0),
    ]:
        raise ValueError('history_storage_schema_columns')


def verify(value):
    # Rebuild the exact canonical core;never trust a supplied digest/extra field.
    if type(value) is not dict:raise ValueError('history_storage_contract')
    if type(value.get('source')) is not dict or len(value['source'])!=9 or type(value.get('bars')) is not list or len(value['bars'])>256:raise ValueError('history_storage_budget')
    source=HistorySource(**value['source']);rows=[]
    for row in value['bars']:
        rows.append({k:row[k] for k in ('timestamp','open','high','low','close','volume')})
    if type(value.get('page_count')) is not int or not 1<=value['page_count']<=4 or type(value.get('source_sha256')) is not list or len(value['source_sha256'])!=value['page_count'] or any(type(v) is not str or not re.fullmatch('[0-9a-f]{64}',v) for v in value['source_sha256']):raise ValueError('history_storage_page_metadata')
    core=normalize(value['symbol'],value['timeframe'],[{'bars':rows,'sha256':value['source_sha256'][0]}],source,has_more=value['has_more'])
    core['page_count']=value['page_count'];core['source_sha256']=list(value['source_sha256'])
    del core['canonical_sha256'];core['canonical_sha256']=hashlib.sha256(canonical(core)).hexdigest()
    for key in core:
        if value.get(key)!=core[key]:raise ValueError('history_storage_integrity')
    return core


class HistoryStore:
    def __init__(self,directory,*,allow_observed=False,clock=time.time,observe_scope=None):
        if type(allow_observed) is not bool:raise ValueError('history_observed_retention_boolean_required')
        if observe_scope is not None and not callable(observe_scope):raise ValueError('history_observed_retention_scope')
        self.lock=threading.RLock()
        self.clock=clock;self._allow_observed=allow_observed;self._observe_scope=observe_scope
        root=Path(directory).absolute()
        if any(p.is_symlink() for p in (root,*root.parents)):raise ValueError('history_storage_symlink')
        root.mkdir(parents=True,exist_ok=True,mode=0o700)
        info=root.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)&0o077:
            raise ValueError('history_storage_private_directory_required')
        self.directory_identity=info.st_dev,info.st_ino
        self.path=root/'history.sqlite3'
        fd=os.open(self.path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            s=os.fstat(fd)
            if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=os.getuid() or stat.S_IMODE(s.st_mode)&0o077:raise ValueError('history_storage_private_file_required')
            self.database_identity=s.st_dev,s.st_ino
        finally:os.close(fd)
        initialized=False
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            version=db.execute('PRAGMA user_version').fetchone()[0]
            application=db.execute('PRAGMA application_id').fetchone()[0]
            if (version,application)==(0,0):
                if db.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchone():
                    raise ValueError('history_storage_schema_version')
                db.execute('CREATE TABLE snapshots(revision TEXT PRIMARY KEY,symbol TEXT,timeframe TEXT,created REAL,payload BLOB)')
                db.execute('PRAGMA application_id=1195984712')
                db.execute('PRAGMA user_version=1')
                initialized=True
            require_schema(db)
            db.execute('DELETE FROM snapshots WHERE created<?',(self.clock()-RETENTION_SECONDS,))
        if initialized:
            try:sync_private_parent(self.path,self.directory_identity)
            except (OSError,ValueError,NotImplementedError):
                raise ValueError('history_storage_directory_sync_failed') from None
    @contextmanager
    def connect(self):
        with self.lock:
            with self._connect() as db:yield db
    @property
    def allow_observed(self):
        return self._allow_observed and (self._observe_scope is None or self._observe_scope())

    def require_observed(self):
        if not self.allow_observed:
            raise ValueError('history_observed_retention_not_approved')

    def _check_location(self):
        directory=self.path.parent.lstat()
        file=self.path.lstat()
        if ((directory.st_dev,directory.st_ino)!=self.directory_identity or not stat.S_ISDIR(directory.st_mode)
                or directory.st_uid!=os.getuid() or directory.st_mode&0o077
                or (file.st_dev,file.st_ino)!=self.database_identity or not stat.S_ISREG(file.st_mode)
                or file.st_uid!=os.getuid() or file.st_mode&0o077 or file.st_nlink!=1):
            raise ValueError('history_storage_identity_changed')
        if file.st_size>32*1024*1024:raise ValueError('history_storage_disk_budget')

    @contextmanager
    def _connect(self):
        try:
            self._check_location()
            db=sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=2)
            try:
                self._check_location()
                db.execute('PRAGMA trusted_schema=OFF')
                if db.execute('PRAGMA page_size').fetchone()[0]!=4096:raise ValueError('history_storage_schema_version')
                db.execute('PRAGMA journal_mode=DELETE');db.execute('PRAGMA synchronous=FULL')
                db.execute('PRAGMA secure_delete=ON');db.execute('PRAGMA max_page_count=8192')
                with db:
                    yield db
                    self._check_location()
            finally:db.close()
        except (OSError,sqlite3.Error):
            raise ValueError('history_storage_unavailable') from None
    def save(self,value):
        core=verify(value)
        observed=core['source']['origin']!='HISTORICAL_SYNTHETIC'
        if observed:self.require_observed()
        raw=canonical(core)
        if type(raw) is not bytes or len(raw)>MAX_PAYLOAD:raise ValueError('history_storage_payload_budget')
        revision=hashlib.sha256(raw).hexdigest();now=self.clock()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM snapshots WHERE created<?',(now-RETENTION_SECONDS,))
            existing=db.execute("""SELECT CASE WHEN typeof(payload)='blob' AND length(payload)<=?
                                   THEN payload ELSE NULL END FROM snapshots WHERE revision=?""",(MAX_PAYLOAD,revision)).fetchone()
            if existing is not None and existing[0]!=raw:raise ValueError('history_storage_revision_conflict')
            if existing is None:
                if db.execute('SELECT count(*) FROM snapshots').fetchone()[0]>=MAX_SNAPSHOTS:raise ValueError('history_storage_capacity_delete_explicitly')
                db.execute('INSERT INTO snapshots VALUES(?,?,?,?,?)',(revision,core['symbol'],core['timeframe'],now,raw))
            if observed:self.require_observed()
        return {'revision':revision,'record_count':core['record_count'],'retention_seconds':RETENTION_SECONDS}
    def read(self,revision):
        with self.connect() as db:
            return self.read_revision(db,revision,self.clock())

    def read_revision(self,db,revision,now):
        self.key(revision)
        row=db.execute("""SELECT symbol,timeframe,created,
                CASE WHEN typeof(payload)='blob' AND length(payload)<=? THEN payload ELSE NULL END
                FROM snapshots WHERE revision=?""",(MAX_PAYLOAD,revision)).fetchone()
        if row is None or type(row[2]) not in (int,float) or not now-RETENTION_SECONDS<=row[2]<=now:
            raise ValueError('history_revision_missing_or_expired')
        value=self._read_payload(revision,*row[:2],row[3])
        if value['source']['origin']!='HISTORICAL_SYNTHETIC' and not self.allow_observed:raise ValueError('history_observed_retention_not_approved')
        return value

    @staticmethod
    def _read_payload(revision,symbol,timeframe,raw):
        if type(raw) is not bytes or hashlib.sha256(raw).hexdigest()!=revision:raise ValueError('history_storage_digest')
        value=verify(decode(raw,numeric_policy='exact-integer'))
        if canonical(value)!=raw or (value['symbol'],value['timeframe'])!=(symbol,timeframe):
            raise ValueError('history_storage_revision_scope')
        return value

    def list(self):
        if self._allow_observed and not self.allow_observed:return []
        now=self.clock()
        admitted=[]
        with self.connect() as db:
            # The v1 index has no origin column. Admit the origin from the
            # digest-bound payload before exposing any index metadata.
            rows=db.execute("""SELECT revision,symbol,timeframe,created,
                    CASE WHEN typeof(payload)='blob' AND length(payload)<=? THEN payload ELSE NULL END
                    FROM snapshots WHERE created BETWEEN ? AND ?
                    ORDER BY created DESC,revision LIMIT ?""",
                    (MAX_PAYLOAD,now-RETENTION_SECONDS,now,MAX_SNAPSHOTS))
            for revision,symbol,timeframe,created,raw in rows:
                self.key(revision)
                value=self._read_payload(revision,symbol,timeframe,raw)
                if value['source']['origin']=='HISTORICAL_SYNTHETIC' or self.allow_observed:
                    admitted.append({'revision':revision,'symbol':symbol,'timeframe':timeframe,'retained_at_unix':created})
        if self._allow_observed and not self.allow_observed:return []
        return admitted
    def delete(self,revision):
        self.key(revision)
        with self.connect() as db:db.execute('DELETE FROM snapshots WHERE revision=?',(revision,))
    @staticmethod
    def key(value):
        if type(value) is not str or not re.fullmatch('[0-9a-f]{64}',value):raise ValueError('history_revision')


def configured(environment):
    if environment.get('GIG_HISTORY_STORE_ENABLED')!='1':return None
    directory=environment.get('GIG_HISTORY_STORE_DIRECTORY')
    if not directory:raise ValueError('history_storage_directory_required')
    def observe_scope():
        return (environment.get('GIG_HISTORY_STORE_ENABLED')=='1' and
                environment.get('GIG_HISTORY_STORE_DIRECTORY')==directory and
                environment.get('GIG_HISTORY_OBSERVED_RETENTION_APPROVED')=='1')
    return HistoryStore(directory,allow_observed=observe_scope(),observe_scope=observe_scope)
