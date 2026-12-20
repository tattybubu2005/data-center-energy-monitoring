"""Учебный мониторинг ЦОД. Расчётный модуль на стандартной библиотеке Python."""
import csv, sqlite3, math, json, random, argparse, hashlib, statistics
import io, sys
from pathlib import Path
from datetime import datetime, timedelta, timezone
BASE = Path(__file__).resolve().parent
START = datetime(2026, 11, 1, tzinfo=timezone.utc)
N = 30 * 96
STEP = 0.25
LIMIT = 1.65


def generate(path):
    """Создать ноябрьский ряд с известными пропусками и перегрузкой охлаждения."""
    rng = random.Random(23)
    rows = []
    for i in range(N):
        h = i % 96 / 4
        it = round(95 + 15 * math.sin(2 * math.pi * (h - 8) / 24) + rng.uniform(-2, 2), 3)
        cooling = round(30 + 8 * math.sin(2 * math.pi * (h - 10) / 24) + rng.uniform(-1, 1) + (40 if 14 * 96 + 40 <= i < 14 * 96 + 48 else 0), 3)
        total = round(it + cooling + 8, 3)
        ts = (START + timedelta(minutes=15 * i)).isoformat()
        if i in (120, 121, 122, 123):
            continue
        rows.append([ts, it, total, cooling, 8])
    rows.extend([rows[10], [rows[20][0], 99, 150, 42, 9], [rows[30][0], 'NaN', 150, 42, 9], ['bad', 100, 150, 42, 8], [(START - timedelta(minutes=15)).isoformat(), 100, 90, 30, 8]])
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['ts', 'it_kw', 'total_kw', 'cooling_kw', 'other_kw'])
        w.writerows(rows)


def init(db):
    """Создать таблицы для импорта, измерений, ошибок и суточных сводок."""
    db.executescript('PRAGMA foreign_keys=ON;\n    CREATE TABLE IF NOT EXISTS imports(id INTEGER PRIMARY KEY,sha TEXT NOT NULL UNIQUE);\n    CREATE TABLE IF NOT EXISTS samples(ts TEXT PRIMARY KEY,it REAL NOT NULL CHECK(it>0),\n        total REAL NOT NULL CHECK(total>=it),cooling REAL NOT NULL CHECK(cooling>=0),\n        other REAL NOT NULL CHECK(other>=0),import_id INTEGER NOT NULL REFERENCES imports(id));\n    CREATE TABLE IF NOT EXISTS rejects(id INTEGER PRIMARY KEY,import_id INTEGER NOT NULL REFERENCES imports(id),line INTEGER,reason TEXT);\n    CREATE TABLE IF NOT EXISTS daily(day TEXT PRIMARY KEY,n INTEGER,it_kwh REAL,total_kwh REAL,cooling_kwh REAL,peak_kw REAL,alerts INTEGER);\n    ')


def ingest(db, path):
    """Проверить входной файл и сохранить первую корректную запись каждого интервала."""
    return ingest_bytes(db, path.read_bytes())


def ingest_bytes(db, data):
    sha = hashlib.sha256(data).hexdigest()
    if db.execute('SELECT id FROM imports WHERE sha=?', (sha,)).fetchone():
        return {'repeat_file': 1}
    counts = dict(accepted=0, duplicate=0, conflict=0, invalid=0)
    with db, io.StringIO(data.decode('utf-8-sig'), newline='') as f:
        ident = db.execute('INSERT INTO imports(sha) VALUES (?)', (sha,)).lastrowid
        reader = csv.DictReader(f, strict=True)
        required = {'ts', 'it_kw', 'total_kw', 'cooling_kw', 'other_kw'}
        if not required.issubset(reader.fieldnames or []) or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError('Проверьте имена столбцов и разделитель CSV (запятая)')
        for line, r in enumerate(reader, 2):
            reason = None
            try:
                if None in r or not r.get('ts'):
                    raise ValueError()
                dt = datetime.fromisoformat(r['ts'].replace('Z', '+00:00'))
                if dt.tzinfo is None:
                    raise ValueError()
                dt = dt.astimezone(timezone.utc)
                if dt.minute % 15 or dt.second or dt.microsecond:
                    raise ValueError()
                ts = dt.isoformat()
                it, total, cool, other = (float(r[k]) for k in ('it_kw', 'total_kw', 'cooling_kw', 'other_kw'))
                if not all((math.isfinite(x) for x in (it, total, cool, other))) or max(it, total, cool, other) > 1e12 or it < 1e-12 or total < it or (min(cool, other) < 0) or (abs(total - it - cool - other) > 0.01):
                    raise ValueError()
                old = db.execute('SELECT it,total,cooling,other FROM samples WHERE ts=?', (ts,)).fetchone()
                if old:
                    reason = 'duplicate' if tuple(old) == (it, total, cool, other) else 'conflict'
                else:
                    db.execute('INSERT INTO samples VALUES (?,?,?,?,?,?)', (ts, it, total, cool, other, ident))
                    counts['accepted'] += 1
            except (ValueError, KeyError, TypeError, OverflowError):
                reason = 'invalid'
            if reason:
                counts[reason] += 1
                db.execute('INSERT INTO rejects(import_id,line,reason) VALUES (?,?,?)', (ident, line, reason))
        if not counts["accepted"]:
            raise ValueError("Нет новых корректных измерений. Проверьте время и баланс мощностей.")
    return counts


def summarize(db):
    """Пересчитать суточные итоги по границам UTC."""
    with db:
        db.execute('DELETE FROM daily')
        db.execute('INSERT INTO daily SELECT substr(ts,1,10),count(*),sum(it)*.25,sum(total)*.25,\n                   sum(cooling)*.25,max(total),sum(CASE WHEN total/it>1.65 THEN 1 ELSE 0 END)\n                   FROM samples GROUP BY substr(ts,1,10)')
    return db.execute('SELECT * FROM daily ORDER BY day').fetchall()


def metrics(rows):
    """Вычислить PUE из сумм энергий за весь период."""
    n = sum((x[1] for x in rows))
    it = sum((x[2] for x in rows))
    total = sum((x[3] for x in rows))
    return dict(n=n, it=it, total=total, pue=total / it if it else None, cooling=sum((x[4] for x in rows)), peak=max((x[5] for x in rows), default=0), alerts=sum((x[6] for x in rows)))


def main(argv=None):
    """Выполнить импорт, сверку агрегатов и экспорт результатов."""
    p = argparse.ArgumentParser()
    p.add_argument('--csv', type=Path)
    p.add_argument('--out', type=Path, default=BASE / 'results')
    args = p.parse_args(argv)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    path = args.csv or out / 'telemetry.csv'
    if not args.csv:
        generate(path)
    db = sqlite3.connect(out / 'monitor.sqlite')
    init(db)
    counts = ingest(db, path)
    repeat = ingest(db, path)
    rows = summarize(db)
    m = metrics(rows)
    raw = db.execute('SELECT count(*),sum(it)*.25,sum(total)*.25,max(total),sum(total/it>1.65) FROM samples').fetchone()
    checks = {'idempotent': repeat == {'repeat_file': 1}, 'sum_total': math.isclose(raw[2] or 0, m['total'], abs_tol=1e-07), 'sum_it': math.isclose(raw[1] or 0, m['it'], abs_tol=1e-07), 'peak': (raw[3] or 0) == m['peak'], 'alerts': (raw[4] or 0) == m['alerts']}
    if not args.csv and counts.get('accepted') is not None:
        checks.update({'accepted': counts['accepted'] == N - 4, 'rejects': counts == dict(accepted=N - 4, duplicate=1, conflict=1, invalid=3), 'gap': rows[1][1] == 92, 'event': rows[14][6] >= 8})
    if not all(checks.values()):
        raise RuntimeError(checks)
    with open(out / 'daily.csv', 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['day', 'n', 'it_kwh', 'total_kwh', 'cooling_kwh', 'peak_kw', 'alerts'])
        w.writerows(rows)

    result = {'import': counts, 'checks': checks, 'metrics': m, 'days': rows, 'mean_daily_pue': statistics.mean((x[3] / x[2] for x in rows)) if rows else None, 'expected': ((datetime.fromisoformat(rows[-1][0]) - datetime.fromisoformat(rows[0][0])).days + 1) * 96 if rows else 0}
    (out / 'results.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    db.close()
    print(json.dumps({k: v for k, v in result.items() if k != 'days'}, indent=2))
if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, sqlite3.Error, csv.Error) as error:
        print("Ошибка обработки CSV. Проверьте файл и права доступа.", error, file=sys.stderr)
        sys.exit(1)
