"""Представления. HTML собирается на сервере. Внешние строки экранируются."""
import json
from html import escape
from storage import BASE,ROLES
import backup
import catalog
import ecology as eco

def e(x):
    return escape(str(x),quote=True)

def fmt(v,d=0):
    return '—' if v is None else f'{v:,.{d}f}'.replace(',',' ').replace('.',',')

def pc(v):
    return fmt(100*v,2)+' %'

def asset(name):
    return (BASE/'web'/name).read_text(encoding='utf-8')

def link(path,text):
    return f'<a href="/{e(path)}">{e(text)}</a>'

def inp(key,label,value='',kind='text',attrs=''):
    return f'<label>{e(label)}<input type="{kind}" name="{key}" value="{e(value)}" {attrs}></label>'

def select(key,label,items,selected=''):
    options=items.items() if isinstance(items,dict) else [(i,i) for i in items]
    html=''.join(f'<option value="{e(k)}" {"selected" if k==selected else ""}>{e(v)}</option>' for k,v in options)
    return f'<label>{e(label)}<select name="{key}">{html}</select></label>'

def form(token,action,text,body='',ident='',style='main',file=False):
    extra='enctype="multipart/form-data"' if file else ''
    return (f'<form method="post" action="/{action}" {extra}><input type="hidden" name="token" value="{e(token)}">'
            f'<input type="hidden" name="id" value="{e(ident)}">{body}<button class="{style}">{e(text)}</button></form>')

def table(headers,rows):
    head=''.join(f'<th>{e(c)}</th>' for c in headers)
    body=''.join('<tr>'+''.join(f'<td>{v}</td>' for v in row)+'</tr>' for row in rows)
    if not body:
        return '<p class="empty">Записей нет. Проверьте условия поиска или добавьте данные.</p>'
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'

def sect(title,body):
    return '<section><h2>'+e(title)+'</h2>'+body+'</section>'

def shell(title,body,nav=''):
    return ('<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{e(title)} · Энергомонитор ЦОД</title><style>{asset("style.css")+asset("panel.css")}</style></head><body>{nav}'
        f'<header><div class="wrap"><h1>{e(title)}</h1><div id="source">Энергомонитор ЦОД · учебная система · UTC</div></div></header>'
        f'<main class="wrap panel">{body}</main></body></html>')

def auth(token,register,first):
    title='Регистрация' if register else 'Вход в систему'
    if first:
        note='Первая учётная запись получит роль администратора. Сохраните пароль.'
    else:
        note='Новые учётные записи активирует администратор.' if register else 'Войдите для работы с данными ЦОД.'
    fields=inp('login','Логин',attrs='required minlength=3 maxlength=40 autocomplete=username')
    fields+=inp('password','Пароль от 8 символов','','password','required minlength=8 maxlength=128 autocomplete='+('new-password' if register else 'current-password'))
    alternate=link('login','Уже есть учётная запись') if register else link('register','Зарегистрироваться')
    return shell('Энергомонитор ЦОД',f'<section class="login"><h2>{title}</h2><p>{note}</p>'+
        form(token,'register' if register else 'login','Создать учётную запись' if register else 'Войти',fields)+alternate+'</section>')

def dashboard(db,demo,nav=''):
    obj={'samples':[tuple(x) for x in db.execute('SELECT ts,it,total,cooling,other FROM samples ORDER BY ts')],
         'errors':[tuple(x) for x in db.execute('SELECT line,reason FROM rejects ORDER BY id')],'demo':demo}
    payload=json.dumps(obj,allow_nan=False).replace('<','\\u003c')
    return (asset('index.html').replace('/*STYLE*/',asset('style.css')+asset('panel.css'))
            .replace('/*DATA*/null',payload).replace('/*SCRIPT*/',asset('app.js')).replace('<body>','<body>'+nav))

def track(v,color=''):
    return f'<div class="track {color}"><i style="width:{max(0,min(100,v*100)):.3f}%"></i></div>'

class Panel:
    def __init__(self,s,user,token,q):
        self.s,self.db,self.token,self.q=s,s.db,token,q
        self.admin=user['role']=='admin'
        self.write=user['role']!='audit'
        self.user=user
        self.menu={'energy':'Энергия','runs':'Наборы CSV','catalog':'Каталог','ecology':'Экологичность',
                   'rules':'Правила','audit':'Журнал'}
        if self.admin:
            self.menu.update(backups='Копии',users='Пользователи')
        self.menu['author']='Об авторе'

    def post(self,*a,**kw):
        return form(self.token,*a,**kw)

    def render(self,page,notice):
        current={'edit':'catalog','readings':'runs'}.get(page,page)
        if current not in self.menu:
            raise PermissionError()
        nav='<div class="topbar"><div class="wrap">'+''.join(
            f'<a class="{"on" if k==current else ""}" href="/{k}">{v}</a>' for k,v in self.menu.items())
        nav+=self.post('logout',self.user['login']+' · Выйти')+'</div></div>'
        if page=='energy':
            _,db=self.s.run_db(int(self.q.get('id','1')))
            try:
                return dashboard(db,self.q.get('id','1')=='1',nav)
            finally:
                db.close()
        msg=f'<p role="status" class="notice">{e(notice)}</p>' if notice else ''
        return shell(self.menu[current],msg+getattr(self,page)(),nav)

    def runs(self):
        content='<p>Кнопка «Загрузить CSV» на графике открывает временный просмотр. Здесь можно сохранить отдельный набор. Каждый набор проверяется независимо.</p>'
        if self.write:
            content+=self.post('import-csv','Сохранить набор',inp('file','CSV до 5 МБ','','file','required accept=".csv"'),file=True)
        rows=[]
        for r in self.db.execute('SELECT id,label,created,report FROM runs ORDER BY id DESC'):
            n=str(r['id'])
            m=json.loads(r['report'])['metrics']
            rows.append([n,e(r['label']),e(r['created'][:19]),m['n'],fmt(m['total'],2),link('energy?id='+n,'Графики'),link('readings?id='+n,'Все измерения')])
        return sect('Сохранённые наборы',content+table(['№','Название','Дата UTC','Принято','ЦОД, кВт·ч','',''],rows))

    def readings(self):
        num=int(self.q['id'])
        page=max(1,int(self.q.get('p','1')))
        label,db=self.s.run_db(num)
        try:
            n=db.execute('SELECT count(*) FROM samples').fetchone()[0]
            data=db.execute('SELECT ts,it,total,cooling,other FROM samples ORDER BY ts LIMIT 100 OFFSET ?',((page-1)*100,))
            rows=[[e(x[0])]+[fmt(v,3) for v in x[1:]] for x in data]
        finally:
            db.close()
        urls=[link(f'readings?id={num}&p={i}',i) for i in range(1,(n+99)//100+1)]
        return sect(label+' · измерения в кВт','<div class="actions">'+' '.join(urls)+'</div>'+table(['Начало UTC','ИТ','ЦОД','Охлаждение','Прочие'],rows))

    def fields(self,o):
        f=select('category','Категория',dict((x[0],x[0]) for x in self.db.execute('SELECT category FROM rules ORDER BY rowid')),o.get('category'))
        f+=select('kind','Тип копии',eco.KINDS,o.get('kind'))
        for k,title in [('owner','Владелец'),('dept','Отдел')]:
            f+=inp(k,title,o.get(k,''),attrs='maxlength="90"')
        for k,title in [('created','Создан'),('changed','Изменён'),('accessed','Обращение')]:
            f+=inp(k,title,o.get(k,str(eco.today()) if k!='accessed' else ''),'date','required' if k=='changed' else '')
        return f

    def catalog(self):
        header=''
        if self.write:
            buttons=self.post('seed','Загрузить 12 примеров') if not self.s.get('demo') else ''
            if self.admin:
                buttons+=self.post('scan','Проверить папку incoming',style='')
            upload=inp('file','Файл до 5 МБ','','file','required')+self.fields({})
            header=sect('Инвентаризация','<div class="actions">'+buttons+'</div><details><summary>Добавить файл</summary>'+
                '<p>Проверьте предложенные даты. Если дата обращения неизвестна, оставьте поле пустым.</p>'+self.post('add','Добавить',upload,file=True)+'</details>')
        q=self.q
        filters=[('q','Поиск по имени','text'),('ext','Тип, например csv','text'),('size','От, байт','number'),('until','Обращение до','date')]
        fields=''.join(inp(k,t,q.get(k,''),kind,'style="width:155px"') for k,t,kind in filters)
        flags={'':'Все','duplicate_of':'Дубли','versions':'Версии','dark':'Без обращений','expired':'Срок истёк','fault':'Проверить','archived':'Архив'}
        fields+=select('flag','Статус',flags,q.get('flag'))
        fields+=select('sort','Сортировка',{'id':'По номеру','name':'По имени','changed':'Новые сверху','size':'Сначала крупные','gain':'Потенциал'},q.get('sort'))
        fields='<form>'+fields+'<button>Найти</button>'+link('catalog','Сбросить')+'</form>'
        rows=[]
        sort=q.get('sort','id')
        if sort not in ('id','name','changed','size','gain'):
            raise ValueError('Неизвестный порядок сортировки.')
        data=sorted(eco.objects(self.s),key=lambda o:o[sort].casefold() if sort=='name' else o[sort],reverse=sort in ('size','gain','changed'))
        for o in data:
            if q.get('q','').casefold() not in o['name'].casefold() or o['size']<int(q.get('size') or 0):
                continue
            if q.get('ext') and q['ext'].lower().lstrip('.')!=o['ext'].lstrip('.'):
                continue
            if q.get('until') and (not o['accessed'] or o['accessed']>q['until']):
                continue
            if q.get('flag') and (q['flag'] not in flags or not o[q['flag']]):
                continue
            rows.append([o['id'],link('edit?id='+str(o['id']),o['name']),e(o['category']),e(o['owner']) or '—',fmt(o['size']),e(o['changed']),e(o['accessed']) or '—',
                         '<span class="warn">'+e(' · '.join(o['flags']))+'</span>' if o['flags'] else 'В работе'])
        return header+sect(f'Объекты данных · {len(rows)}',fields+table(['№','Имя','Категория','Владелец','Байт','Изменение','Обращение','Статус'],rows))

    def edit(self):
        o=catalog.get(self.s,int(self.q['id']))
        i=o['id']
        text=f'<p>SHA-256 · <code>{o["sha"]}</code></p><p>Исходный объём — {fmt(o["size"])} байт. Занято — {fmt(o["used"])} байт. '+e(o['action'])+'.</p>'
        text+=table(['Отдел','Владелец','Категория','Вид','Создан','Изменён','Обращение'],[[e(o[k]) or '—' for k in ['dept','owner','category','kind','created','changed','accessed']]])
        if self.write:
            text+=self.post('update','Сохранить изменения',self.fields(o),i)
            text+=self.post('download','Скачать и отметить обращение',ident=i,style='')
        if self.admin and not o['archived']:
            text+=self.post('archive','Перенести в архив',ident=i,style='')
        if self.admin and o['expired'] and o['archived']:
            text+='<p class="warn">Срок хранения истёк. Удаление из каталога необратимо. Исходный файл в папке incoming останется на диске.</p>'
            text+=self.post('remove','Удалить из каталога',inp('confirm',f'Для подтверждения введите {i}',attrs='required'),i,'danger')
        return sect(f'№ {i} · '+o['name'],text+link('catalog','Вернуться в каталог'))

    def ecology(self):
        m=eco.metrics(self.s)
        n=m['n']
        if not n:
            return sect('В каталоге нет объектов',link('catalog','Открыть каталог и добавить файлы'))
        tiles=[('Индекс экологичности',fmt(m['score'],2),'из 100 баллов'),('Объекты',n,f'Пользователей — {m["users"]}'),
               ('Исходный объём',fmt(m['total']),'байт до сжатия'),('В хранилище',fmt(m['used']),'байт полезной нагрузки')]
        html='<div class="tiles">'+''.join(f'<article>{title}<strong>{v}</strong><small>{note}</small></article>' for title,v,note in tiles)+'</div>'
        checks=[('Дубли',m['d'],fmt(m['double'])+' байт'),('Без обращений',m['u'],fmt(m['dark'])+' байт'),
                ('Ошибки карточек',m['q'],'по объектам'),('Срок истёк',m['r'],str(m['expired'])+' из '+str(n))]
        risk=''.join(f'<div class="row"><b>{label}</b><span>{desc} · {pc(v)}</span></div>'+track(v,'gold') for label,v,desc in checks)
        risk+='<p>Индекс = 100 × (1 − 0,35D − 0,30U − 0,20Q − 0,15R). D и U считаются по исходным байтам, Q и R — по объектам.</p>'
        money=table(['Сценарий','Байт','₽','кВт·ч'],[[label,fmt(m[k]),fmt(m[prefix+'cost'],6),fmt(m[prefix+'power'],8)] for label,k,prefix in
            [('Хранение','used',''),('Дубли или простой','risk_used','risk_'),('Потенциал','gain','save_')]])
        money+=f'<p>За {m["months"]} мес. при {fmt(m["price"],4)} ₽ и {fmt(m["energy"],6)} кВт·ч за ГиБ в месяц. Сценарные коэффициенты. Размер служебных файлов и резервных копий системы исключён.</p>'
        money+='<p>У объектов с несколькими признаками учтено одно действие. Потенциал предполагает проверку и разрешение на удаление всех лишних копий.</p>'+link('rules','Настроить параметры')
        html+='<div class="pair">'+sect('Факторы снижения индекса',risk)+sect('Стоимость и энергия хранения',money)+'</div>'
        hist=eco.history(self.s)[-12:]
        scale=max((v['total'] for v in hist),default=1) or 1
        rows=[[e(v['ts'][:19]),e(v['event']),fmt(v['total'])+track(v['total']/scale,'blue'),pc(v['d']),pc(v['u']),pc(v['q']),pc(v['r']),
               fmt(v['score'],2)+track((v['score'] or 0)/100)] for v in hist]
        html+=sect('Динамика по последним операциям',table(['Время UTC','Событие','Объём, байт','D','U','Q','R','Индекс'],rows))
        rows=[[link('edit?id='+str(o['id']),o['name']),e(' · '.join(o['flags'])),e(o['action']),fmt(o['gain']),
               fmt(o['gain']/eco.GIB*m['months']*m['price'],6)] for o in eco.objects(self.s) if o['flags']]
        html+=sect('Рекомендации по объектам',link('report','Скачать отчёт CSV')+table(['Файл','Признаки','Действие','Потенциал, байт','Экономия, ₽'],rows))
        groups=''
        for key,title in [('category','По категориям'),('dept','По подразделениям'),('ext','По типам файлов'),('kind','По видам копий')]:
            body=''.join(f'<div class="row"><b>{e(name)}</b><span>{fmt(val)} байт · {pc(val/m["total"])}</span></div>'+track(val/m['total'],'blue') for name,val in m['groups'][key].items())
            groups+=sect(title,body)
        html+='<div class="pair">'+groups+'</div>'
        text=table(['Метрика','Значение'],[
            ['Объектов в группах версий',m['versions']],['В архиве',m['archived']],['Средний возраст, дней',fmt(m['average'],1)],
            ['Наибольший возраст, дней',m['maxage']],['Доля с пропусками',pc(m['missing']/n)],['Нарушения правил',pc(m['invalid']/n)],
            ['Противоречивые даты',pc(m['contradiction']/n)],['Размер после пробного сжатия / исходный',pc(m['packed']/m['total'])]])
        return html+sect('Актуальность, качество и сжимаемость',text)

    def rules(self):
        vals=[('inactive','Неактивность, дней'),('months','Горизонт, мес.'),('price','₽ / (ГиБ · мес.)'),('energy','кВт·ч / (ГиБ · мес.)')]
        vals+= [('rule'+str(r[0]),r[1]+', дней') for r in self.db.execute('SELECT rowid,category FROM rules')]
        cur={k:self.s.get(k) for k in ('inactive','months','price','energy')}
        cur.update({'rule'+str(r[0]):r[1] for r in self.db.execute('SELECT rowid,days FROM rules')})
        text='<p>Срок отсчитывается от изменения файла. При истечении срока объект сжимается при ближайшей операции или открытии каталога. Удаление подтверждает администратор. Изменение срока не распаковывает архив.</p>'
        text+='<p>Начальные коэффициенты задают учебный сценарий. Укажите свои значения для сравнения вариантов.</p>'
        if self.admin:
            text+=self.post('rules','Применить правила',''.join(inp(k,t,cur[k],'number','min="0" step="any" required') for k,t in vals))
        else:
            text+=table(['Параметр','Значение'],[[t,e(cur[k])] for k,t in vals])
        return sect('Политика хранения и расчётные параметры',text)

    def audit(self):
        items=[[e(x) for x in r] for r in self.db.execute('SELECT ts,actor,event,detail FROM audit ORDER BY id DESC')]
        return sect('Журнал операций',table(['Время UTC','Пользователь','Действие','Сведения'],items))

    def users(self):
        rows=[]
        for r in self.db.execute('SELECT id,login,role,active FROM users ORDER BY id'):
            field=select('role','Роль',ROLES,r['role'])+select('active','Доступ',{'0':'Закрыт','1':'Открыт'},str(r['active']))
            edit='Текущий пользователь' if r['id']==self.user['id'] else self.post('access','Сохранить',field,r['id'])
            rows.append([e(r['login']),ROLES[r['role']],'Активен' if r['active'] else 'Отключён',edit])
        return sect('Управление доступом',table(['Логин','Роль','Состояние','Назначение прав'],rows))

    def backups(self):
        content='<p>Включены SQLite и история показателей. Ключ хранится отдельно. Восстановление создаёт новую папку и проверяет записанную базу. Рабочая база остаётся доступной.</p>'
        content+='<div class="actions">'+self.post('full','Полная копия')+self.post('inc','Инкрементальная копия',style='')+'</div>'
        rows=[]
        for name in backup.names(self.s):
            size=(backup.folders(self.s)/(name+'.bak')).stat().st_size
            rows.append([name,'Полная' if name.endswith('F') else 'Инкрементальная',fmt(size),self.post('check','Проверить',ident=name,style=''),self.post('restore','Восстановить отдельно',ident=name)])
        return sect('Резервное копирование',content+table(['Копия UTC','Тип','Байт на диске','',''],rows))

    def author(self):
        text='<p>Финансовый университет при Правительстве Российской Федерации · ИД23-2 · Инженерия данных</p><h3>Система мониторинга энергопотребления центра обработки данных коммерческого банка</h3><p>При разработке использованы Python и SQL для проверки телеметрии, SQLite и DBM для хранения данных, FastAPI для обработки запросов, JavaScript и SVG для интерактивных графиков.</p>'
        for k,t in [('contact','Контакт для связи'),('started','Начало работы'),('completed','Завершение работы')]:
            text+=f'<p>{t} — {e(self.s.get(k)) or "не указано"}</p>'
        if self.admin:
            fields=inp('contact','Учебная почта или контакт',self.s.get('contact'),attrs='required maxlength=120')
            fields+=inp('started','Начало',self.s.get('started'),'date','required')+inp('completed','Завершение',self.s.get('completed'),'date','required')
            text+='<details><summary>Изменить сведения</summary>'+self.post('author','Сохранить',fields)+'</details>'
        return sect('Бактыбаева Таттыбубу Уларбековна',text)
