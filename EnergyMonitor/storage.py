"""Локальное хранилище одного экземпляра веб-приложения."""
import hashlib
import hmac
import json
import os
import sqlite3
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet
import monitor

BASE = Path(__file__).resolve().parent
ROLES = {"admin":"Администратор", "operator":"Оператор", "audit":"Аудитор"}
SCHEMA = """
CREATE TABLE users(
 id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL, secret TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('admin','operator','audit')), active INTEGER DEFAULT 1);
CREATE TABLE audit(id INTEGER PRIMARY KEY, ts TEXT, actor TEXT, event TEXT, detail TEXT);
CREATE TABLE settings(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE rules(category TEXT PRIMARY KEY, days INTEGER NOT NULL CHECK(days>0));
CREATE TABLE objects(
 id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, category TEXT REFERENCES rules,
 owner TEXT, dept TEXT, created TEXT, changed TEXT, accessed TEXT, sha TEXT,
 size INTEGER NOT NULL, packed INTEGER, kind TEXT, version_key TEXT,
 archived INTEGER DEFAULT 0, content BLOB NOT NULL);
CREATE INDEX hash_group ON objects(sha);
CREATE TABLE runs(id INTEGER PRIMARY KEY, label TEXT, created TEXT, payload BLOB, report TEXT);
"""
DEFAULT = dict(inactive=90, price=2.0, energy=0.04, months=12,
               contact="", started="", completed="", demo=False)

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def sha(data):
    return hashlib.sha256(data).hexdigest()

def password(value, encoded=None):
    salt = bytes.fromhex(encoded.split(":")[0]) if encoded else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", value.encode(), salt, 600000)
    record = salt.hex()+":"+digest.hex()
    return hmac.compare_digest(record, encoded) if encoded else record

def atomic(path, data):
    tmp = path.with_suffix(".tmp-"+secrets.token_hex(6))
    try:
        with tmp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)

def connection(raw=None):
    db = sqlite3.connect(":memory:",check_same_thread=False)
    if raw is not None:
        db.deserialize(raw)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA temp_store=MEMORY")
    return db

def telemetry(data):
    db=sqlite3.connect(":memory:")
    try:
        monitor.init(db)
        counts=monitor.ingest_bytes(db,data)
        rows=monitor.summarize(db)
        if (datetime.fromisoformat(rows[-1][0])-datetime.fromisoformat(rows[0][0])).days>3659:
            raise ValueError("Диапазон превышает 3 660 суток.")
        metric=monitor.metrics(rows)
        again=monitor.ingest_bytes(db,data)
        direct=db.execute("SELECT count(*),sum(total)*.25,sum(it)*.25,max(total),sum(total/it>1.65) FROM samples").fetchone()
        if not (again.get("repeat_file") and direct[0]==metric["n"] and
                abs(direct[1]-metric['total'])<max(1e-7,direct[1]*1e-9) and
                abs(direct[2]-metric['it'])<max(1e-7,direct[2]*1e-9) and
                direct[3:]==(metric["peak"],metric["alerts"])):
            raise ValueError("Контрольные показатели не совпали.")
        return db.serialize(), json.dumps(dict(counts=counts,metrics=metric))
    finally:
        db.close()

class Store:
    def __init__(self, root, keypath):
        self.root=Path(root).resolve()
        self.root.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock()
        self.file=self.root/'monitor.vault'
        self.key=Path(keypath).resolve()
        self.key.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        if not self.key.exists():
            if self.file.exists() or (self.root/'copies').exists():
                raise ValueError("Ключ отсутствует. Верните исходный ключ в "+str(self.key))
            with self.key.open('xb') as k:
                k.write(Fernet.generate_key())
            if os.name!='nt':
                self.key.chmod(0o600)
        self.crypt=Fernet(self.key.read_bytes())
        self.sessions={}
        self.failures={}
        if self.file.exists():
            self.db=connection(self.crypt.decrypt(self.file.read_bytes()))
        else:
            self.db=connection()
            self.db.executescript(SCHEMA)
            self.db.executemany('INSERT INTO rules VALUES(?,?)',[('Телеметрия',365),('Журналы',180),('Отчёты',730)])
            for k,v in DEFAULT.items():
                self.set(k,v)
            self.import_csv((BASE/'example'/'telemetry.csv').read_bytes(),'Ноябрь 2026')
            self.save()

    def get(self,k):
        return json.loads(self.db.execute("SELECT v FROM settings WHERE k=?",(k,)).fetchone()[0])

    def set(self,k,v):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",(k,json.dumps(v,ensure_ascii=False)))

    def log(self,user,event,detail=''):
        self.db.execute("INSERT INTO audit(ts,actor,event,detail) VALUES (?,?,?,?)",(now(),user,event,str(detail)[:360]))

    def save(self):
        self.db.commit()
        try:
            atomic(self.file,self.crypt.encrypt(self.db.serialize()))
        except Exception:
            self.reload()
            raise

    def reload(self):
        if self.file.exists():
            self.db.close()
            self.db=connection(self.crypt.decrypt(self.file.read_bytes()))

    def import_csv(self,data,label):
        if len(data)>5_000_000:
            raise ValueError("Максимальный размер набора 5 МБ.")
        raw,report=telemetry(data)
        ident=self.db.execute("INSERT INTO runs(label,created,payload,report) VALUES(?,?,?,?)",
                              (label[:90],now(),raw,report)).lastrowid
        return ident,json.loads(report)["metrics"]["n"]

    def run_db(self,number):
        row=self.db.execute("SELECT label,payload FROM runs WHERE id=?",(number,)).fetchone()
        if not row:
            raise ValueError("Набор не найден.")
        return row['label'],connection(row['payload'])
