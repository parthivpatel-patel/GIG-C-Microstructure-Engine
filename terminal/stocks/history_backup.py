"""Owner-private bounded SQLite backup/restore. No caller file paths,overwrite or network."""
import hashlib,json,os,sqlite3,tempfile,time,shutil,stat,math
from terminal.verification.artifacts import decode,read_bytes,sync_private_parent
from pathlib import Path
from .history_store import MAX_PAYLOAD,MAX_SNAPSHOTS,RETENTION_SECONDS,canonical,require_schema,verify
from terminal.session_recovery import _publish_revision

MAX_BACKUP_BYTES=32*1024*1024


def _private(path):
    s=path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=os.getuid() or s.st_mode&0o077 or s.st_size>MAX_BACKUP_BYTES:raise ValueError('history_backup_private_file')


def _copy(source,target):
    deadline=time.monotonic()+5
    def progress(status,left,total):
        if (status!=sqlite3.SQLITE_DONE and time.monotonic()>deadline) or total>8192:raise ValueError('history_backup_copy_budget')
    source.backup(target,pages=64,progress=progress,sleep=.05)


def _validate(db,store):
    db.execute('PRAGMA trusted_schema=OFF')
    if (db.execute('PRAGMA page_size').fetchone()!=(4096,) or not 1<=db.execute('PRAGMA page_count').fetchone()[0]<=8192 or
        db.execute('PRAGMA quick_check').fetchone()!=('ok',)):raise ValueError('history_backup_database')
    require_schema(db)
    if (db.execute('SELECT count(*) FROM (SELECT 1 FROM snapshots LIMIT ?)',(MAX_SNAPSHOTS+1,)).fetchone()[0]>MAX_SNAPSHOTS or
            db.execute("SELECT 1 FROM snapshots WHERE typeof(payload)!='blob' OR length(payload)>? LIMIT 1",(MAX_PAYLOAD,)).fetchone()):
        raise ValueError('history_backup_payload_budget')
    rows=db.execute('SELECT revision,symbol,timeframe,created,payload FROM snapshots').fetchall()
    uses_observed=False
    for revision,symbol,timeframe,created,raw in rows:
        if type(raw) is not bytes or hashlib.sha256(raw).hexdigest()!=revision:raise ValueError('history_backup_revision')
        core=verify(decode(raw,numeric_policy='exact-integer'))
        if canonical(core)!=raw:raise ValueError('history_backup_revision')
        if (symbol,timeframe)!=(core['symbol'],core['timeframe']) or type(created) not in (int,float) or not math.isfinite(created) or not 0<=created<=store.clock()+1:raise ValueError('history_backup_index_metadata')
        if core['source']['origin']!='HISTORICAL_SYNTHETIC':
            store.require_observed()
            uses_observed=True
    return len(rows),uses_observed


def _staging(store):
    store._check_location()
    if shutil.disk_usage(store.path.parent).free<128*1024*1024:raise ValueError('history_backup_free_disk_budget')
    fd,name=tempfile.mkstemp(prefix='.history-stage-',suffix='.sqlite3',dir=store.path.parent);os.close(fd)
    return Path(name)


def backup(store):
    with store.lock:
        final=store.path.parent/'history.backup.sqlite3';manifest=store.path.parent/'history.backup.json'
        if final.exists() or manifest.exists():raise ValueError('history_backup_exists_delete_explicitly')
        stage=_staging(store)
        try:
            with store.connect() as source:
                _validate(source,store)
                target=sqlite3.connect(stage)
                try:
                    _copy(source,target);count,uses_observed=_validate(target,store)
                finally:target.close()
            _private(stage)
            fd=os.open(stage,os.O_RDONLY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
            raw=read_bytes(stage,MAX_BACKUP_BYTES,private=True);digest=hashlib.sha256(raw).hexdigest()
            # Commit marker is published only after staging and syncing the
            # SQLite bytes. Neither artifact can replace a prior revision.
            record={'schema':'gig.history.backup.v1','sha256':digest,'bytes':len(raw),'revisions':count,'database_version':1}
            if uses_observed:store.require_observed()
            os.link(stage,final);stage.unlink()
            try:
                _publish_revision(manifest,canonical(record),maximum_size=4096,
                    exists='history_backup_exists_delete_explicitly',uncertain='history_backup_publication_uncertain',
                    error_type=ValueError,before_publish=store.require_observed if uses_observed else None)
            except (OSError,ValueError,RuntimeError):
                raise OSError('history_backup_publication_uncertain') from None
            return record
        finally:
            if stage.exists():stage.unlink()


def restore(store):
    with store.lock:
        source_path=store.path.parent/'history.backup.sqlite3';manifest=store.path.parent/'history.backup.json'
        _private(source_path);_private(manifest)
        store._check_location()
        record=decode(read_bytes(manifest,4096,private=True),numeric_policy='exact-integer')
        if (set(record)!={'schema','sha256','bytes','revisions','database_version'} or
            record['schema']!='gig.history.backup.v1' or record['database_version']!=1 or
            type(record['bytes'])is not int or not 1<=record['bytes']<=MAX_BACKUP_BYTES or
            type(record['revisions'])is not int or not 0<=record['revisions']<=MAX_SNAPSHOTS):
            raise ValueError('history_backup_manifest')
        raw=read_bytes(source_path,MAX_BACKUP_BYTES,private=True)
        if record['sha256']!=hashlib.sha256(raw).hexdigest() or record['bytes']!=len(raw):
            raise ValueError('history_backup_digest')
        stage=_staging(store)
        try:
            # SQLite opens only the private copy of the bytes whose hash passed.
            # Reopening the original pathname after hashing could parse another revision.
            fd=os.open(stage,os.O_WRONLY|os.O_NOFOLLOW)
            with os.fdopen(fd,'wb') as stream:
                if stream.write(raw)!=len(raw):raise OSError('history_backup_short_copy')
            candidate=sqlite3.connect(stage)
            try:
                if _validate(candidate,store)[0]!=record['revisions']:raise ValueError('history_backup_revision_count')
                candidate.execute('PRAGMA secure_delete=ON')
                candidate.execute('DELETE FROM snapshots WHERE created<?',(store.clock()-RETENTION_SECONDS,))
                candidate.commit()
                count,uses_observed=_validate(candidate,store)
                # Restore rows under the destination transaction so a grant
                # change can roll back the entire replacement before commit.
                with store.connect() as destination:
                    destination.execute('BEGIN IMMEDIATE')
                    require_schema(destination)
                    destination.execute('DELETE FROM snapshots')
                    rows=candidate.execute('SELECT revision,symbol,timeframe,created,payload FROM snapshots')
                    destination.executemany('INSERT INTO snapshots VALUES(?,?,?,?,?)',rows)
                    if uses_observed:store.require_observed()
            finally:candidate.close()
            return {'schema':'gig.history.restore.v1','restored_revisions':count,'source_backup_sha256':record['sha256'],'policy':'expired rows excluded;observed retention gates rechecked'}
        finally:
            if stage.exists():stage.unlink()


def delete_backup(store):
    with store.lock:
        store._check_location()
        changed=False
        for name in ('history.backup.json','history.backup.sqlite3'):
            path=store.path.parent/name
            if path.exists():_private(path);path.unlink();changed=True
        if changed:sync_private_parent(store.path,store.directory_identity)
        return {'schema':'gig.history.backup.v1','deleted':True}
