"""Проверки HTTP-интерфейса внутри временной папки. Рабочая база не меняется."""
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from app import create_app
import backup
import ecology
from storage import BASE,Store

class AppTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        p=Path(self.tmp.name)
        self.store=Store(p/'state',p/'private.key')
        self.app=create_app(self.store)
        self.c=TestClient(self.app)
        self.assertEqual(self.identify(self.c,'admin','register').status_code,200)

    def tearDown(self):
        self.c.close()
        self.store.db.close()
        self.tmp.cleanup()

    def identify(self,client,login,action):
        client.get('/'+action)
        return client.post('/'+action,data=dict(login=login,password='LocalTest_17',token=client.cookies['guest']))

    def send(self,path,client=None,files=None,**fields):
        c=client or self.c
        token=self.store.sessions[c.cookies['session']]['token']
        return c.post('/'+path,data={'token':token,**fields},files=files)

    def test_views_and_session(self):
        for page in ('energy','catalog','ecology','rules','backups','users','audit','author','runs','readings?id=1'):
            self.assertEqual(self.c.get('/'+page).status_code,200,page)
        self.assertEqual(self.c.get('/unknown').status_code,404)
        self.assertEqual(self.c.post('/seed',data={'token':'wrong'}).status_code,403)
        self.send('logout')
        for page in ('energy','catalog','users','report'):
            self.assertEqual(self.c.get('/'+page).url.path,'/login')
        self.assertNotIn(b'LocalTest_17',self.store.file.read_bytes())

    def test_roles(self):
        with TestClient(self.app) as c:
            self.identify(c,'reader','register')
            self.assertEqual(self.identify(c,'reader','login').status_code,403)
            self.send('access',id=2,role='audit',active=1)
            self.assertEqual(self.identify(c,'reader','login').status_code,200)
            self.assertEqual(c.get('/users').status_code,403)
            self.assertEqual(self.send('seed',c).status_code,403)
            self.assertEqual(c.get('/report').status_code,200)
            self.send('access',id=2,role='operator',active=1)
            self.assertEqual(c.get('/catalog').url.path,'/login')
            self.identify(c,'reader','login')
            self.assertEqual(self.send('seed',c).status_code,200)
            self.assertEqual(self.send('full',c).status_code,403)
            self.assertEqual(self.send('remove',c,id=5,confirm=5).status_code,403)

    def test_catalog_and_restore(self):
        s=self.store
        self.assertEqual(self.send('seed').status_code,200)
        m=ecology.metrics(s)
        self.assertEqual((m['n'],m['total'],m['double'],m['dark'],m['risk'],m['archived']),(12,2457600,753664,868352,1359872,2))
        self.assertAlmostEqual(m['score'],74.5)
        self.assertEqual(self.send('full').status_code,200)
        full=backup.names(s)[0]
        obj=ecology.objects(s)[10]
        fields={k:obj[k] for k in ('id','category','kind','dept','changed','created')}
        self.assertEqual(self.send('update',owner='Лев',accessed=str(ecology.today()),**fields).status_code,200)
        self.assertAlmostEqual(ecology.metrics(s)['score'],76.16666666666667)
        self.assertEqual(self.send('inc').status_code,200)
        inc=backup.names(s)[0]
        self.assertLess(len(backup.read(s,inc)['blocks']),len(backup.read(s,full)['blocks']))
        self.assertIn('снимков — 2',self.send('restore',id=inc).text)
        self.assertIn('снимков — 1',self.send('check',id=full).text)
        copy=Store(next((s.root/'restored').iterdir()),s.key)
        try:
            self.assertEqual(ecology.objects(copy)[10]['owner'],'Лев')
        finally:
            copy.db.close()
        self.assertEqual(self.send('remove',id=5,confirm='').status_code,400)
        self.assertEqual(self.send('remove',id=2,confirm=2).status_code,400)
        self.assertEqual(self.send('remove',id=5,confirm=5).status_code,200)
        self.assertEqual(ecology.metrics(s)['n'],11)
        self.assertEqual(self.send('seed').status_code,400)
        self.assertEqual(self.c.get('/catalog?flag=duplicate_of&ext=csv&sort=size').status_code,200)

    def test_damaged_backup(self):
        self.assertEqual(self.send('inc').status_code,400)
        self.send('full')
        name=backup.names(self.store)[0]
        path=backup.folders(self.store)/(name+'.bak')
        path.write_bytes(path.read_bytes()[:-5])
        self.assertEqual(self.send('restore',id=name).status_code,409)
        self.assertEqual(self.c.get('/energy').status_code,200)

    def test_upload_and_scan(self):
        s=self.store
        value=b'power,timestamp\n'
        meta=dict(category='Отчёты',kind='Оригинал',changed=str(ecology.today()),dept='Инженеры',owner='<Иван>')
        r=self.send('add',files={'file':('load.txt',value)},**meta)
        self.assertIn('&lt;Иван&gt;',r.text)
        self.assertEqual(self.send('archive',id=1).status_code,200)
        self.assertEqual(self.send('download',id=1).content,value)
        folder=Path(self.tmp.name)/'incoming'
        folder.mkdir()
        (folder/'second.txt').write_bytes(value)
        self.assertEqual(self.send('scan').status_code,200)
        self.assertEqual(self.send('scan').status_code,400)
        self.assertAlmostEqual(ecology.metrics(s)['d'],0.5)

    def test_runs(self):
        self.assertEqual(self.send('import-csv',files={'file':('bad.csv',b'x,y')}).status_code,400)
        data=(BASE/'example'/'telemetry.csv').read_bytes()
        self.assertEqual(self.send('import-csv',files={'file':('test.csv',data)}).status_code,200)
        self.assertIn('test.csv',self.c.get('/runs').text)
        self.assertIn('"demo": false',self.c.get('/energy?id=2').text)
        self.assertEqual(self.c.get('/energy?id=3').status_code,400)

    def test_rule_change(self):
        self.send('seed')
        rules=dict(rule1=365,rule2=180,rule3=730,months=12,price=2,energy='0.04')
        self.assertEqual(self.send('rules',inactive=180,**rules).status_code,200)
        self.assertAlmostEqual(ecology.metrics(self.store)['u'],256/2400)
        self.assertEqual(self.send('rules',inactive=0,**rules).status_code,400)
        self.assertEqual(self.store.get('inactive'),180)

if __name__=='__main__':
    unittest.main(verbosity=2)
