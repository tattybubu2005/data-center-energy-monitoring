"""Повторить опыт из главы 2, не затрагивая рабочую папку state."""
from tempfile import TemporaryDirectory
from pathlib import Path
import json
from storage import Store
import ecology as eco
import backup
import catalog

def run(folder):
    s=Store(folder/'state',folder/'private.key')
    try:
        eco.seed(s)
        eco.archive_due(s,'Опыт')
        s.save()
        eco.snapshot(s,'Каталог')
        def collect():
            m=eco.metrics(s)
            return {k:m[k] for k in ('n','total','used','d','u','q','r','score','risk','risk_used','gain','cost','power','save_cost','save_power')}
        before=collect()
        full=backup.create(s)
        target=next(o for o in eco.objects(s) if o['name']=='legacy.log')
        catalog.update(s,dict(target,owner='Лев',accessed=eco.today().isoformat()))
        s.save()
        eco.snapshot(s,'Исправление')
        after=collect()
        inc=backup.create(s,True)
        restored=backup.check(s,inc,True)
        s.set('inactive',180)
        alternative=collect()
        s.set('inactive',90)
        catalog.remove(s,5,'5')
        deletion=collect()
        return dict(before=before,after=after,threshold180=alternative,without_duplicate=deletion,
                    full_blocks=len(backup.read(s,full)['blocks']),delta_blocks=len(backup.read(s,inc)['blocks']),restore=restored)
    finally:
        s.db.close()

if __name__=='__main__':
    with TemporaryDirectory() as path:
        print(json.dumps(run(Path(path)),ensure_ascii=False,indent=2))
