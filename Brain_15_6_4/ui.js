'use strict';
const $=id=>document.getElementById(id);
let state=null,tab='multi',first=true,toastTimer,chatPending=false;
const fmt=(n,d=0)=>Number(n).toLocaleString('uk-UA',{maximumFractionDigits:d,minimumFractionDigits:d});
const pct=n=>Number.isFinite(n)?fmt(n*100,1)+'%':'—';
const signed=n=>Number.isFinite(n)?(n>=0?'+':'')+pct(n):'—';
const clock=t=>t?new Date(t).toLocaleTimeString('uk-UA',{hour:'2-digit',minute:'2-digit',second:'2-digit'}):'—';
const date=t=>t?new Date(t).toLocaleString('uk-UA',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}):'—';
const set=(id,v)=>{const el=$(id);if(el)el.textContent=v};
const safeLink=url=>{try{const u=new URL(url);return ['http:','https:'].includes(u.protocol)?u.href:null}catch{return null}};
function toast(msg,error=false){const t=$('toast');t.hidden=false;t.textContent=msg;t.classList.toggle('error',error);clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.hidden=true,5500)}
async function api(path,body){let r=await fetch(path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});let j=await r.json();if(!r.ok)throw Error(j.error||'Запит не вдався');return j}
async function config(x){await api('/api/settings',x);await refresh();toast('Налаштування збережено')}
function chart(id,series,{currency=false}={}){
 const canvas=$(id);if(!canvas||!canvas.offsetWidth)return;
 const rect=canvas.getBoundingClientRect(),w=rect.width,h=rect.height,dpr=devicePixelRatio||1;canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);const c=canvas.getContext('2d');c.scale(dpr,dpr);
 const all=series.flatMap(s=>s.values).filter(Number.isFinite);const left=id==='curve6'?88:58,right=12,top=12,bottom=19;const pw=Math.max(1,w-left-right),ph=h-top-bottom;
 c.font='10px system-ui';c.fillStyle='#8495ac';c.strokeStyle='#253246';c.lineWidth=1;
 if(!all.length){c.textAlign='center';c.fillText('Ще немає даних',w/2,h/2);return}
 let min=Math.min(...all),max=Math.max(...all);const pad=(max-min)*.08||Math.max(Math.abs(min)*.01,.01);min-=pad;max+=pad;
 const y=v=>top+ph-(v-min)/(max-min)*ph;
 for(let i=0;i<5;i++){const v=min+(max-min)*i/4,yy=y(v);c.beginPath();c.moveTo(left,yy);c.lineTo(w-right,yy);c.stroke();c.textAlign='right';c.fillText((currency?'$':'')+fmt(v,id==='curve6'?2:Math.abs(v)<2?3:0),left-7,yy+3)}
 for(const s of series){if(s.values.length<2)continue;const x=i=>left+pw*i/(s.values.length-1);c.beginPath();s.values.forEach((v,i)=>i?c.lineTo(x(i),y(v)):c.moveTo(x(i),y(v)));if(s.fill){c.lineTo(x(s.values.length-1),top+ph);c.lineTo(left,top+ph);c.closePath();const g=c.createLinearGradient(0,top,0,top+ph);g.addColorStop(0,'#5be6cc42');g.addColorStop(1,'#5be6cc02');c.fillStyle=g;c.fill();c.beginPath();s.values.forEach((v,i)=>i?c.lineTo(x(i),y(v)):c.moveTo(x(i),y(v)))}c.strokeStyle=s.color;c.lineWidth=2;c.stroke()}
}
function textEl(tag,txt,cls=''){let e=document.createElement(tag);e.textContent=txt;if(cls)e.className=cls;return e}
function renderLogs(){const root=$('logs');root.replaceChildren();if(!state.logs.length){root.append(textEl('p','Журнал поки порожній.'));return}for(const n of state.logs){const d=textEl('div','','log '+n.level);d.append(textEl('time',date(n.t)),textEl('span',n.msg));root.append(d)}}
let memoryKey='',prevChat='',refreshing=false;
function notes(mem){
 const mk=JSON.stringify(mem);if(mk===memoryKey)return;memoryKey=mk;
 const qr=$('aiQuestions');qr.replaceChildren();if(!mem.pending.length)qr.append(textEl('p','Поки немає нових запитань.'));
 for(const q of mem.pending){const form=document.createElement('form'),area=document.createElement('textarea'),button=textEl('button','Зберегти відповідь','btn primary');area.required=true;area.maxLength=1500;area.placeholder='Твоя відповідь…';button.type='submit';form.append(textEl('label',q.text),area,button);form.onsubmit=async e=>{e.preventDefault();button.disabled=true;try{await api('/api/feedback',{id:q.id,answer:area.value});toast('Відповідь збережено');await refresh()}catch(e){toast(e.message,true);button.disabled=false}};qr.append(form)}
 const ar=$('answerList');ar.replaceChildren();if(!mem.answered.length)ar.append(textEl('p','Поки немає відповідей.'));for(const q of mem.answered){const a=textEl('article','');a.append(textEl('b',q.text),textEl('p',q.answer),textEl('small',date(q.answered)));ar.append(a)}
}

function graph(){
 if(!state||tab!=='overview')return;
 const q=state.quote,rows=state.candles;
 set('latestPrice',q?'$'+fmt(q.price,2):'—');
 set('quoteStatus',q?(state.quote_live?'Ріст / без росту · ':'Архів · ')+date(q.exchange_time):'Очікування котирування');
 set('quoteVolume',q?'Обсяг за добу · '+fmt(q.quote_volume)+' USDT':'');
 set('currentHour',q?'За добу '+signed(q.change/100):'');
 set('closedPrice',rows.length?'Останнє закриття · '+fmt(rows.at(-1)[1],2):'Немає свічок цієї пари у вибірці');
 set('marketFrom',date(rows[0]?.[0]));set('marketTo',date(rows.at(-1)?.[0]));
 chart('marketChart',[{values:rows.map(r=>r[1]),color:'#5be6cc',fill:true}],{currency:true});
}
async function refresh(){
 if(refreshing)return;refreshing=true;
 try{
 state=await api('/api/state');const c=state.config;
 set('nodeName',c.node);set('autoToggle',c.automatic?'Пауза навчання':'Відновити навчання');
 set('status',!c.internet?'Офлайн':c.automatic?'Навчання увімкнено':'Пауза');
 $('internet').checked=c.internet;if(document.activeElement!==$('pair'))$('pair').value=c.symbol;
 renderLogs();notes(state.memory);graph();

 }catch(e){set('status','Немає зв’язку');set('quoteStatus','Немає зв’язку');console.error(e)}finally{refreshing=false}
}
$('internet').onchange=()=>config({internet:$('internet').checked}).catch(e=>toast(e.message,true));
document.querySelectorAll('.nav').forEach(b=>b.onclick=()=>{tab=b.dataset.tab;document.querySelectorAll('.nav').forEach(x=>x.classList.toggle('active',x===b));document.querySelectorAll('.view').forEach(x=>x.classList.toggle('active',x.id===tab));set('crumb',b.textContent.trim().split(' ').slice(1).join(' '));if(tab==='paper')paperRefresh();if(tab==='league')refresh7();if(tab==='individual')refresh8();if(tab==='chat')readChat9();graph()});
$('pair').onchange=()=>config({symbol:$('pair').value}).catch(e=>toast(e.message,true));
$('autoToggle').onclick=()=>state&&config({automatic:!state.config.automatic}).catch(e=>toast(e.message,true));
$('chatForm').onsubmit=e=>{e.preventDefault();ask($('chatInput').value)};document.querySelectorAll('[data-question]').forEach(b=>b.onclick=()=>ask(b.dataset.question));
$('mic').onclick=()=>{const Rec=window.SpeechRecognition||window.webkitSpeechRecognition;if(!Rec){toast('Цей браузер не підтримує голосове введення. Скористайся текстом.',true);return}try{const rec=new Rec();rec.lang='uk-UA';rec.onresult=e=>{$('chatInput').value=e.results[0][0].transcript};rec.onerror=()=>toast('Не вдалося розпізнати голос.',true);rec.start();toast('Слухаю…')}catch(e){toast(e.message,true)}};
window.addEventListener('resize',graph);refresh();setInterval(refresh,3500);

function table3(id,labels,rows,pnl=null,pnlColumn=-1){
 const box=$(id),table=document.createElement('table');
 if(!rows.length){box.textContent='Поки немає записів';return}
 for(const [i,row] of [labels,...rows].entries()){
  const line=table.insertRow();
  const v=i&&pnl?Number(pnl[i-1]):NaN;
  if(Number.isFinite(v))line.className=v>0?'pnl-positive155':v<0?'pnl-negative155':'pnl-neutral155';
  for(const [j,item] of row.entries()){
   const cell=document.createElement(i?'td':'th');cell.append(item);line.append(cell);
   if(i&&j===pnlColumn&&Number.isFinite(v))cell.className='pnl-value155';
   if(item==='Хибно'||item==='Влучно')cell.style.color=item==='Хибно'?'var(--red)':'var(--cyan)';
  }
 }
 box.replaceChildren(table);
}
let current3,loading3=false;
function score10(d,m){
 return ['LONG','SHORT','WAIT'].map(side=>{
  const [,,n,h]=(d.scores||[]).find(x=>x[0]===m&&x[1]===side)||[m,side,0,0];
  return side+' '+(side==='WAIT'?fmt(n):n?fmt(h)+'/'+fmt(n)+' ('+pct(h/n)+')':'—')
 }).join(' · ')
}
function draw3(d){
 set('hour',fmt(d.hour));set('day',fmt(d.day));
 set('total',fmt(d.stats.reduce((n,r)=>n+r[1]+r[3],0)));
 set('done',fmt(d.stats.reduce((n,r)=>n+r[1],0)));
 set('stage3',d.status);set('error3',d.error);
 set('amount3',d.total?d.done+' / '+d.total+' пар':'');
 $('progress3').max=d.total||1;$('progress3').value=d.done;
 if(document.activeElement!==$('limit3'))$('limit3').value=d.n;
 $('cards3').replaceChildren();
 for(const m of [1,3,5]){
  const r=d.runs.find(a=>a.m===m),[,n,h,p]=d.stats.find(a=>a[0]===m)||[m,0,0,0];
  const card=document.createElement('article');card.className='panel';
  card.innerHTML='<div class="line3"><strong>'+m+' хв</strong><small>'+(r?r.pairs+' пар':'Очікування')+'</small></div><b>'+pct(n?h/n:null)+'</b><small>Ріст / без росту · '+(h||0)+' з '+n+' · очікують '+p+'</small><p>'+(r?'Тест '+pct(r.acc)+' · база '+pct(r.base)+'<br>'+fmt(r.bars)+' свічок · '+clock(r.time):'Ще немає моделі')+'</p>';
  const learned=d.learned?.find(x=>x[0]===m);
  if(learned){
   const [,cnt,err,base,when]=learned;
   card.append(textEl('p','Вивчено з V12 · '+fmt(cnt)+' · помилок '+fmt(err)),textEl('small','Фактично / базова · '+pct(1-err/cnt)+' / '+pct(base/cnt)+' · '+clock(when)))
  }else card.append(textEl('small','V12 · очікування перевірених прикладів'));
  card.append(textEl("p",score10(d,m)));
  const dir=d.directions?.find(x=>x[0]===m);
  if(dir){
    const [,all,flat,up,buy,win]=dir;
    card.append(textEl('p','Ріст підтвердився · '+fmt(win)+' із '+fmt(buy)+' ('+pct(win/buy)+')'),textEl('small','Без зміни ціни · '+pct(flat/all)+' · Якби завжди «без росту» · '+pct(1-up/all)));
  }
  if(r?.issued!=null)card.append(textEl('p','Останній цикл · записано '+r.issued+' · запізнілих '+r.late));
  $('cards3').append(card)
 }
 table3('runs3',['Час','Хв','Пар','Навчання','Валідація','Тест, шт.','Було','Стало','Тест','База','Ваги'],d.runs.map(r=>[date(r.time),r.m,r.pairs,fmt(r.train),fmt(r.valid),fmt(r.test),r.previous==null?'—':fmt(r.previous,5),fmt(r.loss,5),pct(r.acc),pct(r.base),r.previous==null?'Перші':r.updated?'Оновлено':'Попередні']));
 table3('mistakes3',['Пара','Хв','Хибних','Перевірено','Точність'],d.errors.map(([s,m,n,h])=>[s,m,n-h,n,pct(h/n)]));
 table3('calls3',['Пара','Хв','Створено · від початку свічки','Закриття','Ріст','Падіння','Рішення','Зміна','Перевірка росту'],d.calls.filter(a=>!$('filter3').value||a[1]==+$('filter3').value).map(([s,m,t,c,p,h,v,side,down])=>[s,m,date(c)+" · +"+Math.floor((c-t)/1000)+" с",date(t+m*60000),pct(p),pct(down),side,v==null?'—':signed(v),h==null?'Очікує':h?'Влучно':'Хибно']));
}
async function refresh3(){
 if(tab!=='multi'||loading3)return;
 loading3=true;
 try{current3=await api('/api/multi');draw3(current3)}catch(e){set('error3','Немає оновлення · '+e.message)}finally{loading3=false}
}
$('filter3').onchange=()=>current3&&draw3(current3);
$('limit3').onchange=async()=>{try{await config({pairs3:Number($('limit3').value)});await refresh3()}catch(e){toast(e.message,true)}};
document.querySelector('[data-tab="multi"]').addEventListener('click',refresh3);
refresh3();setInterval(refresh3,4000);

let wallet6=null,seq6=0;
function curve6(){
 if(tab==='paper'&&wallet6?.curve)chart('curve6',[{values:wallet6.curve.map(r=>r[1]),color:wallet6.pnl<0?'#ff8088':'#5be6cc',fill:true}],{currency:true})
}
window.addEventListener('resize',curve6);
function showWallet(d){
 wallet6=d;
 set('moneyStatus6',d.id?(d.minutes?d.minutes+' хв':'Авто AI')+' · На угоду · ціль '+(d.targetNet?fmt(d.targetNet,2)+' USDT':'вимкнено')+' · максимальний збиток '+(d.maxLossNet?fmt(d.maxLossNet,2)+' USDT':'вимкнено'):'');
 set('limits7',d.limits?'Пороги входів · '+Object.entries(d.limits).map(([m,[v,n]])=>m+' хв — '+pct(v)+' ('+n+' угод)').join(' · '):'');
 const active=['run','pause'].includes(d.mode);
 $('fund6').hidden=active||d.mode==='closing';$('controls6').hidden=!active;
 $('report6').hidden=!d.id;
 set('pause6',d.mode==='pause'?'Відновити входи':'Пауза входів');
 const limited=d.mode==='pause'&&d.equity<=d.initial*.95;
 $('pause6').disabled=limited;
 const mode=limited?'Досягнуто ліміту втрат 5%. Заверши тест, щоб почати новий.':{run:'Тест триває',pause:'Нові входи на паузі · виходи активні',closing:'Очікуємо ціну закриття',done:'Тест завершено',empty:'Введи суму та почни тест'}[d.mode];
 set('status6',mode+(d.profitFilter?' · Фільтр AI увімкнено':'')+(!limited&&active||d.mode==='closing'?' · '+d.status:'')+(d.stale?' · Застарілі ціни':''));
 const money=x=>fmt(x,2),price=x=>Number(x).toLocaleString('uk-UA',{maximumSignificantDigits:9});
 table3('history6',['Старт','Внесено','Плече','Підсумок','Результат'],d.history.map(([t,a,b,l])=>[date(t),money(a),l+'×',money(b),money(b-a)]));
 if(!d.id)return;
 set('equity6',money(d.equity));set('pnl6',money(d.pnl));set('initial6','Старт · '+money(d.initial)+' USDT · '+d.leverage+'×');
 $('pnl6').style.color=d.pnl<0?'var(--red)':'var(--cyan)';
 set('change6',signed(d.pnl/d.initial));set('cash6',money(d.cash));set('fees6','Сплачено комісій · '+fmt(d.fees,4));
 set('count6',fmt(d.n));set('wins6','Прибуткових · '+d.wins+' з '+d.n);
 set('real6','Закриті · '+money(d.realized)+' / Відкриті · '+money(d.pnl-d.realized));
 set('from6',date(d.curve[0][0]));set('to6',date(d.curve.at(-1)[0]));curve6();
 table3('open6',['Пара','Хв','Бік','Вхід о','Ціна входу','Марк. ціна','TP','SL','Маржа','Обсяг USDT','Фінансування','Результат','План виходу','Ціна на'],d.opened.map(([s,m,t,a,b,c,r,end,u,side,tp,sl,f])=>[s,m,side,clock(t),price(a),price(b),price(tp),price(sl),money(c),money(c*d.leverage),fmt(f,4),fmt(r,4),clock(end),clock(u)]),d.opened.map(r=>r[6]),11);
 table3('closed6',['Пара','Хв','Бік','Відкрито','Закрито','Вхід','Вихід','Причина','Фінансування','Чистий результат'],d.closed.map(([s,m,t,u,a,b,r,side,why,f])=>[s,m,side,date(t),date(u),price(a),price(b),why,fmt(f,4),fmt(r,4)]));
}
async function paperRefresh(action){
 const seq=++seq6;
 try{
  const d=await api('/api/paper',action?{action,minutes:Number($('minutes6').value),targetNet:Number($('targetNet6').value),maxLossNet:Number($('maxLossNet6').value),profitFilter:!!$('profitPaper').checked,leverage:Number($("leverage10").value),amount:Number($('amount6').value),id:wallet6?.id}:undefined);
  if(seq===seq6)showWallet(d)
 }catch(e){set('status6','Не вдалося оновити гаманець · '+e.message)}
}
function preview10(){
 const a=Number($('amount6').value),l=Number($('leverage10').value);
 set('preview10',a>=10&&a<=1000000?'На одну позицію · маржа '+fmt(a*.1,2)+' USDT × '+l+' = обсяг '+fmt(a*.1*l,2)+' USDT. Плече збільшує і прибуток, і збиток.':'Введи від 10 до 1 000 000 USDT.')
}
$('amount6').oninput=$('leverage10').onchange=preview10;
preview10();
$('fund6').onsubmit=e=>{e.preventDefault();paperRefresh('start')};
$('pause6').onclick=()=>paperRefresh(wallet6?.mode==='run'?'pause':'run');
$('finish6').onclick=()=>{if(confirm('Закрити всі віртуальні позиції за наступними доступними цінами й завершити тест?'))paperRefresh('finish')};
setInterval(()=>{if(tab==='paper')paperRefresh()},4000);

let data7,busy7=false;
function draw7(d){
 const m=+$('interval7').value,st=d.states.find(r=>r.m===m);
 const cards=$('leaders7');cards.replaceChildren();
 for(const r of d.states){
  const el=document.createElement('article');
  el.append(textEl('span',r.m+' хв · поточна модель'),textEl('strong',d.names[r.chosen]),textEl('small',fmt(r.n)+' перевірено · '+fmt(r.rounds)+' циклів'));
  el.append(textEl("p",score10(d,r.m)));cards.append(el)
 }
 const detail=d.results.filter(r=>r[0]===m);
 table3('models7',['Модель','Перевірено','Влучно','Точність','Помилка за весь час','Зважена помилка'],
 detail.map(([,k,n,h,b])=>[(k===st.chosen?'● ':'')+d.names[k],fmt(n),fmt(h),pct(h/n),fmt(b/n,5),k<5?fmt(st.score[k],5):'—']));
 set('replay7','У пам’яті '+fmt(Math.min(4096,st.seen))+' прикладів. Повторів '+fmt(st.repeat)+', із них складних '+fmt(st.hard)+'. Прогнозів зі стаканом '+fmt(st.book)+'.');
 table3('ranges7',['Період','Перевірено','Влучно','Хибно','Точність','Помилка Браєра'],d.ranges.map(([t,n,h,b])=>[t,fmt(n),fmt(h||0),fmt(n-h),pct(h/n),n?fmt(b/n,5):'—']));
 table3('pairs7',['Пара','Хв','Перевірено','Точність'],d.pairs.map(([s,m,n,h])=>[s,m,fmt(n),pct(h/n)]));
 table3('changes7',['Коли','Хв','Попередня','Нова'],d.switches.map(([t,m,a,b])=>[date(t),m,d.names[a],d.names[b]]));
 set('update7',st.last?'Останнє навчання · '+date(st.last):'Очікування першого перевіреного прогнозу V12')
}

let report15,seq15=0;
const outcomePath15=()=>'/api/outcomes?mode='+encodeURIComponent($('env15').value);
const percent15=x=>Number.isFinite(x)?fmt(x*100,3)+'%':'—';
function money15(x){
 const el=document.createElement('span');
 el.textContent=fmt(x,5);
 if(x)el.style.color=x>0?'var(--cyan)':'var(--red)';
 return el
}
function groups15(){
 const d=report15,key=$('group15').value;
 if(!d?.n)return;
 const title={pairs:'Пара',times:'Інтервал',delay:'Вхід',leverage:'Плече',exits:'Вихід',duration:'Час виходу'}[key];
 table3('groups15',[title,'Угод','У плюсі','Чистий результат ↑','Сер. дохідність','Комісії'],
 d[key].map(([label,n,w,net,roi,fee])=>[key==='leverage'?label+'×':label,n,pct(w/n),money15(net),percent15(roi),fmt(fee,5)]))
}
function draw15(d){
 report15=d;
 $('body15').hidden=!d.n;
 const paper=d.mode==='Paper';
 set('status15',d.mode+' · '+(d.n?'Модель врахувала '+fmt(d.n)+' угод. ':'Ще немає закритих угод для навчання. ')+
  (d.n<d.warm?'До першого порога фільтра залишилося '+(d.warm-d.n)+'. ':'Перший поріг фільтра пройдено. ')+
  'Для кожного входу потрібно також '+d.local+' угод із тією ж парою, інтервалом і напрямком.');
 set('pending15',d.pending.map(([msg,n])=>msg+' · '+n).join(' / ')+(paper?'':'  Звірка доступна під час підключення до відповідної мережі. Враховуються лише підтверджені угоди AI починаючи з V15.'));
 set('skips15','Пропущено за фільтром · '+d.skips+(d.last?' · '+d.last[0]+' '+d.last[1]+' хв '+d.last[2]+' · прогноз '+percent15(d.last[3])+' · '+date(d.last[4]):''));
 if(!d.n)return;
 set('n15',fmt(d.n));set('wins15',fmt(d.win)+' у плюсі · '+pct(d.win/d.n));
 $('net15').replaceChildren(money15(d.net));set('roi15','Сер. дохідність '+percent15(d.avg));
 set('fees15',fmt(d.fees,5));set('funding15','Фінансування '+fmt(d.funding,5));set('eaten15',fmt(d.eaten));
 set('check15',d.checked?'З '+d.checked+' угод з оцінкою до входу після обох порогів модель радила пропустити '+d.avoided+'. Якби пропустили тільки їх, різниця склала б '+(d.saved>0?'+':'')+fmt(d.saved,5)+' USDT. Це умовний розрахунок за виконаними угодами.':'Оцінка фільтра з’явиться після закриття угод із прогнозом, зробленим після обох порогів. Імпортовану історію тут не враховуємо.');
 groups15();
 const price=x=>Number(x).toLocaleString('uk-UA',{maximumSignificantDigits:9});
 table3('recent15',['Пара','Сигнал','Прогноз','Факт','Чистий результат','Вихід','Відкрито','Закрито','Тривалість','Ціна входу','Ціна виходу','До витрат','Комісії','Фінансування','Впевненість у напрямку'],
 d.recent.map(([s,m,side,l,a,b,g,fees,fund,net,r,reason,est,gap,entry,exit,confidence])=>
 [s,side+' · '+m+' хв · '+l+'×',percent15(est),percent15(r),money15(net),reason,date(a),date(b),fmt((b-a)/1000,1)+' с',price(entry),price(exit),fmt(g,5),fmt(fees,5),fmt(fund,5),pct(confidence)]))
}
async function refreshOutcomes(){
 const seq=++seq15;
 try{const d=await api(outcomePath15());if(seq===seq15)draw15(d)}
 catch(e){if(seq===seq15){$('body15').hidden=true;set('status15','Помилка звіту · '+e.message);set('pending15','');set('skips15','')}}
}
$('env15').onchange=()=>{
 report15=null;$('body15').hidden=true;set('pending15','');set('skips15','');set('status15','Завантаження…');refreshOutcomes()
};
$('group15').onchange=groups15;
async function refresh7(){
 refreshOutcomes();
 if(busy7)return;busy7=true;
 try{data7=await api('/api/league');draw7(data7)}catch(e){set('update7','Немає оновлення · '+e.message)}finally{busy7=false}
}
$('interval7').onchange=()=>data7&&draw7(data7);
setInterval(()=>{if(tab==='league')refresh7()},10000);

$('download7').onclick=async()=>{
 try{
  const [ai,w,hybrid,outcomes]=await Promise.all([api('/api/league'),api('/api/paper'),api('/api/hybrid'),api(outcomePath15())]);
  const {initial,start,cash,equity,fees,n,wins,pnl,mode,realized,history,limits,stale}=w;
  const report={version:'0.15.6.4',time:new Date().toISOString(),ai,hybrid,outcomes,
    simulation:{initial,start,cash,equity,fees,n,wins,pnl,mode,realized,history,limits,stale}};
  const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));
  const link=document.createElement('a');link.href=url;link.download='Brain_V15.6.4_'+report.time.slice(0,10)+'.json';
  document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),20000)
 }catch(e){toast(e.message,true)}
};

// V7.2. These views only read public data and forecasts.
let market72=[],page72=1,marketBusy72=false;
const pageSize72=25;
const number72=new Intl.NumberFormat('uk-UA',{maximumSignificantDigits:10});
const price72=n=>n==null?'—':number72.format(n);
const norm72=s=>s.toLowerCase().replace(/[\s/_-]/g,'');
function table72(id,head,rows,empty){
 const box=$(id),table=document.createElement('table');
 if(!rows.length){box.replaceChildren(textEl('p',empty));return}
 const header=table.createTHead().insertRow();
 for(const h of head) header.append(textEl('th',h));
 const body=table.createTBody();
 for(const row of rows){
  const tr=body.insertRow();
  for(const item of row)tr.insertCell().append(item);
 }
 box.replaceChildren(table);
}
function pair72(symbol,sub){
 const el=textEl('b',symbol.slice(0,-4)+'/USDT');
 if(sub)el.append(textEl('small',sub));
 return el
}
function drawMarket72(){
 const q=norm72($('search72').value),sort=$('sort72').value;
 const items=market72.filter(x=>norm72(x.symbol+' '+x.name).includes(q));
 const modes={volume:['volume',-1],small:['volume',1],growth:['change',-1],fall:['change',1],high:['price',-1],low:['price',1]};
 const [field,order]=modes[sort]||[null,1];
 items.sort((a,b)=>(field?order*(a[field]-b[field]):0)||a.symbol.localeCompare(b.symbol));
 const pages=Math.max(1,Math.ceil(items.length/pageSize72));
 page72=Math.min(pages,Math.max(page72,1));
 const start=(page72-1)*pageSize72;
 set('count72',items.length+' / '+market72.length+' пар');
 set('page72',page72+' / '+pages);
 $('prev72').disabled=page72===1;$('next72').disabled=page72===pages;
 table72('marketRows72',['Монета / пара','Ціна, USDT','Зміна за 24 год','Обсяг за 24 год, USDT'],
  items.slice(start,start+pageSize72).map(x=>[pair72(x.symbol,x.name),price72(x.price),
   textEl('b',(x.change>0?'+':'')+fmt(x.change,2)+'%',x.change>0?'up72':x.change<0?'down72':''),
   fmt(x.volume,2)]),market72.length?'Нічого не знайдено. Спробуй тікер.':'Ринкових даних ще немає.')
}
async function refreshMarket72(){
 if(tab!=='overview'||$('allPanel72').hidden||marketBusy72)return;
 marketBusy72=true;
 try{
  const d=await api('/api/market');market72=d.rows;
  set('marketNote72',[d.warning,d.stamp?'Оновлено '+date(d.stamp)+' · '+clock(d.stamp):'',!d.warning?'Автооновлення кожні 30 с':''].filter(Boolean).join(' · '));
  drawMarket72()
 }catch(e){set('marketNote72','Оновлення недоступне. Дані можуть бути застарілі. '+e.message)}
 finally{marketBusy72=false}
}
function switchOverview72(all){
 $('summaryPanel72').hidden=all;$('allPanel72').hidden=!all;
 $('all72').setAttribute('aria-pressed',String(all));$('summary72').setAttribute('aria-pressed',String(!all));
 if(all)refreshMarket72();else graph()
}
$('all72').onclick=()=>switchOverview72(true);
$('summary72').onclick=()=>switchOverview72(false);
function move72(n){page72=n;drawMarket72();$('marketRows72').scrollTop=0}
$('prev72').onclick=()=>move72(page72-1);
$('next72').onclick=()=>move72(page72+1);
$('search72').oninput=$('sort72').onchange=()=>move72(1);
setInterval(refreshMarket72,30000);


// Separate read-only connection and single-use arming action.
function hideSecret72(){
 $('secret72').type='password';set('show72','Показати');$('show72').setAttribute('aria-pressed','false')
}
function clearKeys72(){
 $('key72').value='';$('secret72').value='';hideSecret72()
}
function network72(test){
 clearKeys72();env11=test?'Testnet':'Mainnet';token11=null;$('arm11').disabled=true;
 $('test72').setAttribute('aria-pressed',String(test));$('main72').setAttribute('aria-pressed',String(!test));
 set('validation72',(test?'Testnet':'Mainnet')+' · введи ключі обраної мережі та перевір баланс.')
}
$('test72').onclick=()=>network72(true);
$('main72').onclick=()=>network72(false);
$('show72').onclick=()=>{
 if($('secret72').type==='text')hideSecret72();
 else{$('secret72').type='text';set('show72','Сховати');$('show72').setAttribute('aria-pressed','true')}
};
let env11='Testnet',token11=null,last11=null,seq11=0,waiting11=false,slotDraft1563=null,pauseDraft1564=null,entryDeadline1564=0,lastDelay1564=null;
const keys11=['budget','margin','lev','loss','threshold','slots','minutes','entryPause','gain','drop','trail','targetNet','maxLossNet'];
const validPause1564=v=>Number.isInteger(v)&&v>=5&&v<=3600;
const startPause1564=Number(readPref('entryPause1564','60'));
$('entryPause11').value=String(validPause1564(startPause1564)?startPause1564:60);
$('entryPause11').addEventListener('change',()=>{const v=Number($('entryPause11').value);if(validPause1564(v))savePref('entryPause1564',v)});
function entryTimer1564(){
 if(!last11?.on||!lastDelay1564){set('entryTimer1564','Наступний вхід · AI вимкнено');return}
 if(last11.config.slots===0){set('entryTimer1564','Нові входи на паузі · ліміт 0');return}
 const left=Math.max(0,Math.ceil((entryDeadline1564-Date.now())/1000));
 const display=String(Math.floor(left/60)).padStart(2,'0')+':'+String(left%60).padStart(2,'0');
 set('entryTimer1564',left?'Наступна перевірка входу · '+display:lastDelay1564.blocked?'Очікую повторну перевірку':'Пауза завершена · очікую сигнал');
}
const cfg11=()=>({...Object.fromEntries(keys11.map(k=>[k,Number($(k+'11').value)])),
 exitMode:$('exitMode11').value,source:$('source11').value,symbol:$('symbol11').value.trim().toUpperCase().replace('/',''),direction:$('direction11').value,
 profitFilter:!!$('profitLive').checked,strict:$('source11').value==='top'&&$('strict11').checked});
function scope14(x){
 return (x.profitFilter?'Фільтр AI за чистим результатом · ':'')+(x.source==='leaders'?'ТОП за досвідом AI':x.source==='top'?'ТОП':'Звичайні')+' · '+(x.symbol||'усі пари')+' · '+(x.direction||'LONG і SHORT')+' · '+(x.minutes?x.minutes+' хв':'Авто 1/3/5 хв')+' · вихід '+(x.exitMode==='fixed'?'за сумою USDT · аварійний SL AI':x.exitMode==='trail'?'динамічний '+x.trail+'% · SL/TP +'+x.gain+'% / −'+x.drop+'%':'за часом')+' · ціль '+(x.targetNet?x.targetNet+' USDT':'вимкнено')+' · макс. збиток на угоду '+(x.maxLossNet?x.maxLossNet+' USDT':'вимкнено')+' · AI від '+x.threshold+'%'+(x.strict?' · точність пари від 70% за 100+ перевірок':'')
}

function preview11(){
 const x=cfg11();
 set('intervalTitle1561',x.minutes?'Фіксований інтервал · '+x.minutes+' хв':'Авто AI обирає 1, 3 або 5 хв');
 set('intervalInfo1561',x.minutes?'AI відбирає сигнали лише на '+x.minutes+' хв. Час виходу залежить від вибраного режиму.':'За впевненістю прогнозу, перевіреною точністю та історичним чистим результатом.');
 $('limit14').hidden=x.source!=='top';
 for(const id of ['gainLabel156','dropLabel156','trailLabel156'])$(id).hidden=x.exitMode!=='trail';
 $('threshold11').min=52;
 set('preview11',scope14(x)+' · Пауза '+x.entryPause+' с · Позицій до '+x.slots+' · Номінал однієї позиції ≈ '+fmt(x.margin*x.lev,2)+' USDT · загальна маржа до '+fmt(x.margin*x.slots,2)+' USDT.')
}
$('toTrade12').onclick=()=>$('tradeNav12').click();
$('toApi12').onclick=()=>$('apiNav12').click();
function trade12(d){
 const x=cfg11(),a=d.account,real=d.env==='Mainnet',ready=d.env&&d.env===env11&&token11;
 const mode=d.env?(real?'MAINNET · реальні гроші':'TESTNET · тестові кошти'):'Binance не підключено';
 set('tradeMode12',mode+' · '+(d.on?'AI увімкнено':'AI вимкнено'));
 $('tradeMode12').classList.toggle('live12',real);
 set('toApi12',d.env?'Підключення Binance':'Підключити Binance');
 for(const [id,k] of [['free12','free'],['total12','balance'],['net12','pnl'],['fees12','fees']])set(id,d.env?fmt(a[k],4):'—');
 set('stamp12',d.env?date(d.stamp):'Немає даних');
 const issue=!ready?(d.env?'Натисни «Оновити баланс і дозвіл на запуск», потім підтвердь запуск.':'Відкрий «Підключення Binance», вибери мережу та перевір баланс.'):
 +a.free<=0?'Немає доступних USDT. Перевір гаманець USDⓈ-M Futures на Binance.':
 x.symbol&&!/^[A-Z0-9]{1,30}USDT$/.test(x.symbol)?'Укажи повну пару, наприклад BTCUSDT.':
 x.budget>+a.free?'Бюджет перевищує доступний баланс. Зменш суму або перевір гаманець USDⓈ-M Futures.':
 !Number.isInteger(x.slots)||x.slots<0||x.slots>20||x.margin<=0||x.margin*Math.max(1,x.slots)>x.budget+1e-9?'Сумарна маржа має вкладатися в бюджет.':
 !validPause1564(x.entryPause)?'Пауза між входами: 5–3600 секунд.':
 x.loss<=0||x.loss>x.budget?'Перевір денний ліміт збитку.':
 [x.targetNet,x.maxLossNet].some(v=>!Number.isFinite(v)||v<0||v>1000000||(v>0&&v<.01))||x.maxLossNet>Math.min(x.margin,x.loss)?'Перевір ціль і максимальний збиток на угоду.':
 !Number.isInteger(x.threshold)||x.threshold<52||x.threshold>100?'Вибери цілий поріг від 52 до 100%.':
 a.positions?.length?'Перед запуском перевір відкриті позиції на Binance.':'';
 set('check12',d.on?'Кількість позицій можна змінювати нижче. Для інших параметрів вимкни AI.':issue||'Баланс покриває бюджет. Перед запуском перевір суму, плече та мережу.');
 $('arm11').disabled=!!issue||waiting11||d.on||d.busy;
 $('arm11').title=issue||(waiting11||d.busy?'Триває перевірка':d.on?'AI вже працює':'');
 $('reauthorize154').disabled=!d.env||waiting11||d.busy||d.on;
 set('arm11',real?'ТОРГУВАТИ · Mainnet':d.env?'Запустити Testnet':'ТОРГУВАТИ');
 $('refresh11').disabled=!d.env||waiting11||d.busy||d.on;
}
$('source11').onchange=()=>{
 preview11();if(last11)trade12(last11)
};
$('controls11').oninput=$('controls11').onchange=()=>{preview11();if(last11)trade12(last11);set('action12','')};preview11();
function decisions151(id,rows){
 table3(id,['Час','Пара','Хв','Напрямок','AI','До','Рішення / причина'],rows.map(([key,t,s,m,side,p,end,why])=>
 [clock(t),s,m,side,pct(p),clock(end),why]))
}
let inspectSeq151=0;
function reset151(){
 ++inspectSeq151;set('summary151','');set('preview151','')
}
$('controls11').addEventListener('input',reset151);
$('floorButton151').onclick=()=>{
 if(last11?.on||waiting11||$('controls11').disabled)return;
 $('threshold11').value='52';reset151();preview11();if(last11)trade12(last11)
};
$('inspect151').onclick=async()=>{
 const seq=++inspectSeq151;
 set('summary151','Перевіряю локальні прогнози…');set('preview151','');
 try{
  const d=await api('/api/inspect-signals',cfg11());
  if(seq!==inspectSeq151)return;
  set('summary151','Проходять за сигналом · '+d.pass+' з '+d.rows.length+' на '+clock(d.now)+'. Лише локальна перевірка. Баланс, ціни, лот, фільтр прибутку та захист перевіряються під час роботи. Після старту потрібен новий сигнал.');
  decisions151('preview151',d.rows)
 }catch(e){if(seq===inspectSeq151)set('summary151',e.message)}
};
let logKey151='';
function render11(d){
 $('urgent152').hidden=!d.urgent;
 set('urgent152',d.urgent?'⚠ '+d.safety:'');
 $('phase152').hidden=!d.safety;
 set('phase152',d.safety?'Остання дія із захистом · '+d.safety:'');
 $('phase152').classList.toggle('urgent',!!d.urgent);
 const log=d.decisions||[],stamp=JSON.stringify(log);
 if(stamp!==logKey151){
  logKey151=stamp;
  set('count151',String(log.length));decisions151('log151',log)
 }
 last11=d;
 const delay=d.entryDelay1564||{};
 lastDelay1564=delay;entryDeadline1564=Date.now()+1000*(delay.remaining||0);
 if(!d.on)pauseDraft1564=null;
 $('livePause1564').value=String(d.on?(pauseDraft1564??d.config.entryPause??60):cfg11().entryPause);
 $('livePause1564').disabled=!d.on||d.busy||waiting11;
 $('applyPause1564').disabled=!d.on||d.busy||waiting11||!validPause1564(pauseDraft1564)||pauseDraft1564===d.config.entryPause;
 set('entryReason1564',d.on?'Задано '+(delay.base??d.config.entryPause??60)+' с · зараз '+(delay.effective??60)+' с'+(delay.reason?' · '+delay.reason:''):'Зміни паузу в налаштуваннях перед стартом.');
 const orderText=Object.entries(delay.orders||{}).map(([k,v])=>k+' с: '+v.used+' / '+v.cap+' (локально '+v.local+')');
 set('orders1564',orderText.length?'Ордери · оцінка / локальний ліміт · '+orderText.join(' · '):'Ордери · очікування даних');
 entryTimer1564();
 const api156=d.api156||{},market156=d.market156||{},user156=d.user156||{};
 set('api156',api156.limit?'Вага REST (60 с) · '+api156.localWeight+' / '+api156.limit+' · Binance: '+(api156.reportedWeight??'—')+' · запитів '+api156.requests+(api156.pause?' · ПАУЗА '+api156.pause+' с':''):'—');
 set('streams156','Ціни WebSocket · '+(market156.book||0)+' пар · mark '+(market156.mark||0)+' · рахунок '+(user156.connected?'потік активний':'REST-звірка')+(user156.event?' · '+user156.event:''));

 if(d.token){token11=d.token;env11=d.env; $('main72').setAttribute('aria-pressed',String(d.env==='Mainnet'));$('test72').setAttribute('aria-pressed',String(d.env==='Testnet'));}
 if(!d.env||d.on)token11=null;
 const cl=d.clock1561||{};
 set('clock1561',cl.status?'Час Binance · '+cl.status+(cl.rtt==null?'':' · відповідь '+cl.rtt+' мс')+(cl.attempts?' · спроба '+cl.attempts+'/3':''):'Час Binance · очікування даних');
 const label=d.on&&d.config.slots===0?d.env+' · нові входи на паузі':d.on&&d.clockPaused?d.env+' · AI на паузі синхронізації':d.on?d.env+' · AI торгує'+(d.env==='Mainnet'?' реальними коштами':' на тестовому рахунку'):'Автоторгівля вимкнена';
 set('safety11',label);set('mode11',label+(d.on?' · '+scope14(d.config):''));
 set('scan14',d.scan?(d.on?'':'Остання перевірка · ')+d.scan:'Перевірка почнеться після запуску.');
 set('reason14',d.detail?'Останній пропуск · '+d.detail:'');
 set('auto14',d.on?'Вимкнути автоторгівлю':'Торгувати ботом автоматично');
 set('autoHint14',d.on?label+' · '+scope14(d.config)+' · Зміна фільтрів перегляду не змінює торгівлю.':'Спочатку обери ліміти й підтвердь запуск. Вхід тільки за сигналами, створеними після запуску.');
 $('banner11').hidden=!d.on&&!d.busy;
 set('connection72',d.env?d.env+' · '+(d.on?'увімкнено':'підключено'):'Не підключено');
 set('liveStatus11',d.status+(d.busy&&!d.on?' · Дочекайся завершення запиту та перевір Binance.':''));
 for(const k of ['test72','main72','key72','secret72','validate72','forget11','controls11','refresh11'])$(k).disabled=d.on||d.busy||waiting11;
 if(d.on){
  $('profitLive').checked=!!d.config.profitFilter;$('strict11').checked=d.config.strict;for(const k of [...keys11,'exitMode','source','symbol','direction'])$(k+'11').value=d.config[k]??0;
  preview11();
  $('main72').setAttribute('aria-pressed',String(d.env==='Mainnet'));
  $('test72').setAttribute('aria-pressed',String(d.env==='Testnet'));
  env11=d.env
 }
 $('arm11').disabled=waiting11||d.busy||d.on||!token11||d.env!==env11;
 trade12(d);
 const a=d.account;
 set('balance11',d.env?d.env+' · '+date(d.stamp)+' · Баланс '+fmt(a.balance,3)+' · Доступно '+fmt(a.free,3)+' · Результат '+fmt(a.pnl,4)+' · Комісії '+fmt(a.fees,4):'Підключи рахунок для перегляду.');
 const positions=a.positions||[], details=a.position_details||{};
 if(!d.on)slotDraft1563=null;
 $('liveSlots1563').value=String(d.on?(slotDraft1563??d.config.slots):cfg11().slots);
 $('liveSlots1563').disabled=!d.on||d.busy||waiting11;
 $('applySlots1563').disabled=!d.on||d.busy||waiting11||slotDraft1563==null||slotDraft1563===d.config.slots;
 set('slotsStatus1563','Відкрито '+positions.length+(d.on?' / '+d.config.slots:' · AI вимкнено'));
 const signed155=v=>Number(v)>0?'+'+fmt(v,4):fmt(v,4);
 table3('positions11',['Пара','Напрям','AI · хв','Кількість','Вхід','Марк. ціна','Маржа','Валовий PnL','Чистий PnL ≈','Ціль / збиток','Дії'],positions.map(([s,side,qty,entry,mark,isolated,margin,gross])=>{
  const item=details[s]||{},ticket=d.manualClose1563?.[s],button=document.createElement('button');
  button.className='btn outline compact close1563';button.type='button';button.textContent='Закрити';
  button.disabled=!ticket||d.busy||waiting11;
  button.title=ticket?'Закрити власну позицію за ринковою ціною':'Позиція не підтверджена як власна в цьому сеансі; закрий на Binance.';
  button.onclick=()=>{
   if(button.disabled||waiting11||last11?.manualClose1563?.[s]!==ticket||last11.env!==d.env)return;
   if(!confirm(d.env+' · Закрити '+s+' '+side+' ('+qty+') за ринковою ціною? Фактичний PnL може відрізнятися.'))return;
   button.disabled=true;live11('closePosition',{symbol:s,env:d.env,ticket})
  };
  return [s,side,item.minutes||'—',qty,entry,mark,isolated,signed155(gross),item.net==null?'—':signed155(item.net),item.target==null?'—':item.target+' / −'+item.loss,button]
 }),positions.map(r=>details[r[0]]?.net??r[7]),8);
 set('closedNet12','Реалізований PnL: '+fmt(a.realized,4)+' USDT · Чистий результат без відкритих позицій: '+fmt(a.closed_net,4)+' USDT');
 table3('income12',['Час','Пара','Тип операції','Сума','Актив'],(a.income_rows||[]).map(([t,s,k,v,c])=>[t?date(t):'—',s,k,v,c]));
 table3('events11',['Час','Подія'],d.events.map(([t,msg])=>[date(t),msg]))
}
async function live11(action,fields={}){
 if(waiting11&&action!=='off')return;
 const seq=++seq11;
 if(action){reset151();set('action12','');waiting11=true;$('arm11').disabled=true;set('validation72','Очікування відповіді…')}
 try{
  const r=await fetch('/api/live',action?{method:'POST',headers:{'Content-Type':'application/json','X-Brain':'11'},body:JSON.stringify({action,...fields})}:{cache:'no-store'});
  const data=await r.json();
  if(seq!==seq11)return;
  if(!r.ok)throw Error(data.error);
  waiting11=false;render11(data);
  if(action==='entryPause'&&Number.isInteger(data.config?.entryPause))savePref('entryPause1564',data.config.entryPause);
  if(action)set('validation72',action==='connect'?'Баланс перевірено. Для старту окремо ввімкни AI.':data.status)
 }catch(e){
  if(seq!==seq11)return;
  token11=null;$('arm11').disabled=true;
  $('banner11').hidden=false;set('mode11','Перевір стан на Binance. '+e.message);set('safety11','Стан потребує перевірки');
  set('action12',e.message);set('validation72',e.message);if(action)toast(e.message,true)
 }finally{if(seq===seq11)waiting11=false}
}
$('livePause1564').oninput=()=>{
 pauseDraft1564=Number($('livePause1564').value);
 $('applyPause1564').disabled=!last11?.on||last11.busy||waiting11||!validPause1564(pauseDraft1564)||pauseDraft1564===last11.config.entryPause
};
$('applyPause1564').onclick=()=>{
 if(!last11?.on||waiting11||$('applyPause1564').disabled)return;
 const entryPause=Number($('livePause1564').value);
 if(!validPause1564(entryPause))return;
 pauseDraft1564=null;$('applyPause1564').disabled=true;
 live11('entryPause',{entryPause,env:last11.env,epoch:last11.slotEpoch1563})
};
setInterval(entryTimer1564,1000);
$('liveSlots1563').onchange=()=>{
 slotDraft1563=Number($('liveSlots1563').value);
 $('applySlots1563').disabled=!last11?.on||last11.busy||waiting11||slotDraft1563===last11.config.slots
};
$('applySlots1563').onclick=()=>{
 if(!last11?.on||waiting11||$('applySlots1563').disabled)return;
 const slots=Number($('liveSlots1563').value);
 if(slots>last11.config.slots&&!confirm(last11.env+' · Збільшити ліміт до '+slots+' одночасних позицій? Бюджет і захисні ліміти збережуться.'))return;
 slotDraft1563=null;$('applySlots1563').disabled=true;
 live11('slots',{slots,env:last11.env,epoch:last11.slotEpoch1563})
};
$('validate72').onclick=()=>{
 const key=$('key72').value.trim(),secret=$('secret72').value.trim();
 clearKeys72();token11=null;live11('connect',{key,secret,env:env11})
};
$('arm11').onclick=()=>{
 if($('arm11').disabled||!token11||last11?.env!==env11)return;
 const x=cfg11(),q=env11+' · '+scope14(x)+' · '+x.budget+' USDT, маржа '+x.margin+' × '+x.lev+', позицій до '+x.slots+', ліміт збитку '+x.loss+' USDT.';
 const risk=' До підтвердження SL і TP позиція може бути без захисту. Аварійний вихід для вже надісланого входу можливий і після вимкнення AI. Вихід не гарантований.';
 if(env11==='Mainnet'){
  if(prompt(q+risk+' Автоматичні реальні угоди без окремих підтверджень. Можна втратити кошти. Введи MAINNET для запуску.')!=='MAINNET')return
 }else if(!confirm(q+risk+' Запустити тестові угоди?'))return;
 const token=token11;token11=null;live11('on',{...x,token,confirm:env11})
};
$('kill11').onclick=$('off11').onclick=()=>{token11=null;live11('off')};
$('forget11').onclick=()=>{clearKeys72();token11=null;live11('disconnect')};
$('refresh11').onclick=$('reauthorize154').onclick=()=>live11('refresh');
live11();setInterval(()=>live11(),3000);
window.addEventListener('pagehide',clearKeys72);
document.querySelectorAll('.nav').forEach(button=>button.addEventListener('click',()=>{
 if(button.dataset.tab!=='binance')clearKeys72();
 if(button.dataset.tab==='overview')refreshMarket72();
 if(button.dataset.tab==='signals')source14(true)
}));

// V8: online comparisons use the same outcomes for all three forecasts.
let data8=null,selected8='',busy8=false,history8=null,request8=0;
const labels8=['Загальний AI','Індивідуальний AI','Спільний прогноз'];
function brier8(loss,n){return n?fmt(loss/n,5):'—'}
function accuracy8(h,n){return n?pct(h/n):'—'}
function renderHistory8(){
 if(!history8)return;
 const records=history8.items.filter(([,g,l,h,w,y])=>!$('mistakes8').checked||(y!=null&&Number(l>.5)!==y));
 table3('detail8',['Свічка','Загальний','Індивідуальний','Спільний','Вага індив.','Падіння','Рішення','Факт','Індивід.','Спільний'],
 records.map(([t,g,l,h,w,y])=>{
  const result=p=>y==null?'—':Number(p>.5)===y?'Влучно':'Хибно';
  const [,side,down]=history8.directions?.find(x=>x[0]===t)||[];
  return [date(t),pct(g),pct(l),pct(h),pct(w),pct(down),side||'—',y==null?'Очікує':y?'Ріст':'Без росту',result(l),result(h)]
 }))
}
async function historyFor8(s,m){
 const id=++request8;
 if(history8?.symbol!==s||history8?.m!==m){
  history8=null;set('detail8',s?'Завантаження…':'Немає записів')
 }
 if(!s)return;
 try{
  const d=await api('/api/hybrid?symbol='+encodeURIComponent(s)+'&m='+m);
  if(id!==request8)return;
  history8=d;renderHistory8()
 }catch(e){if(id===request8)set('detail8',e.message)}
}
function draw8(){
 if(!data8)return;
 const m=+$('interval8').value,active=new Set(data8.active),filter=norm72($('find8').value);
 const mode=$('sort8').value;
 const all=data8.models.filter(r=>r.m===m);
 const bySymbol=new Map(all.map(r=>[r.s,r]));
 const list=$('scope8').value==='active'?[...active]:[...new Set([...active,...bySymbol.keys()])];
 const exact=list.some(s=>norm72(s)===filter);
 const rows=list.filter(s=>exact?norm72(s)===filter:norm72(s).includes(filter)).map(s=>bySymbol.get(s)||{s,m,n:0,seeded:0,share:0,hits:[0,0,0],loss:[0,0,0]});
 const rank=r=>mode==='gain'?(r.n?(r.loss[0]-r.loss[2])/r.n:-1):mode==='symbol'?0:r[mode];
 rows.sort((a,b)=>rank(b)-rank(a)||a.s.localeCompare(b.s));
 const n=rows.reduce((t,r)=>t+r.n,0);
 set('info8','Поточних пар · '+active.size+'   /   Збережено мереж · '+data8.models.length+'   /   У вибірці · '+rows.length+' пар, '+fmt(n)+' перевірених прогнозів');
 const root=$('summary8');root.replaceChildren();
 labels8.forEach((label,i)=>{
  const el=document.createElement('article');
  const hits=rows.reduce((t,r)=>t+r.hits[i],0),loss=rows.reduce((t,r)=>t+r.loss[i],0);
  el.append(textEl('span',label),textEl('strong',accuracy8(hits,n)),textEl('small','Помилка Браєра · '+brier8(loss,n)));
  root.append(el)
 });
 const selected=rows.find(r=>r.s===selected8)||rows.find(r=>r.s==='BTCUSDT')||rows[0];
 selected8=selected?.s||'';
 table72('coins8',['Пара','Перевірено','Загальний','Індивідуальний','Спільний','Вага індив.','Лідер за Браєром'],rows.map(r=>{
  const button=textEl('button',r.s.slice(0,-4)+'/USDT');
  button.setAttribute('aria-pressed',String(r.s===selected8));
  button.onclick=()=>{selected8=r.s;draw8()};
  const best=Math.min(...r.loss),winners=labels8.filter((_,k)=>Math.abs(r.loss[k]-best)<1e-10);
  return [button,fmt(r.n),...r.hits.map(h=>accuracy8(h,r.n)),pct(r.share),!r.n?'—':winners.length>1?'Нічия':winners[0]]
 }),active.size?'Немає пар за цим фільтром.':'Очікування відбору пар. Збережені моделі доступні у списку «Уся пам’ять».');
 historyFor8(selected8,m);
 const r=selected;
 set('title8',r?r.s+' · '+m+' хв':'Пам’ять пари');
 set('learned8',r?'Історичних прикладів · '+fmt(r.seeded)+'  /  Оновлено · '+date(r.last):'');
 $('fill8').style.width=((1-(r?.share||0))*100)+'%';
 $('mix8').hidden=!r;
 set('global8',r?'Загальна · '+pct(1-r.share):'');
 set('personal8',r?'Індивідуальна · '+pct(r.share):'');
 set('why8',!r?'':r.n<data8.warmup?'Початкове порівняння · '+r.n+' з '+data8.warmup+'. На сигнали поки впливає лише загальна модель.':'Вага на наступний прогноз. Найновіші результати впливають сильніше.');
 table3('compare8',['Підхід','Влучно','Помилок','Точність','Помилка Браєра'],r?labels8.map((label,i)=>[label,fmt(r.hits[i]),fmt(r.n-r.hits[i]),accuracy8(r.hits[i],r.n),brier8(r.loss[i],r.n)]):[])
}
async function refresh8(){
 if(busy8)return;
 busy8=true;
 try{data8=await api('/api/hybrid');draw8()}
 catch(e){set('info8','Помилка оновлення · '+e.message)}
 finally{busy8=false}
}
$('interval8').onchange=$('scope8').onchange=$('sort8').onchange=draw8;
$('find8').oninput=draw8;
$('mistakes8').onchange=renderHistory8;
setInterval(()=>{if(tab==='individual')refresh8()},10000);

// V9 • sessions and retrieved local memory
let sid9=1,chatSerial9=0;
function opt9(v,label){const el=textEl('option',label);el.value=String(v);return el}
function button9(label,action){
 const el=textEl('button',label,'btn outline compact');el.type='button';el.onclick=action;return el
}
function link9(r){
 const url=safeLink(r.url);if(!url)return textEl('span',r.title);
 const el=textEl('a',r.title+' ↗');el.target='_blank';el.rel='noopener noreferrer';el.href=url;return el
}
function renderChat9(d){
 sid9=d.sid;
 const menu=$('session9');menu.replaceChildren(...d.sessions.map(([i,name])=>opt9(i,name)));menu.value=String(sid9);
 const notes=$('notes9');notes.replaceChildren();
 for(const [id,body] of d.notes){
  const line=textEl('div','','line3');
  line.append(textEl('p',body),button9('Видалити',()=>{if(confirm('Видалити нотатку?'))readChat9('remove',{id})}));notes.append(line)
 }
 const root=$('messages'),old=root.scrollTop;
 root.replaceChildren();
 if(!d.messages.length)root.append(textEl('p','Запитай про свої угоди, конкретну монету або роботу програми. Попередні розмови доступні в меню вище.'));
 for(const m of d.messages){
  const block=textEl('div','','message '+m.role),body=textEl('div','','body9');
  if(m.role==='assistant')block.append(textEl('div','AI','avatar'));
  body.append(textEl('p',m.text));
  for(const src of m.sources||[])body.append(link9(src),document.createElement('br'));
  if(m.role==='assistant'){
   const bar=textEl('div','','bar72 votes9');
   for(const [value,title] of [[1,'Корисно'],[-1,'Не допомогло']]){
    const b=button9(title,()=>readChat9('vote',{id:m.id,vote:m.vote===value?0:value}));
    b.setAttribute('aria-pressed',String(m.vote===value));bar.append(b)
   }
   bar.append(button9('Уточнити',()=>{
    $('note9').closest('details').open=true;
    if(!$('note9').value)$('note9').value='Уточнення до «'+(d.messages[d.messages.indexOf(m)-1]?.text||'').slice(0,200)+'» — ';
    $('note9').focus()
   }));
   if(m.created)bar.append(textEl('small',date(m.created)));body.append(bar)
  }
  block.append(body);root.append(block)
 }
 root.scrollTop=d.keep?old:root.scrollHeight
}
async function readChat9(action='read',extra={}){
 const seq=++chatSerial9;
 try{
  const d=await api('/api/assistant',{action,sid:sid9,...extra});
  if(seq!==chatSerial9)return;
  if(action==='note')$('note9').value='';
  renderChat9({...d,keep:['note','remove','vote'].includes(action)})
 }catch(e){toast(e.message,true)}
}
$('new9').onclick=()=>readChat9('new');
$('session9').onchange=()=>readChat9('read',{sid:+$('session9').value});
$('saveNote9').onclick=()=>readChat9('note',{text:$('note9').value});
$('detect9').onclick=async()=>{
 try{
  const d=await api('/api/assistant',{action:'models'});
  $('model9').replaceChildren(opt9('','Локальна база знань'),...d.models.map(m=>opt9(m,m)));
  set('modelInfo9',d.models.length?'Вибери модель для пояснень. Вона отримає питання, останні репліки й знайдені записи.':'Локальних моделей не знайдено. Доступний пошук у базі знань. Інструкція у START_HERE_UK.txt.')
 }catch(e){toast(e.message,true)}
};
async function ask(q){
 if(!q.trim()||chatPending)return;
 const sid=sid9;chatPending=true;++chatSerial9;
 $('chatInput').value='';$('chatInput').placeholder='Готую відповідь…';
 try{
  const d=await api('/api/chat',{text:q,sid,model:$('model9').value});
  if(sid===sid9){
   renderChat9(d);
   if($('speak').checked&&'speechSynthesis' in window){const u=new SpeechSynthesisUtterance(d.text);u.lang='uk-UA';speechSynthesis.speak(u)}
  }
 }catch(e){toast(e.message,true);if(!$('chatInput').value)$('chatInput').value=q}
 finally{chatPending=false;$('chatInput').placeholder='Напиши або скажи запитання…'}
}

function pairWithBinance13(symbol,caption,active){
 const cell=textEl('div','','pairLink13');
 const link=textEl('a',active?'Торгувати на Binance ↗':'На Binance ↗','binanceLink13');
 link.href='https://www.binance.com/uk-UA/futures/'+encodeURIComponent(symbol);
 link.target='_blank';link.rel='noopener noreferrer';
 link.setAttribute('aria-label','Відкрити '+symbol+' на Binance Futures у новій вкладці');
 cell.append(caption,link);
 return cell
}

// Display preferences never arm or modify an exchange session.
function readPref(key,fallback){
 try{return localStorage.getItem('brain.'+key)??fallback}catch{return fallback}
}
function savePref(key,value){
 try{localStorage.setItem('brain.'+key,String(value))}catch{toast('Браузер заборонив збереження налаштувань.',true)}
}
function validFloor(v){return Number.isInteger(v)&&v>=52&&v<=100?v:60}
let ranked151=false,rankFloor151=52;
for(let n=52;n<=100;n++)$('rankFloor151').append(opt9(n,n+'%'));
$('rankFloor151').value='52';
$('rankFloor151').onchange=()=>{
 rankFloor151=validFloor(Number($('rankFloor151').value));describeFeed();closePlot14();
 feed14=null;expires14=0;set('rows13','Оновлення…');refresh14()
};
function floor151(){return ranked151?rankFloor151:topFloor}
let topFloor=validFloor(Number(readPref('topFloor','60')));
for(let n=52;n<=100;n++)$('topFloor').append(opt9(n,n+'%'));
$('topFloor').value=String(topFloor);
set('alertFloor',topFloor+'%');
function describeFeed(){
 set('source14',ranked151?'Поточний прогноз від '+rankFloor151+'%. Місце та точність за історією для цієї пари й інтервалу. Рейтинг оновлюється і в архіві.':top14?'ТОП · усі пари з упевненістю AI від '+topFloor+'%. Спочатку найвищі оцінки.':'Звичайні · LONG або SHORT від 52% впевненості AI.')
}
$('topFloor').onchange=()=>{
 topFloor=validFloor(Number($('topFloor').value));
 $('topFloor').value=String(topFloor);savePref('topFloor',topFloor);
 set('alertFloor',topFloor+'%');describeFeed();
 closePlot14();dismissAlerts();feed14=null;expires14=0;set('rows13','Оновлення…');
 refresh14();pollAlerts()
};

// Both signal sources share the controls, chart and execution settings.
let top14=true,history14=false,minutes14=0,feed14=null,received14=0,expires14=0,seq14=0;
const frames14=[...document.querySelectorAll('#frames14 button')];
const press14=(b,on)=>b.setAttribute('aria-pressed',String(on));
function frame14(m){
 minutes14=m;
 frames14.forEach(b=>press14(b,+b.dataset.m===m));
 closePlot14();draw14()
}
function source14(top,ranked=false){
 ranked151=ranked;
 ++seq14;top14=top;history14=false;feed14=null;expires14=0;
 press14($('top14'),top&&!ranked);press14($('leaders151'),ranked);press14($('regular14'),!top);
 $('strict14').hidden=$('topFilters').hidden=!top||ranked;$('rankFilters151').hidden=!ranked;
 describeFeed();
 set('sync13','Оновлення…');set('rows13','');set('hint13','');
 set('now13','Активні');set('past13','Завершені');
 press14($('now13'),true);press14($('past13'),false);
 closePlot14();refresh14()
}
function prepare14(row){
 if(last11?.on||waiting11){$('tradeNav12').click();return}
 let symbol=row?.symbol||norm72($('search13').value.trim()).toUpperCase();
 if(symbol&&!symbol.endsWith('USDT'))symbol+='USDT';
 const m=row?.m||minutes14;
 if(!row&&symbol&&!feed14?.rows.some(x=>x.symbol===symbol&&(!m||x.m===m))){
    toast('Уточни пару в пошуку, вибери її в таблиці або очисти пошук для всіх пар.',true);return
 }
 reset151();
 $('source11').value=ranked151?'leaders':top14?'top':'regular';
 if(top14)$('threshold11').value=String(floor151());
 $('strict11').checked=top14&&!ranked151&&$('accurate13').checked;
 $('minutes11').value=String(row?.m||minutes14||0);$('symbol11').value=symbol;$('direction11').value=row?.side||$('side13').value;
 $('source11').onchange();$('tradeNav12').click();
 $('advanced155').open=!!symbol||!!row;set('action12','Вибрано '+scope14(cfg11())+'. Перевір ліміти. Запуск діє на наступні сигнали до вимкнення.')
}
function draw14(){
 if(!feed14)return;
 const now=feed14.now+performance.now()-received14,q=norm72($('search13').value.trim()),side=$('side13').value;
 const strict=top14&&!ranked151&&$('accurate13').checked;
 const rows=feed14.rows.filter(x=>(!top14||x.confidence>=floor151()/100)&&(!minutes14||x.m===minutes14)&&norm72(x.symbol).includes(q)&&
   (!side||side===x.side)&&(!strict||(x.n>=100&&x.h/x.n>=.70)));
 const active=rows.filter(x=>x.expires>now),past=rows.filter(x=>x.expires<=now).sort((a,b)=>b.created-a.created);
 const items=history14?past:active;
 expires14=active.length?Math.min(...active.map(x=>x.expires)):0;
 press14($('now13'),!history14);press14($('past13'),history14);
 set('now13','Активні · '+active.length);set('past13','Завершені · '+past.length);
 table72('rows13',['Пара / хв','Напрямок / AI','Від → до','Вхід, USDT','Take Profit','Stop Loss',history14?'Факт':'Дії'],
 items.map(x=>{
  const dir=textEl('b',x.side==='LONG'?'↑ LONG':'↓ SHORT',x.side==='LONG'?'up72':'down72');
  dir.append(textEl('small',ranked151?'Зараз · '+pct(x.confidence):pct(x.confidence)));
  if(ranked151)dir.append(textEl('small','#'+x.rank+' · Історія '+pct(x.h/x.n)+' / '+fmt(x.n)));
  const when=textEl('span','Від '+(history14?date(x.created):clock(x.created)));
  when.append(textEl('b','До '+clock(x.expires)));
  const pair=pairWithBinance13(x.symbol,pair72(x.symbol,x.m+' хв'),!history14);
  const controls=textEl('div',''),plot=textEl('button','Графік B / S','btn outline compact');
  plot.onclick=()=>openPlot14(x);controls.append(plot);
  if(history14)controls.append(textEl('small',x.hit==null?'Очікує факту':(x.hit?'Влучно ':'Хибно ')+signed(x.move)));
  else {
   const use=textEl('button',last11?.on?'Керувати':'Авто · '+x.side,'btn outline compact');
   use.title='Для наступних сигналів '+x.symbol+' · '+x.m+' хв · '+x.side;
   use.onclick=()=>prepare14(x);controls.append(use)
  }
  return [pair,dir,when,price72(x.entry),price72(x.tp),price72(x.sl),controls]
 }),history14?'Немає завершених сигналів':'Немає активних сигналів');
 set('hint13',history14?'До 300 останніх завершених сигналів'+(top14?' за добу':'')+'. Факт показує напрямок до закриття свічки.':
 'Вхід за попереднім закриттям. TP та SL на відстані 2 та 1 ATR за 14 свічками. Авто в рядку вибирає пару, напрямок і хвилини для наступних сигналів.');
}
async function refresh14(){
 if(tab!=='signals')return;
 const seq=++seq14;
 try{
  const d=await api(top14?'/api/signals/top?min='+floor151()+(ranked151?'&ranked=1':''):'/api/signals');
  if(seq!==seq14)return;
  feed14=d;received14=performance.now();set('sync13','Оновлено '+clock(d.now)+' · кожні 5 с');draw14()
 }catch(e){
  if(seq!==seq14)return;
  feed14=null;expires14=0;set('sync13','Немає свіжих даних');set('rows13','Не вдалося завантажити сигнали. '+e.message);
  set('now13','Активні');set('past13','Завершені')
 }
}
$('top14').onclick=()=>source14(true);$('regular14').onclick=()=>source14(false);
$('leaders151').onclick=()=>source14(true,true);
$('open13').onclick=()=>{
 $('search13').value='';$('side13').value='';frame14(0);
 document.querySelector('[data-tab="signals"]').click();source14(true,true)
};
$('now13').onclick=()=>{history14=false;closePlot14();draw14()};
$('past13').onclick=()=>{history14=true;closePlot14();draw14()};
frames14.forEach(b=>b.onclick=()=>frame14(+b.dataset.m));
$('search13').oninput=$('side13').onchange=$('accurate13').onchange=()=>{closePlot14();draw14()};
$('auto14').onclick=()=>{if(last11?.on)$('off11').click();else prepare14()};
setInterval(refresh14,5000);
setInterval(()=>{if(tab==='signals'&&expires14&&feed14.now+performance.now()-received14>=expires14)draw14()},400);

// Chart marks predictions for closed bars, never inferred fills.
let plot14=null,plotSeq14=0;
function closePlot14(){plot14=null;++plotSeq14;$('plot14').hidden=true}
$('closePlot14').onclick=closePlot14;
async function openPlot14(x){
 const seq=++plotSeq14;
 $('plot14').hidden=false;plot14=null;$('candles14').hidden=true;
 set('asset14',x.symbol+' · '+x.m+' хв');set('plotNote14','Завантажую свічки…');
 $('plot14').scrollIntoView({block:'nearest'});
 try{
  const d=await api('/api/signals/chart?symbol='+encodeURIComponent(x.symbol)+'&m='+x.m+'&source='+(top14?'top&min='+floor151():'regular'));
  if(seq!==plotSeq14)return;
  if(!d.bars.length){set('plotNote14','Немає закритих свічок.');return}
  plot14=d.bars;$('candles14').hidden=false;paint14();
  set('plotNote14','B та S позначають прогнози AI на закритих свічках. Виконання ордерів дивись у «ТОРГУВАТИ». Останнє закриття · '+date(plot14.at(-1)[0]+60000*x.m))
 }catch(e){if(seq===plotSeq14)set('plotNote14','Помилка графіка · '+e.message)}
}
function paint14(){
 if(!plot14||tab!=='signals')return;
 const canvas=$('candles14'),w=canvas.clientWidth,h=canvas.clientHeight,scale=window.devicePixelRatio||1;
 if(!w||!h)return;
 canvas.width=w*scale;canvas.height=h*scale;
 const c=canvas.getContext('2d');c.scale(scale,scale);
 const bars=plot14.slice(-Math.max(9,Math.min(44,Math.floor((w-85)/18))));
 const hi=Math.max(...bars.map(a=>a[2])),lo=Math.min(...bars.map(a=>a[3]));
 const step=(w-85)/bars.length,X=i=>9+(i+.5)*step,Y=p=>30+(hi-p)/(hi-lo||1)*(h-84);
 const line=(x,y,x2,y2,color)=>{c.strokeStyle=color;c.beginPath();c.moveTo(x,y);c.lineTo(x2,y2);c.stroke()};
 c.font='11px system-ui';c.fillStyle='#98a9be';
 for(let i=0;i<5;i++){
  const p=lo+(hi-lo)*i/4;
  line(6,Y(p),w-78,Y(p),'#243044');c.fillText(price72(p),w-73,Y(p)+4,70)
 }
 bars.forEach(([t,o,high,low,close],i)=>{
  const x=X(i),color=close>=o?'#2cd7a1':'#ff6076';
  line(x,Y(high),x,Y(low),color);c.fillStyle=color;
  c.fillRect(x-step*.29,Y(Math.max(o,close)),step*.58,Math.max(1,Math.abs(Y(o)-Y(close))));
  if(i%Math.ceil(bars.length/Math.max(2,Math.floor(w/100)))===0){c.fillStyle='#98a9be';c.fillText(clock(t).slice(0,5),x-10,h-5)}
 });
 c.save();c.beginPath();c.rect(4,8,w-80,h-36);c.clip();c.lineWidth=1.6;
 for(const n of [7,25]){
  c.beginPath();c.strokeStyle=n===7?'#f3bf4b':'#ba94ff';
  bars.forEach((a,i)=>{
   const end=plot14.length-bars.length+i+1;
   if(end>=n)c.lineTo(X(i),Y(plot14.slice(end-n,end).reduce((sum,b)=>sum+b[4],0)/n))
  });c.stroke()
 }
 c.restore();c.textAlign='center';c.font='bold 11px system-ui';
 bars.forEach((a,i)=>{
  if(!a[5])return;
  const buy=a[5]==='LONG',x=X(i),y=buy?Y(a[3])+14:Y(a[2])-14;
  c.fillStyle=buy?'#038766':'#d73355';c.beginPath();c.arc(x,y,8,0,Math.PI*2);c.fill();
  c.fillStyle='white';c.fillText(buy?'B':'S',x,y+4)
 })
}
window.addEventListener('resize',paint14);
source14(true);

// Timer values originate on the server and survive navigation.
function duration14(seconds){
 const t=Math.max(0,Math.floor(seconds));
 return [Math.floor(t/3600),Math.floor(t/60)%60,t%60].map(n=>String(n).padStart(2,'0')).join(':')
}
let timing14=false;
async function timer14(){
 if(tab!=='multi'||timing14)return;
 timing14=true;
 try{
  const t=await api('/api/timer');
  set('timer14',t.running?t.m+' хв · '+duration14(t.seconds):'Очікування');
  set('last14',t.last?'Останній цикл · '+t.last.m+' хв · '+t.last.outcome+' · '+duration14(t.last.seconds):'Ще немає завершених циклів')
 }catch{set('timer14','Немає зв’язку')}finally{timing14=false}
}
document.querySelector('[data-tab="multi"]').addEventListener('click',timer14);
timer14();setInterval(timer14,1000);

// Settings remains accessible even when all optional tabs are hidden.
const nav14=[...document.querySelectorAll('.nav')],pref14='brain.hiddenTabs.v1';
function menu14(hidden){
 const root=$('nav14');root.replaceChildren();
 function save(){
  try{localStorage.setItem(pref14,JSON.stringify(nav14.filter(b=>b.hidden).map(b=>b.dataset.tab)))}
  catch{toast('Браузер заборонив збереження меню.',true)}
 }
 for(const b of nav14){
  if(b.dataset.tab==='settings'){b.hidden=false;continue}
  const label=textEl('label','','toggle'),box=document.createElement('input');
  box.type='checkbox';b.hidden=hidden.includes(b.dataset.tab);box.checked=!b.hidden;
  box.onchange=()=>{b.hidden=!box.checked;save()};
  label.append(box,b.textContent.trim());root.append(label)
 }
 return save
}
$('gear14').onclick=()=>document.querySelector('[data-tab="settings"]').click();
$('restore14').onclick=()=>menu14([])();
let hidden14=[];
try{const saved=JSON.parse(localStorage.getItem(pref14));if(Array.isArray(saved))hidden14=saved}catch{}
const saveMenu14=menu14(hidden14);
if(hidden14.includes('settings'))saveMenu14();
if(hidden14.includes(tab))(nav14.find(b=>!b.hidden)||$('gear14')).click();

// A lightweight active-only query runs in every view. No credentials or order actions.
const popupOn=$('popupEnabled'),desktopOn=$('desktopEnabled');
const desktopAvailable='Notification' in window&&typeof window.Notification.requestPermission==='function';
popupOn.checked=readPref('popupOn','1')!=='0';
desktopOn.checked=desktopAvailable&&Notification.permission==='granted'&&readPref('desktopOn','0')==='1';
desktopOn.disabled=!desktopAvailable;
let alertSeq=0,alertBusy=false,popupTimeout=null,desktopNotice=null;
let seenTop=new Map();
try{seenTop=new Map(JSON.parse(sessionStorage.getItem('brain.topSeen')||'[]'))}catch{}
function noticeStatus(){
 set('alertStatus',!desktopAvailable?'Системні сповіщення недоступні в цьому браузері.':
  Notification.permission==='denied'?'Браузер заблокував сповіщення робочого столу. Перевір дозволи сайту.':
  desktopOn.checked?'Системні сповіщення ввімкнено.':'Для робочого столу потрібен дозвіл браузера.')
}
function dismissAlerts(){
 clearTimeout(popupTimeout);$('topPopup').hidden=true;
 if(desktopNotice){desktopNotice.close();desktopNotice=null}
}
function openTopAlerts(){
 dismissAlerts();
 $('search13').value='';$('side13').value='';$('accurate13').checked=false;
 frame14(0);document.querySelector('[data-tab="signals"]').click();
 $('signals').scrollIntoView?.({block:'start'})
}
$('dismissTop').onclick=dismissAlerts;
$('showTop').onclick=openTopAlerts;
popupOn.onchange=()=>{
 savePref('popupOn',popupOn.checked?'1':'0');
 if(!popupOn.checked)$('topPopup').hidden=true;
 pollAlerts()
};
desktopOn.onchange=async()=>{
 if(desktopOn.checked){
  try{
   if(!desktopAvailable||await Notification.requestPermission()!=='granted')desktopOn.checked=false
  }catch{desktopOn.checked=false}
 }
 if(!desktopOn.checked&&desktopNotice){desktopNotice.close();desktopNotice=null}
 savePref('desktopOn',desktopOn.checked?'1':'0');noticeStatus();pollAlerts()
};
function freshTop(rows,now){
 for(const [id,end] of seenTop)if(end<=now)seenTop.delete(id);
 const fresh=[];
 for(const a of rows){
  if(!(a.created<=now&&now<a.expires&&a.confidence>=topFloor/100&&['LONG','SHORT'].includes(a.side)))continue;
  const id=[a.symbol,a.m,a.expires].join('/');
  if(seenTop.has(id))continue;
  seenTop.set(id,a.expires);fresh.push(a)
 }
 if(fresh.length)try{sessionStorage.setItem('brain.topSeen',JSON.stringify([...seenTop]))}catch{}
 return fresh
}
function showAlerts(fresh,now){
 if(!fresh.length)return;
 dismissAlerts();
 const title='★ Сигнали ТОП · '+fresh.length;
 const head=a=>a.symbol+' · '+a.side+' · '+pct(a.confidence);
 const sub=a=>a.m+' хв · до '+clock(a.expires);
 const visible=fresh.slice(0,3);
 if(popupOn.checked){
  const root=$('popupRows');root.replaceChildren();set('popupTitle',title);
  for(const a of visible){
   const line=textEl('div','');
   line.append(textEl('b',head(a),a.side==='LONG'?'up72':'down72'),textEl('small',sub(a)+' · Вхід '+price72(a.entry)+' USDT'));
   root.append(line)
  }
  set('showTop',fresh.length>3?'Переглянути всі сигнали →':'Переглянути ТОП →');
  $('topPopup').hidden=false
 }
 if(desktopOn.checked&&document.hidden&&desktopAvailable&&Notification.permission==='granted'){
  try{
   desktopNotice=new Notification(title,{body:visible.map(a=>head(a)+' · '+sub(a)).join('\n'),tag:'brain-top'});
   desktopNotice.onclick=()=>{window.focus();openTopAlerts()}
  }catch{set('alertStatus','Браузер не зміг показати системне сповіщення.')}
 }
 popupTimeout=setTimeout(dismissAlerts,Math.min(14000,...visible.map(a=>a.expires-now)))
}
async function pollAlerts(){
 if(!popupOn.checked&&!desktopOn.checked){++alertSeq;alertBusy=false;return}
 const seq=++alertSeq,requested=topFloor,started=performance.now();
 alertBusy=true;
 try{
  const d=await api('/api/signals/top/active?min='+requested);
  if(seq!==alertSeq||requested!==topFloor||(!popupOn.checked&&!desktopOn.checked))return;
  if($('alertStatus').textContent.startsWith('Немає зв’язку'))noticeStatus();
  const now=d.now+performance.now()-started;
  showAlerts(freshTop(d.rows,now),now)
 }catch{
  if(seq===alertSeq)set('alertStatus','Немає зв’язку з програмою. Повторюю перевірку сигналів.')
 }finally{if(seq===alertSeq)alertBusy=false}
}
noticeStatus();pollAlerts();
setInterval(()=>{if(!alertBusy)pollAlerts()},5000);
document.addEventListener?.('visibilitychange',()=>{if(!document.hidden)pollAlerts()});

