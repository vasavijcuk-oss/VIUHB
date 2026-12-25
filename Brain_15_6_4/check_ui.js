// Run with node tests/check_ui.js from the program folder. No network or browser.
const fs=require('fs'),assert=require('assert'),html=fs.readFileSync('static/index.html','utf8');
class El{
 constructor(){this.value='';this.type='';this.style={};this.dataset={};this.children=[];this.handlers=[];this.classList={toggle(){}}}
 append(...nodes){this.children.push(...nodes)}
 replaceChildren(...nodes){this.children=nodes}
 addEventListener(name,fn){if(name==='click')this.handlers.push(fn)}
 click(){if(this.onclick)this.onclick();for(const f of this.handlers)f()}
 setAttribute(k,v){this[k]=v}
 elem(){const a=new El();this.append(a);return a}
 insertRow(){return this.elem()}insertCell(){return this.elem()}createTHead(){return this.elem()}createTBody(){return this.elem()}
}
const els=Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],new El()]));
const nav=[...html.matchAll(/<button class="nav[^"]*"([^>]+)>(.*?)<\/button>/g)].map(m=>{
 const b=els[m[1].match(/id="([^"]+)"/)?.[1]]||new El();
 b.dataset.tab=m[1].match(/data-tab="([^"]+)"/)[1];b.textContent=m[2].replace(/<[^>]+>/g,'');return b
});
const frames=[0,1,3,5].map(m=>{const b=new El();b.dataset.m=String(m);return b});
const document={getElementById(i){assert(els[i],i);return els[i]},createElement(){return new El()},
 querySelectorAll(q){return q==='.nav'?nav:q==='#frames14 button'?frames:[]},
 querySelector(q){return nav.find(b=>q.includes('"'+b.dataset.tab+'"'))||new El()}};
const calls=[],posts=[];
const confirm=()=>true;
const window=new El(),setInterval=()=>{},fetch=(path,opts)=>{calls.push(path);if(opts?.body)posts.push(JSON.parse(opts.body));return new Promise(()=>{})};
let pref='["paper","settings"]';
const notices=[];
class Notification{
 static permission='granted';
 static requestPermission(){return Promise.resolve('granted')}
 constructor(title,opts){this.title=title;this.opts=opts;notices.push(this)}
 close(){this.closed=true}
}
window.Notification=Notification;
const preferences=new Map(),sessionStorage={getItem:()=>null,setItem(){}};
const localStorage={getItem:k=>k==='brain.hiddenTabs.v1'?pref:preferences.get(k),
 setItem:(k,v)=>{if(k==='brain.hiddenTabs.v1')pref=v;else preferences.set(k,v)}};
eval(fs.readFileSync('static/ui.js','utf8')+'\n('+test.toString()+')()');
function test(){
 const body=id=>$(id).children[0].children[1].children;
 const link=()=>body('rows13')[0].children[0].children[0].children[1];
 const settingsNav=nav.find(b=>b.dataset.tab==='settings');
 assert.equal($('nav14').children.length,9);
 assert(!settingsNav.hidden);
 assert.deepEqual(JSON.parse(pref),['paper']);
 assert(!$('nav14').children.some(l=>l.children[1]===settingsNav.textContent.trim()));
 assert(nav.find(b=>b.dataset.tab==='paper').hidden);
 for(const label of $('nav14').children){const box=label.children[0];box.checked=false;box.onchange()}
 assert.equal(JSON.parse(pref).length,9);
 assert(!JSON.parse(pref).includes('settings'));
 assert.deepEqual(nav.filter(b=>!b.hidden),[settingsNav]);
 settingsNav.click();assert.equal(tab,'settings');
 $('gear14').click();assert.equal(tab,'settings');
 $('restore14').click();assert(nav.every(b=>!b.hidden));assert.equal(pref,'[]');
 assert.equal(duration14(3671.23),'01:01:11');
 const signalsNav=nav.find(b=>b.dataset.tab==='signals');
 const signalsHtml=html.split('<section class="view" id="signals">')[1].split('</section>')[0];
 assert(!signalsHtml.includes('Найточніші пари'));
 assert(html.includes('Найточніші пари')&&els.pairs7);
 assert(signalsHtml.indexOf('id="top14"')<signalsHtml.indexOf('id="regular14"'));
 assert(top14&&!history14);
 signalsNav.click();assert.equal(calls.at(-1),'/api/signals/top?min=60');
 assert.equal($('top14')['aria-pressed'],'true');
 $('regular14').click();assert.equal(calls.at(-1),'/api/signals');
 $('past13').click();$('gear14').click();signalsNav.click();
 assert(top14&&!history14);assert.equal(calls.at(-1),'/api/signals/top?min=60');
 $('regular14').click();$('open13').click();assert(top14&&ranked151&&!history14);
 assert.equal(calls.at(-1),'/api/signals/top?min=52&ranked=1');
 $('top14').click();assert(!ranked151);
 const row={symbol:'BTCUSDT',m:5,side:'LONG',confidence:.78,h:102,n:130,rank:1,created:10000,expires:200000,entry:100,sl:99,tp:102};
 assert.equal(topFloor,60);assert.equal($('topFloor').children.length,49);
 assert.equal(validFloor(101),60);assert.equal(validFloor(52),52);
 $('threshold11').value='75';
 $('topFloor').value='57';$('topFloor').onchange();
 assert.equal(topFloor,57);assert.equal(readPref('topFloor'),'57');
 assert.equal($('threshold11').value,'75');
 assert(calls.includes('/api/signals/top?min=57'));
 assert(calls.includes('/api/signals/top/active?min=57'));
 assert.equal($('alertFloor').textContent,'57%');
 const low={...row,confidence:.57};
 const fresh=freshTop([low,{...row,expires:1000},{...row,side:'WAIT',m:3},{...row,symbol:'JUSDT',confidence:.5699}],15000);
 assert.equal(fresh.length,1);showAlerts(fresh,15000);
 assert.equal($('topPopup').hidden,false);assert.equal($('popupRows').children.length,1);
 assert.equal(freshTop([low],15001).length,0);
 assert.equal(freshTop([{...low,m:3}],15001).length,1);
 $('dismissTop').click();assert($('topPopup').hidden);
 assert.equal(notices.length,0);
 desktopOn.checked=true;document.hidden=true;
 showAlerts([row],15000);assert.equal(notices.length,1);assert(notices[0].opts.body.includes('BTCUSDT'));
 $('showTop').click();assert(notices[0].closed);assert.equal(tab,'signals');
 assert(top14);assert.equal(topFloor,57);assert.equal(minutes14,0);
 assert(!calls.some(path=>path.includes('/order')));
 document.hidden=false;desktopOn.checked=false;
 $('topFloor').value='60';$('topFloor').onchange();
 assert.equal(freshTop([{...low,symbol:'ETHUSDT'}],15002).length,0);
 assert.equal(freshTop([{...low,symbol:'ETHUSDT',confidence:.6}],15003).length,1);
 assert.equal(freshTop([{...low,symbol:'ETHUSDT',confidence:.6,expires:500000}],300000).length,1);
 $('threshold11').value='60';
 const sample={now:15000,total:3,leaders:[['BTCUSDT',5,130,102]],rows:[row,{...row,expires:14000,hit:true,move:.01}]};
 for(const top of [false,true]){
  signalsNav.click();$(top?'top14':'regular14').click();
  assert.equal(calls.at(-1),top?'/api/signals/top?min=60':'/api/signals');
  feed14=sample;received14=performance.now();draw14();
  assert.equal(body('rows13').length,1);assert.equal(link().target,'_blank');
  assert.equal(link().href,'https://www.binance.com/uk-UA/futures/BTCUSDT');
  const header=$('rows13').children[0].children[0].children[0].children;
  assert.deepEqual(header.map(h=>h.textContent),['Пара / хв','Напрямок / AI','Від → до','Вхід, USDT','Take Profit','Stop Loss','Дії']);
  const cells=body('rows13')[0].children.map(c=>c.children[0]);
  assert.equal(cells[0].children[0].children[0].textContent,'5 хв');
  assert.equal(cells[1].textContent,'↑ LONG');assert.equal(cells[1].children.length,1);
  assert.equal(cells[1].children[0].textContent,pct(.78));
  assert.equal(cells[2].textContent,'Від '+clock(row.created));assert.equal(cells[2].children[0].textContent,'До '+clock(row.expires));
  assert.deepEqual(cells.slice(3,6),['100','102','99']);
  assert.equal(cells[6].children[0].textContent,'Графік B / S');
  assert.equal(cells[6].children[1].textContent,'Авто · LONG');
  frames[1].click();assert.equal($('rows13').children[0].textContent,'Немає активних сигналів');
  frames[3].click();$('past13').click();assert.equal(link().textContent,'На Binance ↗');
  $('now13').click();assert.equal(link().textContent,'Торгувати на Binance ↗');
  body('rows13')[0].children[6].children[0].children[1].click();
  assert.equal(tab,'trade');const x=cfg11();assert.equal(x.symbol,'BTCUSDT');assert.equal(x.direction,'LONG');
  assert.equal(x.minutes,5);assert.equal(x.source,top?'top':'regular');if(top)assert.equal(x.threshold,60)
 }
 for(const m of [1,3,5]){
  frame14(m);feed14={...sample,rows:[{...row,m,side:'SHORT'}]};draw14();
  const cells=body('rows13')[0].children.map(c=>c.children[0]);
  assert.equal(cells[1].textContent,'↓ SHORT');assert.equal(cells[0].children[0].children[0].textContent,m+' хв');
  assert.equal(cells[6].children[1].textContent,'Авто · SHORT')
 }
 signalsNav.click();$('leaders151').click();frame14(5);
 feed14={...sample,rows:[{...row,confidence:.52,h:729,n:1000}]};received14=performance.now();draw14();
 const detail=body('rows13')[0].children[1].children[0].children;
 assert(detail[1].textContent.includes(pct(.729)));assert(detail[0].textContent.includes(pct(.52)));
 body('rows13')[0].children[6].children[0].children[1].click();
 assert.equal(cfg11().source,'leaders');assert.equal(cfg11().threshold,52);
 signalsNav.click();$('topFloor').value='55';$('topFloor').onchange();
 feed14=sample;received14=performance.now();draw14();
 body('rows13')[0].children[6].children[0].children[1].click();
 assert.equal(cfg11().source,'top');assert.equal(cfg11().threshold,55);
 assert.equal($('threshold11').min,52);
 $('floorButton151').click();assert.equal(cfg11().threshold,52);
 decisions151('log151',[['a',1,'BTCUSDT',1,'LONG',.53,65000,'нижче порога']]);
 assert.equal(body('log151')[6].children[0],'нижче порога');
 $('targetNet11').value='0.5';$('maxLossNet11').value='0.2';
 assert.equal(cfg11().targetNet,.5);assert.equal(cfg11().maxLossNet,.2);
 assert(scope14(cfg11()).includes('0.5 USDT'));
 assert($('targetNet6')&&$('maxLossNet6'));
 const config={...cfg11(),budget:10,margin:2,lev:5,slots:1,loss:.5};
 waiting11=false;
 render11({on:true,busy:false,env:'Mainnet',status:'on',config,account:{positions:[],balance:10,free:10,fees:0,pnl:0},events:[]});
 assert(!$('banner11').hidden&&$('controls11').disabled&&$('arm11').disabled);
 assert(! $('liveSlots1563').disabled);
 assert.equal(config.entryPause,60);
 assert(!$('livePause1564').disabled);
 $('livePause1564').value='30';$('livePause1564').oninput();assert(!$('applyPause1564').disabled);
 $('applyPause1564').click();assert.equal(posts.at(-1).action,'entryPause');assert.equal(posts.at(-1).entryPause,30);
 waiting11=false;
 render11({on:true,busy:false,env:'Mainnet',status:'on',config,account:{positions:[],balance:10,free:10,fees:0,pnl:0},events:[],entryDelay1564:{base:60,effective:120,remaining:50,reason:'Адаптивна пауза',blocked:true,orders:{10:{used:35,cap:50,local:2}}}});
 assert($('entryReason1564').textContent.includes('120 с'));
 assert($('entryTimer1564').textContent.includes('00:50'));
 assert($('orders1564').textContent.includes('35 / 50'));

 const optHtml=html.split('<select id="slots11">')[1].split('</select>')[0];
 assert.equal([...optHtml.matchAll(/<option /g)].length,21);
 $('liveSlots1563').value='0';$('liveSlots1563').onchange();
 assert(!$('applySlots1563').disabled);$('applySlots1563').click();
 assert.equal(posts.at(-1).action,'slots');assert.equal(posts.at(-1).slots,0);
 waiting11=false;
 const liveDemo={on:true,busy:false,env:'Mainnet',status:'on',config,account:{positions:[['BTCUSDT','LONG','0.1','100','101','2','2','0.1']],position_details:{BTCUSDT:{net:.09}},balance:10,free:8},events:[],manualClose1563:{BTCUSDT:'ticket'}};
 render11(liveDemo);
 const close=$('positions11').children[0].children[1].children.at(-1).children[0];
 assert.equal(close.textContent,'Закрити');assert(!close.disabled);close.click();
 assert.deepEqual(posts.at(-1),{action:'closePosition',symbol:'BTCUSDT',env:'Mainnet',ticket:'ticket'});
 waiting11=false;
 render11({...liveDemo,manualClose1563:{}});
 assert($('positions11').children[0].children[1].children.at(-1).children[0].disabled);
 render11({...liveDemo,account:{positions:[],balance:10,free:10},manualClose1563:{}});

 assert($('mode11').textContent.includes('BTCUSDT'));assert.equal($('auto14').textContent,'Вимкнути автоторгівлю');
 table3('positions11',['Пара','PnL'],[['A','+1'],['B','-1'],['C','0']],[1,-1,0],1);
 const colored=$('positions11').children[0].children;
 assert.equal(colored[1].className,'pnl-positive155');assert.equal(colored[2].className,'pnl-negative155');
 assert.equal(colored[3].className,'pnl-neutral155');
 assert(html.includes('<select id="minutes11"'));
 $('minutes11').value='0';assert.equal(cfg11().minutes,0);
 for(const m of [1,3,5]){$('minutes11').value=String(m);assert.equal(cfg11().minutes,m);preview11();assert.equal($('intervalTitle1561').textContent,'Фіксований інтервал · '+m+' хв')}
 $('minutes11').value='0';preview11();assert($('intervalTitle1561').textContent.includes('Авто AI'));
 $('exitMode11').value='fixed';preview11();assert($('gainLabel156').hidden&&$('dropLabel156').hidden);assert(!scope14(cfg11()).includes('SL/TP +'));
 render11({on:false,busy:false,env:null,status:'off',account:{},events:[]});
 assert($('banner11').hidden);
 render11({on:false,busy:false,env:null,status:'off',account:{},events:[],urgent:true,safety:'BTCUSDT · НЕ підтверджено'});
 assert(!$('urgent152').hidden&&$('urgent152').textContent.includes('BTCUSDT'));
 render11({on:false,busy:false,env:null,status:'off',account:{},events:[],urgent:false,safety:'Закриття підтверджено'});
 assert($('urgent152').hidden&&!$('phase152').hidden);
 $('main72').click();$('key72').value='example';$('secret72').value='example';$('validate72').click();
 assert.equal($('key72').value,'');assert.equal($('secret72').value,'');assert.equal($('secret72').type,'password');
 $('profitLive').checked=true;assert(cfg11().profitFilter);assert(scope14(cfg11()).includes('Фільтр AI'));
 $('group15').value='pairs';
 const demo={mode:'Paper',n:0,skips:0,pending:[],warm:30,local:5};
 draw15(demo);assert($('body15').hidden);
 draw15({...demo,n:1,win:0,net:-.04,fees:.05,avg:-.004,funding:0,eaten:1,
 pairs:[['BTCUSDT',1,0,-.04,-.004,.05]],recent:[['BTCUSDT',1,'LONG',5,1,1000,.01,.05,0,-.04,-.004,'Час',null,0,100,101,.7]]});
 assert(!$('body15').hidden);assert.equal(body('groups15')[0].children[0],'BTCUSDT');
 assert.equal(body('recent15')[2].children[0],'—');assert.equal($('eaten15').textContent,'1');
 console.log('UI OK');
}
