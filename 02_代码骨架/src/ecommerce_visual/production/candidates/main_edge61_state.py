"""MAIN C01 execution journal, not a task identity system or public scheduler.

Explicit enrollment only. Missing/replaced DB or anchor never auto-initializes.
Host must protect the directory/approved anchor; not an anti-admin tamper system.
"""
from contextlib import contextmanager, closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import uuid

from .mcs_identity import TaskIdentity
from .main_edge61_contract import Edge61Error, require, pinned_json


def _now(): return datetime.now(timezone.utc).isoformat()
def _json(x): return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
def _hash(x): return hashlib.sha256(x).hexdigest()
def _paths(path):
    path=Path(path)
    require(path.is_absolute(), 'STATE_PATH_INVALID', 'Absolute local path required')
    require(all(x.casefold()!='user data' for x in path.parts), 'STATE_PATH_INVALID', 'Personal User Data forbidden')
    for p in (path,*path.parents):
        if p.exists() or p.is_symlink():
            info=p.lstat()
            require(not (stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400),
                    'STATE_PATH_INVALID','Reparse state paths forbidden')
    require(not str(path).startswith('\\\\'), 'STATE_PATH_INVALID','Local disk only')
    return path

def _identity(identity):
    require(type(identity) is TaskIdentity and identity.module=='MAIN' and identity.slot=='MAIN-01',
            'STATE_IDENTITY_INVALID','Reuse MAIN MAIN-01 TaskIdentity only')
    return identity.to_dict()


class RunStateStore:
    """SQLite FULL-synchronous transactions and append-only event history.

    Database file identity + immutable, externally pinned enrollment anchor detect
    ordinary deletion/recreation. Never delete rows or reset a store on corruption.
    """
    _schema = 'main-edge61-run-state/1'
    _task_identity = staticmethod(_identity)

    def __init__(self, path, *, anchor_path, expected_anchor_sha256):
        self.path=_paths(path);self.anchor_path=_paths(anchor_path)
        self.expected_anchor_sha256=expected_anchor_sha256
        self.anchor=pinned_json(self.anchor_path,expected_anchor_sha256)
        require(self.anchor.get('schema')==self._schema,'STATE_ANCHOR_INVALID','Wrong enrollment')
        self._check_files()

    @classmethod
    def create(cls,path,*,anchor_path,store_id):
        """Explicit one-time enrollment; caller must later pin the anchor in runtime grant."""
        path=_paths(path);anchor_path=_paths(anchor_path)
        require(type(store_id) is str and bool(store_id.strip()),'STATE_STORE_ID_INVALID','Store identity required')
        require(path!=anchor_path and path.parent.is_dir() and anchor_path.parent.is_dir(),
                'STATE_PATH_INVALID','Existing independent state directories required')
        require(not path.exists() and not anchor_path.exists(),'STATE_ENROLLMENT_EXISTS','Never replace a state store')
        nonce=uuid.uuid4().hex
        try:
            fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_RDWR,0o600);os.close(fd)
            with closing(sqlite3.connect(path)) as c, c:
                c.execute('PRAGMA synchronous=FULL');c.execute('PRAGMA journal_mode=DELETE')
                c.executescript('''
                CREATE TABLE meta (key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE runs (run_id TEXT PRIMARY KEY,task_id TEXT NOT NULL,identity_json TEXT NOT NULL,
                    request_sha TEXT NOT NULL,target TEXT NOT NULL,state TEXT NOT NULL,attempt TEXT NOT NULL,
                    receipt_json TEXT NOT NULL,updated_at TEXT NOT NULL);
                CREATE INDEX task_runs ON runs(task_id);
                CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT,run_id TEXT NOT NULL,
                    at TEXT NOT NULL,kind TEXT NOT NULL,body TEXT NOT NULL,previous TEXT NOT NULL,sha TEXT NOT NULL);
                CREATE TRIGGER no_run_delete BEFORE DELETE ON runs BEGIN SELECT RAISE(ABORT,'RUN_HISTORY_DELETE_FORBIDDEN'); END;
                CREATE TRIGGER no_event_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'EVENT_DELETE_FORBIDDEN'); END;
                CREATE TRIGGER no_event_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'EVENT_UPDATE_FORBIDDEN'); END;
                ''')
                c.execute('INSERT INTO meta VALUES (?,?)',('generation',nonce))
                c.execute('INSERT INTO meta VALUES (?,?)',('store_id',store_id))
            info=path.stat()
            require(info.st_dev!=0 and info.st_ino!=0,'STATE_FILE_ID_UNAVAILABLE','Reliable database file identity required')
            anchor={'schema':cls._schema,'store_id':store_id,'generation':nonce,
                    'device':info.st_dev,'file_id':info.st_ino,'created_at':_now()}
            with anchor_path.open('xb') as f:
                f.write((_json(anchor)+'\n').encode('utf-8'));f.flush();os.fsync(f.fileno())
            return cls(path,anchor_path=anchor_path,expected_anchor_sha256=_hash(anchor_path.read_bytes()))
        except Exception as exc:
            # Partial enrollment is retained for investigation, never removed/reset.
            raise Edge61Error('STATE_ENROLLMENT_FAILED',str(exc)) from exc

    @property
    def store_id(self): return self.anchor['store_id']

    def _check_files(self):
        require(self.path.is_file() and self.anchor_path.is_file(),'STATE_STORE_MISSING','Do not recreate missing state')
        require(_hash(self.anchor_path.read_bytes())==self.expected_anchor_sha256,
                'STATE_ANCHOR_CHANGED','Enrollment changed')
        _paths(self.path);_paths(self.anchor_path)
        s=self.path.stat()
        require(s.st_dev==self.anchor['device'] and s.st_ino==self.anchor['file_id'],
                'STATE_STORE_REPLACED','Database file identity changed')

    def _connect(self):
        self._check_files()
        # mode=rw cannot silently create a missing DB after an earlier check.
        c=sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=5,isolation_level=None)
        try:
            c.row_factory=sqlite3.Row;c.execute('PRAGMA synchronous=FULL');c.execute('PRAGMA journal_mode=DELETE')
            return c
        except BaseException:
            c.close();raise

    @contextmanager
    def _transaction(self):
        c=None
        try:
            c=self._connect();c.execute('BEGIN IMMEDIATE')
            require(dict(c.execute('SELECT key,value FROM meta'))=={
                'generation':self.anchor['generation'],'store_id':self.store_id},
                'STATE_STORE_REPLACED','Database enrollment differs')
            previous='0'*64
            for e in c.execute('SELECT * FROM events ORDER BY seq'):
                expected=_hash(_json([e['run_id'],e['at'],e['kind'],e['body'],previous]).encode('utf-8'))
                require(e['previous']==previous and e['sha']==expected,'STATE_HISTORY_CORRUPT','Event chain differs')
                previous=e['sha']
            self._check_files()
            yield c
            self._check_files();c.execute('COMMIT')
        except Edge61Error:
            if c is not None and c.in_transaction:c.rollback()
            raise
        except Exception as exc:
            if c is not None and c.in_transaction:c.rollback()
            raise Edge61Error('STATE_STORAGE_FAILURE',str(exc)) from exc
        finally:
            if c is not None:c.close()

    def bind_runtime_grant(self,grant):
        require(grant.get('state_store_id')==self.store_id and
                grant.get('state_anchor_sha256')==self.expected_anchor_sha256,
                'STATE_STORE_UNAPPROVED','Runtime grant must pin this store enrollment')
        self._check_files()

    def _event(self,c,run_id,kind,body):
        old=c.execute('SELECT sha FROM events ORDER BY seq DESC LIMIT 1').fetchone()
        prev=old[0] if old else '0'*64;at=_now();body=_json(body)
        h=_hash(_json([run_id,at,kind,body,prev]).encode('utf-8'))
        c.execute('INSERT INTO events(run_id,at,kind,body,previous,sha) VALUES (?,?,?,?,?,?)',
                  (run_id,at,kind,body,prev,h))

    def _gate(self,c,identity):
        ident=self._task_identity(identity);rows=c.execute('SELECT * FROM runs WHERE task_id=? OR run_id=?',
                                               (identity.task_id,identity.run_id)).fetchall()
        logical={k:v for k,v in ident.items() if k!='run_id'}
        for row in rows:
            prior=json.loads(row['identity_json'])
            require(row['task_id']==identity.task_id and
                    {k:v for k,v in prior.items() if k!='run_id'}==logical,
                    'STATE_IDENTITY_CONFLICT','Task/Run reused across identities')
            if row['run_id']==identity.run_id:
                require(prior==ident,'STATE_IDENTITY_CONFLICT','Run identity differs')
                require(row['state']=='RETRY_ALLOWED','RUN_RECONCILIATION_REQUIRED',row['state'])
            else:
                require(row['state']=='RECONCILED_CLOSED','TASK_RECONCILIATION_REQUIRED',row['state'])
        return ident

    def check_available(self,identity):
        with self._transaction() as c:self._gate(c,identity)

    def reserve(self,identity,request_sha256,target):
        require(type(request_sha256) is str and len(request_sha256)==64 and all(x in '0123456789abcdef' for x in request_sha256),'STATE_REQUEST_INVALID','Frozen request SHA required')
        target=_paths(target);require(not target.exists(),'OUTPUT_EXISTS','Existing artifact is never a blind retry')
        attempt=uuid.uuid4().hex
        with self._transaction() as c:
            ident=self._gate(c,identity)
            old=c.execute('SELECT * FROM runs WHERE run_id=?',(identity.run_id,)).fetchone()
            if old:
                require(old['request_sha']==request_sha256 and old['target']==str(target),
                        'RECONCILIATION_SCOPE_MISMATCH','Retry must use the same reconciled payload and target')
                c.execute('UPDATE runs SET state=?,attempt=?,receipt_json=?,updated_at=? WHERE run_id=?',
                          ('RUNNING',attempt,'{}',_now(),identity.run_id))
            else:
                c.execute('INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)',
                    (identity.run_id,identity.task_id,_json(ident),request_sha256,str(target),'RUNNING',attempt,'{}',_now()))
            self._event(c,identity.run_id,'RUNNING',{'identity':ident,'request_sha256':request_sha256,'target':str(target),'attempt':attempt})
        # Durable commit above must complete before a worker can start.
        return {'identity':ident,'request_sha256':request_sha256,'target':str(target),'attempt':attempt}

    def record_job_audit(self,ticket,audit):
        with self._transaction() as c:
            row=c.execute('SELECT * FROM runs WHERE run_id=?',(ticket['identity']['run_id'],)).fetchone()
            require(row is not None and row['state']=='RUNNING' and row['attempt']==ticket['attempt'],
                    'STATE_TRANSITION_INVALID','Audit does not own current attempt')
            receipt={'identity':ticket['identity'],'request_sha256':ticket['request_sha256'],
                     'attempt':ticket['attempt'],'supervision':audit,'manual_reconciliation_required':True}
            c.execute('UPDATE runs SET receipt_json=?,updated_at=? WHERE run_id=?',(_json(receipt),_now(),row['run_id']))
            self._event(c,row['run_id'],'JOB_AUDIT',receipt)

    def finish(self,ticket,*,state,receipt):
        require(state in ('UNKNOWN_EXECUTION','COMPLETED'),'STATE_TRANSITION_INVALID','Invalid completion state')
        with self._transaction() as c:
            row=c.execute('SELECT * FROM runs WHERE run_id=?',(ticket['identity']['run_id'],)).fetchone()
            require(row is not None and row['state']=='RUNNING' and row['attempt']==ticket['attempt'] and
                    row['identity_json']==_json(ticket['identity']) and row['request_sha']==ticket['request_sha256'],
                    'STATE_TRANSITION_INVALID','Attempt is not current RUNNING')
            c.execute('UPDATE runs SET state=?,receipt_json=?,updated_at=? WHERE run_id=?',
                      (state,_json(receipt),_now(),row['run_id']))
            self._event(c,row['run_id'],state,{'attempt':ticket['attempt'],'receipt':receipt})

    def read(self,identity):
        self._task_identity(identity)
        with self._transaction() as c:
            row=c.execute('SELECT * FROM runs WHERE run_id=?',(identity.run_id,)).fetchone()
            if row is None:return None
            require(row['identity_json']==_json(identity.to_dict()),'STATE_IDENTITY_CONFLICT','Run belongs elsewhere')
            d=dict(row);d['identity']=json.loads(d.pop('identity_json'));d['receipt']=json.loads(d.pop('receipt_json'))
            d['manual_reconciliation_required']=d['state'] in ('RUNNING','UNKNOWN_EXECUTION')
            return d

    def reconcile(self,identity,*,record_path,expected_sha256):
        """Pinned human record + current artifact and receipt checks; no reset/delete API."""
        record=pinned_json(record_path,expected_sha256);ident=self._task_identity(identity)
        require(record.get('decision') in ('ALLOW_RETRY','CLOSE_NO_RETRY') and
                record.get('identity')==ident and record.get('store_id')==self.store_id and
                record.get('state_anchor_sha256')==self.expected_anchor_sha256 and
                type(record.get('reviewer')) is str and bool(record['reviewer'].strip()) and
                record.get('manual_identity_artifact_sha_receipt_checked') is True,
                'RECONCILIATION_INVALID','Explicit human identity/artifact/SHA/receipt reconciliation required')
        receipt_ref=record.get('execution_receipt',{})
        receipt=pinned_json(receipt_ref.get('path',''),receipt_ref.get('sha256'))
        with self._transaction() as c:
            row=c.execute('SELECT * FROM runs WHERE run_id=?',(identity.run_id,)).fetchone()
            require(row is not None and row['state'] in ('RUNNING','UNKNOWN_EXECUTION'),
                    'RECONCILIATION_INVALID','Only unresolved execution can be reconciled')
            require(row['identity_json']==_json(ident) and row['request_sha']==record.get('request_sha256') and
                    row['attempt']==record.get('attempt') and receipt.get('identity')==ident and
                    receipt.get('request_sha256')==row['request_sha'] and receipt.get('attempt')==row['attempt'] and
                    receipt.get('manual_reconciliation_complete') is True and
                    receipt.get('cleanup_result')=='VERIFIED_EMPTY',
                    'RECONCILIATION_INVALID','Receipt/attempt/cleanup not reconciled')
            artifact=record.get('artifact',{});target=Path(row['target']);exists=target.exists()
            require(artifact.get('path')==row['target'] and type(artifact.get('exists')) is bool and
                    artifact['exists']==exists,'RECONCILIATION_INVALID','Artifact existence differs')
            if exists:
                require(target.is_file() and not target.is_symlink() and
                        _hash(target.read_bytes())==artifact.get('sha256'),
                        'RECONCILIATION_INVALID','Artifact SHA differs')
            else:
                require(artifact.get('sha256') is None,'RECONCILIATION_INVALID','No fabricated SHA for absent artifact')
            retry=record['decision']=='ALLOW_RETRY'
            require(not retry or not exists,'OUTPUT_EXISTS','Preserved artifact forbids retry')
            new='RETRY_ALLOWED' if retry else 'RECONCILED_CLOSED'
            c.execute('UPDATE runs SET state=?,updated_at=? WHERE run_id=?',(new,_now(),identity.run_id))
            self._event(c,identity.run_id,new,{'reconciliation_sha256':expected_sha256,'record':record})
        return new
