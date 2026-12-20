// Дополнительная проверка расчётов отчёта через Node.js без браузера.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const html=require('child_process').execFileSync(process.env.PYTHON||'python',['-c',
 "from storage import connection,telemetry,BASE; from views import dashboard; print(dashboard(connection(telemetry((BASE/'example'/'telemetry.csv').read_bytes())[0]),True))"],
 {cwd:__dirname,encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'}});
const csv=fs.readFileSync(__dirname+'/example/telemetry.csv','utf8');
const elements={};
const get=id=>elements[id]??={setAttribute(k,v){this[k]=v}};
const ctx=vm.createContext({document:{getElementById:get},csv});
vm.runInContext(html.split('<script>')[1].split('</script>')[0],ctx);
const run=s=>vm.runInContext(s,ctx);
assert(get('info').textContent.includes('99,86'));
assert(get('cards').innerHTML.includes('1,4013'));
get('peak').onclick();
assert.equal(get('from').value,'2026-11-15');
assert(get('view').innerHTML.includes('80 кВт·ч'));
assert.equal(run('exportsById.find(x=>x[0]==="events")[2].length'),8);
assert.equal(run('exportsById.find(x=>x[0]==="events")[2][0][1]'),'10:00');
assert.equal(run('exportsById.find(x=>x[0]==="events")[2][7][2]'),'12:00');
get('gap').onclick();
assert.equal(run('exportsById.find(x=>x[0]==="events")[2].length'),4);
assert.equal(run('exportsById.find(x=>x[0]==="events")[2][0][1]'),'06:00');
assert.equal(run('exportsById.find(x=>x[0]==="events")[2][3][2]'),'07:00');
get('limit').value='2';get('limit').onchange();assert(get('peak').disabled);
get('limit').value='1.65';get('limit').onchange();assert(!get('peak').disabled);
run("setSource(csvImport(csv),'CSV')");
assert.equal(run('source.errors.length'),5);
assert.equal(run('source.samples.length'),2876);
assert.equal(run('stats(daily).hits'),8);
assert(Math.abs(run('stats(daily).total')-95716.34625)<1e-6);
get('eco').onclick();assert(get('view').innerHTML.includes('98,96'));
get('log').onclick();assert.equal(run('exportsById[0][2].length'),5);
get('events').onclick();assert.equal(run('exportsById[0][2].length'),12);
console.log('Dashboard checks passed');
