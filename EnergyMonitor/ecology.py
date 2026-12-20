"""Инвентаризация и оценка данных. Все объёмы до форматирования — в байтах."""
import dbm.dumb
import json
import re
import zlib
from collections import Counter,defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from storage import sha,now

GIB=1024**3
KINDS=('Оригинал','Резервная','Производная')

def today():
    return datetime.now(timezone.utc).date()

def version(name):
    stem=Path(name).stem.casefold()
    return re.sub(r'[-_. ](?:ver|v|версия)[-_ ]?\d+$','',stem)+Path(name).suffix.lower()

def insert(s,name,category,owner,dept,created,changed,accessed,kind,data):
    if not data or len(data)>5_000_000:
        raise ValueError('Размер одного файла должен быть от 1 байта до 5 МБ.')
    if not name or len(name)>120 or any(c in name for c in '/\\\r\n\x00'):
        raise ValueError('Используйте имя файла без пути, не длиннее 120 символов.')
    if kind not in KINDS or not s.db.execute('SELECT 1 FROM rules WHERE category=?',(category,)).fetchone():
        raise ValueError('Выберите категорию и вид копии из списка.')
    n,size=s.db.execute('SELECT count(*),coalesce(sum(size),0) FROM objects').fetchone()
    if n>=500 or size+len(data)>50_000_000:
        raise ValueError('Предел учебного каталога — 500 объектов и 50 МБ исходных файлов.')
    return s.db.execute("""INSERT INTO objects
        (name,category,owner,dept,created,changed,accessed,sha,size,packed,kind,version_key,content)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (name,category,owner,dept,created,changed,accessed,sha(data),len(data),len(zlib.compress(data)),
         kind,version(name),data)).lastrowid

def seed(s):
    if s.get('demo'):
        raise ValueError('Демонстрационный каталог уже добавлен. Повторная загрузка отменена.')
    # Имя, объём в КиБ, образец содержимого, дни с изменения и с обращения, группа, вид, владелец.
    rows=[
     ('power_v1.csv',320,1,210,165,0,0,'Илья'),
     ('power_v2.csv',384,2,36,5,0,0,'Илья'),
     ('power_copy.csv',384,2,31,3,0,1,'Илья'),
     ('cooling.csv',256,3,47,32,0,0,'Анна'),
     ('cooling_old.csv',256,3,390,214,0,1,'Анна'),
     ('ups.log',144,4,15,2,1,0,'Лев'),
     ('climate.log',192,5,190,151,1,0,'Лев'),
     ('pue_v1.txt',80,6,148,106,2,2,'Анна'),
     ('pue_v2.txt',96,7,18,1,2,2,'Анна'),
     ('pue_export.txt',96,7,12,2,2,2,'Анна'),
     ('legacy.log',64,8,120,None,1,0,''),
     ('audit.log',128,9,25,1,1,0,'Лев')]
    ref=today()
    def day(n):return (ref-timedelta(days=n)).isoformat() if n is not None else ''
    for name,kb,key,delta,access,group,kind,owner in rows:
        line=f'zone-{key},sample-kW,{13+key}.125,UTC\n'.encode()
        data=(line*(kb*1024//len(line)+1))[:kb*1024]
        insert(s,name,('Телеметрия','Журналы','Отчёты')[group],owner,
               ('Эксплуатация','Диспетчерская','Аналитика')[group],
               day(delta+5),day(delta),day(access),KINDS[kind],data)
    s.set('demo',True)

def objects(s):
    rules=dict(s.db.execute("SELECT category,days FROM rules"))
    limit=s.get('inactive')
    items=[dict(r) for r in s.db.execute('SELECT id,name,owner,dept,created,changed,accessed,sha,size,packed,category,kind,version_key,archived FROM objects ORDER BY id')]
    versions=defaultdict(set)
    for o in items:versions[o['version_key']].add(o['sha'])
    seen={}
    # Для одинакового содержимого приоритет у оригинала, затем у свежей копии.
    for o in sorted(items,key=lambda x:(x['kind']!='Оригинал',-int(x['changed'].replace('-','') or '0'),x['id'])):
        o['duplicate_of']=seen.get(o['sha'])
        seen.setdefault(o['sha'],o['id'])
        o['versions']=len(versions[o['version_key']])>1
        o['ext']=Path(o['name']).suffix.lower() or 'без расширения'
        o['age']=(today()-datetime.fromisoformat(o['changed']).date()).days
        o['dark']=bool(o['accessed']) and (today()-datetime.fromisoformat(o['accessed']).date()).days>=limit
        o['expired']=o['age']>=rules[o['category']]
        o['missing']=any(not o[k] for k in ('owner','dept','created','changed','accessed','sha'))
        o['invalid']=o['age']<0 or o['size']<1 or not o['dept'].strip() or not o['ext'].startswith('.')
        o['contradiction']=bool(o['created'] and o['created']>o['changed'] or o['accessed'] and (o['accessed']>today().isoformat() or o['created'] and o['accessed']<o['created']))
        o['fault']=o['missing'] or o['invalid'] or o['contradiction']
        o['flags']=[text for key,text in [('duplicate_of','Дубль'),('dark','Без обращений'),('versions','Версия'),('expired','Срок истёк'),('fault','Проверить'),('archived','Архив')] if o[key]]
        o['used']=o['packed'] if o['archived'] else o['size']
        if o['duplicate_of']:
            o['action']=f'Сверить с № {o["duplicate_of"]}'
            o['gain']=o['used']
        elif o['dark'] and not o['archived']:
            o['action']='Рассмотреть сжатие'
            o['gain']=max(0,o['size']-o['packed'])
        elif o['fault']:
            o['action']='Проверить метаданные'
            o['gain']=0
        else:
            o['action']='Сохранить'
            o['gain']=0
    return items

def archive_due(s,actor):
    due=s.db.execute("""SELECT o.id,o.content FROM objects o JOIN rules r USING(category)
       WHERE o.archived=0 AND julianday(?) - julianday(o.changed)>=r.days""",(today().isoformat(),)).fetchall()
    for o in due:
        s.db.execute("UPDATE objects SET content=?, archived=1 WHERE id=?",(zlib.compress(o['content']),o['id']))
        s.log(actor,'Автоархив',f'Объект № {o["id"]}')
    return len(due)

def metrics(s):
    rows=objects(s)
    n=len(rows)
    total=sum(o['size'] for o in rows)
    used=sum(o['used'] for o in rows)
    count=lambda key:sum(bool(o[key]) for o in rows)
    amount=lambda key:sum(o['size'] for o in rows if o[key])
    d=amount('duplicate_of')/(total or 1)
    u=amount('dark')/(total or 1)
    q=count('fault')/(n or 1)
    r=count('expired')/(n or 1)
    score=100*(1-.35*d-.30*u-.20*q-.15*r) if n else None
    risk=sum(o['size'] for o in rows if o['dark'] or o['duplicate_of'])
    risk_used=sum(o['used'] for o in rows if o['dark'] or o['duplicate_of'])
    gain=sum(o['gain'] for o in rows)
    months=s.get('months')
    groups={}
    for key in ['ext','category','dept','kind']:
        result=Counter()
        for o in rows:result[o[key] or 'Не указано']+=o['size']
        groups[key]=dict(result)
    return dict(n=n,total=total,used=used,d=d,u=u,q=q,r=r,score=score,risk=risk,
        risk_used=risk_used,gain=gain,packed=sum(o['packed'] for o in rows),
        double=amount('duplicate_of'),dark=amount('dark'),versions=count('versions'),
        missing=count('missing'),invalid=count('invalid'),contradiction=count('contradiction'),
        expired=count('expired'),archived=count('archived'),average=sum(o['age'] for o in rows)/(n or 1),
        maxage=max((o['age'] for o in rows),default=0),groups=groups,
        users=s.db.execute('SELECT count(*) FROM users').fetchone()[0],
        price=s.get('price'),energy=s.get('energy'),months=months,
        cost=used/GIB*months*s.get('price'),power=used/GIB*months*s.get('energy'),
        risk_cost=risk_used/GIB*months*s.get('price'),risk_power=risk_used/GIB*months*s.get('energy'),
        save_cost=gain/GIB*months*s.get('price'),save_power=gain/GIB*months*s.get('energy'))

def history(s,write=None,replace=False):
    # DBM хранит зашифрованные снимки. Чтение и запись под блокировкой Store.
    with dbm.dumb.open(str(s.root/'trend'),'n' if replace else 'c') as h:
        if write is not None:
            for item in write:
                key=f'{len(h)+1:010d}'.encode()
                h[key]=s.crypt.encrypt(json.dumps(item).encode())
        return [json.loads(s.crypt.decrypt(h[k])) for k in sorted(h.keys())]

def snapshot(s,reason):
    m=metrics(s)
    history(s,[{k:m[k] for k in ('score','n','total','used','d','u','q','r')}|dict(event=reason,ts=now())])
