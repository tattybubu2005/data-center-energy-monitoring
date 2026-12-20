"""HTTP-приложение для локального запуска одним процессом."""
import csv
import io
import math
import secrets
import sqlite3
import time
from urllib.parse import quote
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware
from cryptography.fernet import InvalidToken
import backup
import catalog
import ecology as eco
import views as ui
from storage import ROLES, password

ADMIN={'users','backups','access','scan','remove','archive','rules','full','inc','check','restore','author'}
CATALOG={'seed','scan','add','update','download','archive','remove','rules'}
PAGES={'energy','catalog','ecology','rules','author','audit','runs','readings','edit','users','backups','report'}

def go(page):
    return RedirectResponse('/'+page,status_code=303)

def error(note,code=400,target=''):
    return HTMLResponse(ui.shell('Энергомонитор ЦОД',ui.sect('Операция не выполнена',
        '<p role="alert">'+ui.e(note)+'</p><p>'+ui.link(target,'Продолжить')+'</p>')),status_code=code)

def set_rules(s,f):
    for k in ('inactive','months','price','energy'):
        v=float(f[k].replace(',','.')) if k in ('price','energy') else int(f[k])
        if not math.isfinite(v) or v<0 or (k in ('inactive','months') and not 1<=v<=36500) or v>1e8:
            raise ValueError('Проверьте стоимость, энергию и положительные сроки.')
        s.set(k,v)
    for r in s.db.execute('SELECT rowid FROM rules').fetchall():
        v=int(f['rule'+str(r[0])])
        if not 1<=v<=36500:
            raise ValueError('Допустимый срок — от 1 до 36 500 дней.')
        s.db.execute('UPDATE rules SET days=? WHERE rowid=?',(v,r[0]))

def report(s):
    output=io.StringIO(newline='')
    w=csv.writer(output,delimiter=';')
    m=eco.metrics(s)
    w.writerow(['Индекс','D','U','Q','R','Объектов','Потенциал, байт','Экономия, руб.','Экономия, кВт·ч'])
    w.writerow([m[k] for k in ('score','d','u','q','r','n','gain','save_cost','save_power')])
    w.writerow(['Номер','Файл','Размер, байт','Занято, байт','Состояние','Действие','Потенциал, байт'])
    for o in eco.objects(s):
        name=o['name']
        if name.lstrip().startswith(('=','-','+','@')):
            name="'"+name
        w.writerow([o['id'],name,o['size'],o['used'],', '.join(o['flags']),o['action'],o['gain']])
    return Response(output.getvalue().encode('utf-8-sig'),media_type='text/csv',
                    headers={'Content-Disposition':'attachment; filename=ecology.csv'})

def authorize(s,f,sid,action):
    login=f['login'].strip().casefold()
    pw=f['password']
    if not 3<=len(login)<=40 or not all(c.isalnum() or c in '._-' for c in login) or not 8<=len(pw)<=128:
        raise ValueError('Логин — от 3 до 40 букв, цифр или знаков ._- и пароль от 8 до 128 символов.')
    person=s.db.execute('SELECT * FROM users WHERE login=?',(login,)).fetchone()
    if action=='register':
        if person:
            raise ValueError('Этот логин уже занят. Выберите другой или войдите.')
        first=not s.db.execute('SELECT 1 FROM users LIMIT 1').fetchone()
        s.db.execute('INSERT INTO users(login,secret,role,active) VALUES(?,?,?,?)',
                    (login,password(pw),'admin' if first else 'audit',int(first)))
        s.log(login,'Регистрация','Администратор' if first else 'Ожидает разрешения')
        s.save()
        if not first:
            return HTMLResponse(ui.shell('Регистрация завершена',ui.sect('Заявка принята',
                '<p>Дождитесь активации администратором.</p>'+ui.link('login','Вернуться ко входу'))))
    else:
        attempts=[t for t in s.failures.get(login,[]) if time.monotonic()-t<60]
        if len(attempts)>=5:
            return error('Слишком много попыток. Повторите через минуту.',429,'login')
        if not person or not password(pw,person['secret']) or not person['active']:
            s.failures[login]=attempts+[time.monotonic()]
            return error('Проверьте логин и пароль. Учётная запись должна быть активна.',403,'login')
        s.failures.pop(login,None)
    s.sessions.pop(sid,None)
    new=secrets.token_urlsafe(32)
    s.sessions[new]=dict(login=login,token=secrets.token_urlsafe(32),seen=time.monotonic(),notice='')
    s.log(login,'Вход')
    s.save()
    resp=go('energy')
    resp.set_cookie('session',new,httponly=True,samesite='strict')
    resp.delete_cookie('guest')
    return resp

def change(s,user,action,f,data,file):
    actor=user['login']
    ident=f.get('id','')
    event,details,target='','','catalog'
    result=None
    if action=='seed':
        eco.seed(s)
        event='Демонстрационный каталог'
        details='Добавлено 12 объектов'
    elif action=='scan':
        event,details='Сканирование incoming',f'Добавлено — {catalog.scan(s,actor)}'
    elif action=='add':
        num=eco.insert(s,file,*catalog.metadata(s,f),data)
        event,details='Добавление',f'№ {num} {file}'
    elif action=='update':
        event,details='Изменение карточки',catalog.update(s,f)
    elif action=='archive':
        catalog.archive(s,int(ident))
        event,details='Архивирование','№ '+ident
    elif action=='remove':
        event,details='Удаление',catalog.remove(s,int(ident),f.get('confirm'))
    elif action=='download':
        raw,name=catalog.download(s,int(ident))
        result=Response(raw,media_type='application/octet-stream',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(name,safe='')})
        event,details='Обращение','№ '+ident
    elif action=='rules':
        set_rules(s,f)
        event,details,target='Изменение правил',f'Период без обращений — {s.get("inactive")} дн.','ecology'
    elif action=='import-csv':
        if s.db.execute('SELECT count(*) FROM runs').fetchone()[0]>=15:
            raise ValueError('Достигнут предел учебного стенда — 15 наборов.')
        num,n=s.import_csv(data,file)
        event,details,target='Импорт CSV',f'Набор № {num}, принято {n}','runs'
    elif action=='author':
        start,end=catalog.day(f['started']),catalog.day(f['completed'])
        if not start or not end or end<start or not 1<=len(f['contact'].strip())<=120:
            raise ValueError('Укажите контакт и проверьте порядок дат.')
        s.set('started',start)
        s.set('completed',end)
        s.set('contact',f['contact'].strip())
        event,target='Обновление сведений об авторе','author'
    elif action=='access':
        p=s.db.execute('SELECT * FROM users WHERE id=?',(int(ident),)).fetchone()
        if not p or p['id']==user['id'] or f['role'] not in ROLES or f['active'] not in ('0','1'):
            raise ValueError('Выберите другую учётную запись, роль и доступ.')
        s.db.execute('UPDATE users SET role=?,active=? WHERE id=?',(f['role'],int(f['active']),p['id']))
        for k in list(s.sessions):
            if s.sessions[k]['login']==p['login']:
                del s.sessions[k]
        event,details,target='Изменение доступа',p['login']+' · '+ROLES[f['role']]+' · '+('открыт' if f['active']=='1' else 'закрыт'),'users'
    elif action in ('full','inc'):
        event,details,target='Копия создана',backup.create(s,action=='inc'),'backups'
    elif action in ('check','restore'):
        event='Проверка копии' if action=='check' else 'Восстановление'
        details,target=backup.check(s,ident,action=='restore'),'backups'
    else:
        return error('Действие не найдено.',404),''
    s.log(actor,event,details)
    if action in CATALOG:
        count=eco.archive_due(s,actor)
        if count:
            details+=f'. Перенесено в архив — {count}'
    s.save()
    if action in CATALOG:
        eco.snapshot(s,event)
    return result or go(target),event+' · '+details

def create_app(s):
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=['localhost','127.0.0.1','testserver'])

    @app.middleware('http')
    async def headers(req,call_next):
        resp=await call_next(req)
        resp.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer',
            'Content-Security-Policy':"default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})
        return resp

    def dispatch(req,page,f,data,filename):
        sid=req.cookies.get('session','')
        sess=s.sessions.get(sid)
        if sess and time.monotonic()-sess['seen']>1800:
            s.sessions.pop(sid,None)
            sess=None
        post=req.method=='POST'
        if page in ('register','login'):
            if not post:
                token=secrets.token_urlsafe(32)
                first=not s.db.execute('SELECT 1 FROM users LIMIT 1').fetchone()
                result=HTMLResponse(ui.auth(token,page=='register' or first,first))
                result.set_cookie('guest',token,httponly=True,samesite='strict')
                return result
            if not f.get('token') or not secrets.compare_digest(req.cookies.get('guest',''),f['token']):
                return error('Форма устарела. Повторите вход.',403,'login')
            return authorize(s,f,sid,page)
        if not sess:
            return go('login')
        sess['seen']=time.monotonic()
        user=s.db.execute('SELECT * FROM users WHERE login=? AND active=1',(sess['login'],)).fetchone()
        if not user:
            return go('login')
        if not page:
            return go('energy')
        if not post:
            if page not in PAGES:
                return error('Страница не найдена.',404)
            if page=='report':
                s.log(user['login'],'Выгрузка отчёта')
                s.save()
                return report(s)
            if page in ('catalog','ecology','edit') and eco.archive_due(s,'Система'):
                s.save()
                eco.snapshot(s,'Автоархив')
            result=ui.Panel(s,user,sess['token'],req.query_params).render(page,sess['notice'])
            sess['notice']=''
            return HTMLResponse(result)
        if not secrets.compare_digest(sess['token'],f.get('token','')):
            raise PermissionError
        if page=='logout':
            s.log(user['login'],'Выход')
            s.save()
            del s.sessions[sid]
            resp=go('login')
            resp.delete_cookie('session')
            return resp
        if user['role']=='audit' or (page in ADMIN and user['role']!='admin'):
            raise PermissionError
        resp,sess['notice']=change(s,user,page,f,data,filename)
        return resp

    @app.api_route('/{page:path}',methods=['GET','POST'])
    async def handler(request:Request,page:str):
        f,data,filename={},b'',''
        if request.method=='POST':
            try:
                if not 0<int(request.headers.get('content-length','0'))<=5_100_000:
                    return error('Проверьте размер формы. Допустим один файл до 5 МБ.',413)
                async with request.form(max_files=1,max_fields=30) as form:
                    f=dict(form)
                    if 'file' in f:
                        upload=f.pop('file')
                        data=await upload.read(5_000_001)
                        filename=upload.filename
            except Exception:
                return error('Форма не прочитана. Выберите один небольшой файл.')
        with s.lock:
            try:
                return dispatch(request,page,f,data,filename)
            except Exception as exc:
                s.db.rollback()
                if isinstance(exc,PermissionError):
                    return error('Недостаточно прав или истёк срок действия формы.',403)
                if isinstance(exc,InvalidToken):
                    return error('Не удалось проверить подпись. Проверьте целостность копии и ключ.',409)
                if isinstance(exc,ValueError) and str(exc) and 'А'<=str(exc)[0]<='я':
                    return error(str(exc))
                if isinstance(exc,(KeyError,ValueError,TypeError,csv.Error,OverflowError)):
                    return error('Проверьте поля формы, кодировку UTF-8, формат даты и числа.')
                if isinstance(exc,(OSError,sqlite3.Error)):
                    return error('Хранилище недоступно. Проверьте права, свободное место и журнал операций.',503)
                return error('Ошибка обработки. Обновите страницу и проверьте журнал операций.',500)
    return app
