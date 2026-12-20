'use strict';
const $=id=>document.getElementById(id);
const fmt=(v,n=2)=>v==null?'—':v.toLocaleString('ru-RU',{minimumFractionDigits:n,maximumFractionDigits:n});
const iso=t=>new Date(t).toISOString().slice(0,10);
const day=s=>s.split('-').reverse().join('.');
const clock=i=>i===96?'24:00':String(Math.floor(i/4)).padStart(2,'0')+':'+String(i%4*15).padStart(2,'0');
const DAY=86400000, STEP=900000;
const names=['ИТ','Охлаждение','Прочие'], colors=['#225879','#35ab98','#c3a35b'];
const tabs=['overview','events','eco','log'];
let source, daily, selection, threshold=1.65, tab='overview', mode='all', exportsById=[];
function stats(list){
 const sum=k=>list.reduce((v,x)=>v+x[k],0);
 const n=sum('n'),it=sum('it'),total=sum('total');
 return {n,it,total,cool:sum('cool'),other:sum('other'),hits:sum('hits'),pue:it?total/it:null,
 peak:list.reduce((m,x)=>Math.max(m,x.peak),0)};
}
function aggregate(rows){
 if(!rows.length)return [];
 const first=Date.parse(rows[0][0].slice(0,10)),last=Date.parse(rows.at(-1)[0].slice(0,10));
 if((last-first)/DAY>3659)throw Error('Выберите файл с периодом до 3660 суток.');
 const days=Array.from({length:1+(last-first)/DAY},(_,i)=>({date:iso(first+i*DAY),slots:Array(96).fill(null)}));
 for(const [ts,it,total,cool,other] of rows){
  const idx=(Date.parse(ts)-first)/STEP;
  days[Math.floor(idx/96)].slots[idx%96]={it:it/4,total:total/4,cool:cool/4,other:other/4,peak:total,pue:total/it,hits:Number(total/it>threshold),n:1};
 }
 return days.map(d=>({...d,...stats(d.slots.filter(Boolean))}));
}
function setSource(data,label){
 const days=aggregate(data.samples);
 source=data;daily=days;
 $('source').textContent=label+' · '+data.samples.length+' измерений · UTC';
 $('original').hidden=data===initial;
 for(const id of ['from','to']){
  $(id).min=days[0]?.date||'';$(id).max=days.at(-1)?.date||'';
 }
 tab=days.length?'overview':'log';preset('all');
}
function preset(k){
 mode=k;
 let first=daily[0],last=daily.at(-1);
 const gap=daily.find(d=>d.n<96),peak=daily.reduce((a,d)=>d.hits>(a?.hits||0)?d:a,null);
 $('gap').disabled=!gap;$('peak').disabled=!peak;
 if(k==='gap'&&gap)first=last=gap;
 else if(k==='peak'&&peak)first=last=peak;
 else mode='all';
 $('from').value=first?.date||'';$('to').value=last?.date||'';
 if(tab==='log'&&daily.length)tab='overview';
 draw();
}
function intervals(d){
 return d.slots.map((s,i)=>[d.date,clock(i),clock(i+1),s?.peak??'',s?s.it*4:'',s?.pue??'',!s?'Пропуск':s.hits?'Сигнал':'Норма']);
}
function table(title,head,rows,raw=rows,filename='report'){
 const id=exportsById.push([filename,head,raw])-1;
 return '<section><div class="flex spread"><h2>'+title+'</h2><button data-export="'+id+'">Скачать CSV</button></div><div class="scroll"><table><thead><tr>'+head.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div></section>';
}
function download(id){
 const [name,head,rows]=exportsById[id];
 const csv=[head,...rows].map(row=>row.map(x=>'"'+String(x).replaceAll('"','""')+'"').join(',')).join('\r\n');
 const link=document.createElement('a');
 link.href=URL.createObjectURL(new Blob(['\ufeff',csv],{type:'text/csv;charset=utf-8'}));
 link.download=name+'_'+$('from').value+'_'+$('to').value+'.csv';link.click();
 setTimeout(()=>URL.revokeObjectURL(link.href),1000);
}
function chart(points,pue,single){
 const w=920,h=206,dx=w/points.length;
 const top=points.reduce((m,p)=>Math.max(m,p?.[pue?'pue':'total']||0),pue?threshold:0);
 const low=pue?Math.max(0,points.reduce((m,p)=>p?.pue?Math.min(m,p.pue):m,threshold)-.08):0;
 const high=top+(top-low)*.12||1,y=v=>h-h*(v-low)/(high-low);
 let svg='<svg viewBox="0 0 1000 260" role="img" aria-label="'+(pue?'Динамика PUE':'Потребление энергии')+'"><g transform="translate(63 16)">';
 for(let i=0;i<=4;i++){
  const v=low+(high-low)*i/4;
  svg+='<path d="M0 '+y(v)+'h920" stroke="#dae5eb"/><text x="-8" y="'+(y(v)+4)+'" text-anchor="end">'+fmt(v,pue?2:top<100?1:0)+'</text>';
 }
 let prev=null;
 points.forEach((p,i)=>{
  const x=dx*(i+.5),label=single?clock(i):day(p.date),bw=Math.min(85,dx*.82);
  if(i%Math.ceil(points.length/8)===0)svg+='<text x="'+x+'" y="228" text-anchor="middle">'+label.slice(0,5)+'</text>';
  if(!p?.n){svg+='<rect x="'+(x-dx/2)+'" width="'+dx+'" height="206" fill="#ffe7bc"><title>'+label+' · Пропуск</title></rect>';prev=null;return}
  if(pue){
   const yy=y(p.pue),color=p.pue>threshold?'#c53c38':'#137c78';
   if(prev)svg+='<path stroke="#258782" stroke-width="2.4" d="M'+prev+' L'+x+' '+yy+'"/>';
   svg+='<circle cx="'+x+'" cy="'+yy+'" r="'+(p.pue>threshold?4:2.7)+'" fill="'+color+'"><title>'+label+' · PUE '+fmt(p.pue,4)+'</title></circle>';prev=x+' '+yy;
  }else{
   let base=0;
   [p.it,p.cool,p.other].forEach((v,j)=>{
    svg+='<rect x="'+(x-bw/2)+'" y="'+y(base+v)+'" width="'+bw+'" height="'+(y(base)-y(base+v))+'" fill="'+colors[j]+'"><title>'+label+' · '+names[j]+' '+fmt(v)+' кВт·ч</title></rect>';base+=v;
   });
   if(p.hits)svg+='<circle cx="'+x+'" cy="'+(y(base)-6)+'" r="3.5" fill="#c53c38"/>';
  }
 });
 if(pue)svg+='<path d="M0 '+y(threshold)+'h920" stroke="#c53c38" stroke-dasharray="6 5" stroke-width="1.5"/>';
 return '<div class="scroll">'+svg+'</g></svg></div>';
}
function details(days){
 const rows=days.flatMap(intervals).filter(x=>x[6]!=='Норма');
 if(!rows.length)return '<section>В выбранном периоде нет превышений и пропусков.</section>';
 const display=rows.map(([d,a,b,t,it,p,s])=>[day(d),a,b,t?fmt(t,3):'—',it?fmt(it,3):'—',p?fmt(p,4):'—','<b class="'+(p?'red':'amber')+'">'+s+'</b>']);
 return table('Сигналы и пропуски · '+rows.length,['Дата','Начало UTC','Конец UTC','ЦОД, кВт','ИТ, кВт','PUE','Статус'],display,rows,'events');
}
function breakdown(s){
 const values=[s.it,s.cool,s.other];
 return '<section><h2>Структура расхода</h2><div class="meter">'+values.map((v,i)=>'<div style="background:'+colors[i]+';width:'+100*v/s.total+'%"></div>').join('')+'</div>'+values.map((v,i)=>'<div class="stat flex"><span>'+names[i]+'</span><b>'+fmt(v/s.total*100)+' %</b></div><p>'+fmt(v)+' кВт·ч</p>').join('')+'</section>';
}
function overview(days,s){
 const one=days.length===1,d=days[0],pts=one?d.slots:days;
 const prev=daily[daily.indexOf(d)-1];
 const delta=one&&prev?.n===96&&d.n===96?d.total-prev.total:null;
 const comparison=delta==null?'': '<p>К предыдущим суткам ('+day(prev.date)+') '+(delta>0?'+':'')+fmt(delta)+' кВт·ч, '+fmt(delta/prev.total*100)+' %.</p>';
 const banner=one&&d.hits?'<section class="accent"><h2>'+day(d.date)+' · '+d.hits+' превышений за '+fmt(d.hits/4)+' ч суммарно</h2><p>Максимальная средняя мощность за 15 минут — '+fmt(d.peak,3)+' кВт.</p>'+(source.demo&&d.date==='2026-11-15'?'<p>В модели с 10:00 до 12:00 UTC охлаждение потребляло дополнительно 40 кВт. За два часа это 80 кВт·ч сверх базового сценария.</p>':'')+'</section>':'';
 const line='<section><div class="flex spread"><h2>PUE '+(one?'по 15 минутам':'по суткам')+'</h2><span class="red">Порог '+fmt(threshold,3)+'</span></div>'+chart(pts,true,one)+'<p>'+(one?'Красные точки отмечают превышения. Пропуски выделены светло-оранжевым.':'Сигналы считаются по 15 минутам. Нажмите дату в таблице, чтобы увидеть короткие превышения.')+'</p></section>';
 const bars='<div class="split"><section><h2>Энергия '+(one?'по 15 минутам':'по суткам')+', кВт·ч</h2><div class="flex legend">'+names.map((n,i)=>'<span><i style="background:'+colors[i]+'"></i>'+n+'</span>').join('')+'<span class="red">● Есть сигнал</span></div>'+chart(pts,false,one)+comparison+'</section>'+breakdown(s)+'</div>';
 const dailyRows=days.map(x=>[x.date,x.n,x.n?x.it:'',x.n?x.total:'',x.n?x.cool:'',x.n?x.other:'',x.n?x.peak:'',x.pue??'',x.hits,threshold]);
 const dailyTable=table('Суточные показатели',['Дата','Из 96','ИТ, кВт·ч','ЦОД, кВт·ч','Охлаждение, кВт·ч','Прочие, кВт·ч','Пик, кВт','PUE','Сигналы','Порог'],days.map(x=>['<button data-day="'+x.date+'">'+day(x.date)+'</button>',x.n<96?'<b class="amber">'+x.n+'</b>':x.n,...[x.it,x.total,x.cool,x.other].map(v=>x.n?fmt(v):'—'),x.n?fmt(x.peak,3):'—',fmt(x.pue,4),x.hits?'<b class="red">'+x.hits+'</b>':0,threshold]),dailyRows,'daily');
 return banner+(one?line+details(days)+bars:bars+line)+dailyTable;
}
function ecology(days,s){
 const groups=days.filter(d=>d.n).length;
 return '<div class="split"><section><h2>Детализация отчёта</h2><strong>'+s.n+' интервалов → '+groups+' суточных записей</strong><p>Для итогов за период достаточно на '+fmt(100*(1-groups/s.n))+' % меньше строк. В этой версии исходные интервалы также загружаются в браузер для разбора сигналов.</p><p>Сравнение числа строк не измеряет экономию электроэнергии компьютера.</p></section>'+breakdown(s)+'</div><section><h2>Энергия вспомогательных систем</h2><strong>'+fmt(s.total-s.it)+' кВт·ч</strong><p>Разность общего расхода и расхода ИТ за интервалы с показаниями. На каждый кВт·ч ИТ приходится '+fmt(s.pue-1,4)+' кВт·ч вспомогательной энергии.</p></section>';
}
function draw(){
 const a=$('from').value,b=$('to').value;
 selection=daily.filter(d=>d.date>=a&&d.date<=b);
 const s=stats(selection),expected=selection.length*96;
 exportsById=[];
 for(const k of ['all','gap','peak',...tabs])$(k).setAttribute('aria-pressed',String(k===mode||k===tab));
 $('cards').innerHTML=[['Энергия ЦОД',s.n?fmt(s.total):'—','кВт·ч'],['Энергия ИТ',s.n?fmt(s.it):'—','кВт·ч'],['PUE',fmt(s.pue,4),'отношение энергий'],['Сигналы',s.hits,'интервалов выше порога']].map(([t,v,u])=>'<article><small>'+t+'</small><strong>'+v+'</strong><small>'+u+'</small></article>').join('');
 $('info').textContent=expected?'Полнота '+fmt(100*s.n/expected)+' % · '+s.n+' из '+expected+' интервалов · Пропущено '+(expected-s.n)+' · '+day(selection[0].date)+' — '+day(selection.at(-1).date):'Нет данных за этот период. Проверьте даты.';
 let html='';
 if(tab==='log'){
  const reasons={invalid:'Некорректная строка',duplicate:'Повтор',conflict:'Конфликт значений'};
  const rows=source.errors.map(([i,r])=>[i,reasons[r]]);
  html='<section><h2>Весь импорт</h2><p>Принято '+source.samples.length+' · Отклонено '+rows.length+'. При совпадении времени сохраняется первая корректная запись.</p></section>'+(rows.length?table('Отклонённые записи',['Строка CSV','Причина'],rows,rows,'rejects'):'');
 }else if(!expected)html='';
 else if(tab==='events'||!s.n)html=details(selection);
 else html=tab==='eco'?ecology(selection,s):overview(selection,s);
 $('view').innerHTML=html;
}
function csvImport(text){
 const lines=text.replace(/^\uFEFF/,'').split(/\r?\n/);
 const fields=line=>line.split(',').map(x=>x.trim().replace(/^"(.*)"$/,'$1'));
 const header=fields(lines[0]),keys=['ts','it_kw','total_kw','cooling_kw','other_kw'].map(k=>header.indexOf(k));
 if(keys.includes(-1))throw Error('Нужны столбцы ts,it_kw,total_kw,cooling_kw,other_kw и разделитель запятая.');
 const seen=new Map(),errors=[];
 lines.slice(1).forEach((line,i)=>{
  if(!line.trim())return;
  const parts=fields(line),[ts,...raw]=keys.map(j=>parts[j]||'');
  const t=Date.parse(ts),values=raw.map(Number),[it,total,cool,other]=values;
  const validTime=/^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.0+)?)?(Z|[+-]\d\d:\d\d)$/.test(ts)&&Number.isFinite(t)&&t%STEP===0&&iso(Date.parse(ts.slice(0,10)))===ts.slice(0,10)&&Number(ts.slice(11,13))<24;
  if(!validTime||raw.some(v=>!v)||!values.every(Number.isFinite)||it<1e-12||total<it||Math.max(...values)>1e12||Math.min(cool,other)<0||Math.abs(total-it-cool-other)>.01){
   errors.push([i+2,'invalid']);return;
  }
  if(seen.has(t)){errors.push([i+2,seen.get(t).every((v,j)=>v===values[j])?'duplicate':'conflict']);return}
  seen.set(t,values);
 });
 const samples=[...seen].sort((a,b)=>a[0]-b[0]).map(([t,v])=>[new Date(t).toISOString(),...v]);
 return {samples,errors,demo:false};
}
for(const k of tabs)$(k).onclick=()=>{tab=k;draw()};
for(const k of ['all','gap','peak'])$(k).onclick=()=>{tab='overview';preset(k)};
$('from').onchange=$('to').onchange=()=>{mode='custom';draw()};
$('limit').onchange=()=>{
 const v=Number($('limit').value);
 if(!Number.isFinite(v)||v<1||v>100){$('limit').value=threshold;alert('Задайте порог от 1 до 100.');return}
 threshold=v;daily=aggregate(source.samples);
 $('peak').disabled=!daily.some(d=>d.hits);
 if(mode==='peak')preset('peak');else draw();
};
$('view').onclick=e=>{
 const {day,export:id}=e.target.dataset;
 if(day){mode='custom';$('from').value=$('to').value=day;draw();window.scrollTo(0,0)}
 if(id!==undefined)download(id);
};
$('print').onclick=()=>window.print();
$('upload').onclick=()=>$('file').click();
$('file').onchange=async e=>{
 const file=e.target.files[0];if(!file)return;
 try{
  if(file.size>5000000)throw Error('Для файлов больше 5 МБ используйте main.py --csv.');
  const data=csvImport(await file.text());
  setSource(data,file.name+' · просмотр в браузере');
  $('msg').hidden=true;
 }catch(err){$('msg').hidden=false;$('msg').textContent=err.message}
 e.target.value='';
};
$('original').onclick=()=>{$('msg').hidden=true;setSource(initial,initial.demo?'Учебная модель':'Исходный CSV')};
if(initial)$('original').onclick();
