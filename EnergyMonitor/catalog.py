"""Операции над каталогом вне HTTP-обработчиков."""
import os
import stat
import zlib
from datetime import datetime, date, timezone
import ecology as eco
from storage import sha

def day(value):
    return date.fromisoformat(value).isoformat() if value else ''

def scan(s,actor):
    folder=s.root.parent/'incoming'
    folder.mkdir(exist_ok=True)
    if folder.is_symlink():
        raise ValueError('Ссылки на каталоги не обрабатываются.')
    count=0
    for path in sorted(folder.iterdir()):
        info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or path.is_symlink() or path.name.startswith('.'):
            continue
        if not 0<info.st_size<=5_000_000:
            raise ValueError('В incoming есть пустой файл или файл больше 5 МБ.')
        def stamp(ts):
            return datetime.fromtimestamp(ts,tz=timezone.utc).date().isoformat() if ts else ''
        birth=getattr(info,'st_birthtime',info.st_ctime if os.name=='nt' else None)
        try:
            owner=path.owner()
        except (KeyError,NotImplementedError):
            owner=''
        data=path.read_bytes()
        if s.db.execute('SELECT 1 FROM objects WHERE name=? AND sha=?',(path.name,sha(data))).fetchone():
            continue
        cat={'.log':'Журналы','.csv':'Телеметрия'}.get(path.suffix.lower(),'Отчёты')
        ident=eco.insert(s,path.name,cat,owner,'',stamp(birth),stamp(info.st_mtime),
                         stamp(info.st_atime),'Оригинал',data)
        count+=1
        s.log(actor,'Инвентаризация',f'№ {ident} {path.name}')
    if not count:
        raise ValueError('Новых файлов нет. Поместите учебные файлы в папку incoming рядом с main.py.')
    return count

def metadata(s,f):
    category=f['category']
    kind=f['kind']
    if kind not in eco.KINDS or not s.db.execute('SELECT 1 FROM rules WHERE category=?',(category,)).fetchone():
        raise ValueError('Выберите существующие категорию и вид.')
    values=[f.get(k,'').strip() for k in ('owner','dept')]
    if any(len(v)>90 for v in values):
        raise ValueError('Имя владельца и название отдела не должны превышать 90 символов.')
    dates=[day(f.get(k,'')) for k in ('created','changed','accessed')]
    if not dates[1] or any(d>str(eco.today()) for d in dates) or any(d and d<dates[0] for d in dates[1:]):
        raise ValueError('Проверьте даты. Изменение обязательно. Будущие даты и даты до создания недопустимы.')
    return (category,*values,*dates,kind)

def get(s,ident):
    item=next((o for o in eco.objects(s) if o['id']==ident),None)
    if not item:
        raise ValueError('Объект отсутствует. Обновите каталог.')
    return item

def update(s,f):
    ident=int(f['id'])
    old=get(s,ident)
    data=metadata(s,f)
    s.db.execute('UPDATE objects SET category=?,owner=?,dept=?,created=?,changed=?,accessed=?,kind=? WHERE id=?',(*data,ident))
    keys=('category','owner','dept','created','changed','accessed','kind')
    return f'№ {ident} '+', '.join(k for k,v in zip(keys,data) if old[k]!=v)

def archive(s,ident):
    obj=get(s,ident)
    if obj['archived']:
        raise ValueError('Объект уже в архиве.')
    data=s.db.execute('SELECT content FROM objects WHERE id=?',(ident,)).fetchone()[0]
    s.db.execute('UPDATE objects SET archived=1,content=? WHERE id=?',(zlib.compress(data),ident))

def remove(s,ident,confirm):
    item=get(s,ident)
    if not item['expired'] or not item['archived'] or confirm!=str(ident):
        raise ValueError('Удаление разрешено после истечения срока, архивирования и подтверждения номера.')
    s.db.execute('DELETE FROM objects WHERE id=?',(ident,))
    return f'№ {ident} '+item['name']

def download(s,ident):
    item=get(s,ident)
    raw=s.db.execute('SELECT content FROM objects WHERE id=?',(ident,)).fetchone()[0]
    data=zlib.decompress(raw) if item['archived'] else raw
    if sha(data)!=item['sha']:
        raise ValueError('Содержимое не совпадает с контрольной суммой.')
    s.db.execute('UPDATE objects SET accessed=? WHERE id=?',(str(eco.today()),ident))
    return data,item['name']
