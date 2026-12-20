"""Зашифрованные копии SQLite и истории DBM. Восстановление в отдельную папку."""
import base64
import json
import re
import secrets
from datetime import datetime, timezone
from types import SimpleNamespace
from storage import atomic, connection, sha
from ecology import history

PAGE=4096

def folders(s):
    path=s.root/'copies'
    path.mkdir(exist_ok=True)
    return path

def names(s):
    return sorted((p.stem for p in folders(s).glob('*.bak') if re.fullmatch(r'\d{20}-[FI]',p.stem)), reverse=True)

def read(s,name):
    if not re.fullmatch(r'\d{20}-[FI]',name):
        raise ValueError('Неверное имя копии.')
    path=folders(s)/(name+'.bak')
    if not path.is_file():
        raise ValueError('В цепочке не хватает файла '+name+'.bak')
    return json.loads(s.crypt.decrypt(path.read_bytes()))

def unpack(s,name):
    chain=[]
    while name:
        if len(chain)>100:
            raise ValueError('Слишком длинная цепочка. Создайте новую полную копию.')
        doc=read(s,name)
        if doc['base'] and doc['base']>=name:
            raise ValueError('Нарушен порядок версий.')
        chain.append(doc)
        name=doc['base']
    if not chain:
        raise ValueError('Выберите копию.')
    raw=bytearray()
    for doc in reversed(chain):
        size=doc['size']
        if size>len(raw):
            raw.extend(bytes(size-len(raw)))
        del raw[size:]
        for i,data in doc['blocks'].items():
            pos=int(i)*PAGE
            raw[pos:pos+PAGE]=base64.b64decode(data,validate=True)
        if sha(raw)!=doc['sha']:
            raise ValueError('Контрольная сумма не совпала. Выберите другую копию.')
    return bytes(raw),len(chain)

def create(s,inc=False):
    s.db.commit()
    sql=s.db.serialize()
    raw=len(sql).to_bytes(8,'big')+sql+json.dumps(history(s)).encode()
    base=''
    prev=b''
    if inc:
        versions=names(s)
        if not versions:
            raise ValueError('Сначала создайте полную копию.')
        base=versions[0]
        prev,n=unpack(s,base)
        if n>=100:
            raise ValueError('После 100 звеньев нужна новая полная копия.')
    blocks={i//PAGE:base64.b64encode(raw[i:i+PAGE]).decode() for i in range(0,len(raw),PAGE)
            if prev[i:i+PAGE]!=raw[i:i+PAGE]}
    payload=dict(blocks=blocks,sha=sha(raw),base=base,size=len(raw))
    ident=datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')+('-I' if inc else '-F')
    atomic(folders(s)/(ident+'.bak'),s.crypt.encrypt(json.dumps(payload).encode()))
    return ident

def check(s,name,restore=False):
    raw,n=unpack(s,name)
    end=8+int.from_bytes(raw[:8],'big')
    sql,trend=raw[8:end],json.loads(raw[end:])
    result='SHA-256 совпал. Звеньев в цепочке — '+str(n)+'. '
    if restore:
        folder=s.root/'restored'/(name+'-'+secrets.token_hex(3))
        folder.mkdir(parents=True)
        file=folder/'monitor.vault'
        atomic(file,s.crypt.encrypt(sql))
        copy=SimpleNamespace(root=folder,crypt=s.crypt)
        history(copy,trend,replace=True)
        sql=s.crypt.decrypt(file.read_bytes())
        if history(copy)!=trend or sql!=raw[8:end]:
            raise ValueError('После записи в отдельную папку данные различаются.')
        result+='Восстановлено в state/restored/'+folder.name+'. '
    db=connection(sql)
    try:
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or db.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Ошибка целостности восстановленной базы.')
        count=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        runs=db.execute('SELECT count(*) FROM runs').fetchone()[0]
        return result+f'SQLite — OK. Объектов — {count}, наборов — {runs}, снимков — {len(trend)}.'
    finally:
        db.close()
