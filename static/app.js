'use strict';
const app=document.getElementById('app'), editor=document.getElementById('editor');
const params=new URLSearchParams(location.search);
const room=(params.get('room')||'').toUpperCase();
let role=params.get('role')||(room?'player':'');
let s=null, online=false, offset=0, es=null, pending=false, info={address:location.origin}, toastTimer, selectedAvatar='◆', draft={}, draftTurn=null, editPack=null;
const avatars=['◆','▲','●','✦','■','⬡','✳','◈'];
const hasOwn=(obj,key)=>Object.prototype.hasOwnProperty.call(obj,key);
const E=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const player=id=>s?.players.find(p=>p.id===id);
const who=id=>player(id)?.name||'—';
const signed=n=>n>0?'+'+n:String(n);
const tokenKey=(r,code)=>'efir:'+r+':'+code;
function getToken(r=role,code=room){try{return sessionStorage.getItem(tokenKey(r,code))||(['player','tv','host','claim'].includes(r)?localStorage.getItem(tokenKey(r,code)):'')||''}catch{return ''}}
function setToken(r,code,t){try{sessionStorage.setItem(tokenKey(r,code),t);localStorage.setItem(tokenKey(r,code),t)}catch{}}
function clearToken(r,code=room){try{sessionStorage.removeItem(tokenKey(r,code));localStorage.removeItem(tokenKey(r,code))}catch{}}
function lastRoom(){try{return localStorage.getItem('efir:last-screen')||''}catch{return ''}}
function rememberRoom(code){try{localStorage.setItem('efir:last-screen',code)}catch{}}
function clearLastRoom(){try{localStorage.removeItem('efir:last-screen')}catch{}}
function url(r,code=room,origin=location.origin){return origin+'/?role='+r+(code?'&room='+encodeURIComponent(code):'')}
function joinUrl(){return info.address+'/?room='+room}
function qrUrl(){return '/api/qr?room='+encodeURIComponent(room)+'&address='+encodeURIComponent(info.address)}
function tvUrl(){return url('tv',room,info.address)}
function hostUrl(){return url('host',room,info.address)+'#'+encodeURIComponent(getToken('host'))}
function navigate(r,code){location.href=url(r,code)}
function brand(){return '<a class="brand" href="/"><span class="brandmark">↗</span> ЭФИР</a>'}
function header(extra=''){return '<header class="head">'+brand()+'<div class="status">'+(s?'<span class="badge mono">'+E(room)+'</span><span id="connection"><i class="dot '+(online?'':'off')+'"></i>'+ (online?'В сети':'Связь…')+'</span>':'')+extra+'</div></header>'}
function button(label,act,cls='',attrs=''){return '<button type="button" class="btn '+cls+'" data-act="'+act+'" '+attrs+'>'+label+'</button>'}
function act(label,cmd,cls='',attrs=''){return button(label,'command',cls,'data-cmd="'+cmd+'" '+attrs)}
function disabled(flag){return flag?' disabled':''}
function notify(message,error=false){if(editor.open){const msg=editor.querySelector('#editorStatus');if(msg){msg.textContent=message;msg.className='small '+(error?'negative':'positive');return}}const t=document.getElementById('toast');t.textContent=message;t.className='show'+(error?' error':'');clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.className='',4200)}
async function api(path,body){
  const res=await fetch(path,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined,cache:'no-store'});
  const data=await res.json();if(!res.ok)throw Error(data.error||'Ошибка сервера');return data;
}
async function sendAction(action,payload={}){
  if(pending||!s)return;
  if(s.paused&&role==='player'){notify('Игра на паузе.');return}
  if(!online){notify('Нет связи с сервером. Дождитесь переподключения.',true);render();return;}
  pending=true;
  const oldTurn=s.turn;
  try {await api('/api/action',{room,token:getToken(),turn:s.turn,action,...payload})}
  catch(e){notify(e.message,true)}
  finally{pending=false;if(s&&s.turn===oldTurn)render()}
}
function saveInputs(){
  for(const el of app.querySelectorAll('[data-draft]'))draft[el.dataset.draft]=el.value;
}
function receive(next){
  const old=s;
  if(old&&old.rev>next.rev)return;
  if(draftTurn!==next.turn){draft={};draftTurn=next.turn}
  else saveInputs();
  s=next;offset=Date.now()/1000-next.serverTime;online=true;
  if(role==='claim'){
    if(s.role==='host'){const token=getToken('claim');setToken('host',room,token);clearToken('claim');es?.close();location.replace(url('host',room));return}
    if(s.role!=='claimant'){clearToken('claim');es?.close();s=null;renderError('Запрос не принят','Вы можете отправить новый запрос с той же ссылки.',room?'/?room='+encodeURIComponent(room):'/');return}
  }
  if(role==='player'&&s.role!=='player'){clearToken('player');es?.close();s=null;renderJoin();notify('Участник удалён или сессия завершена.',true);return}
  if(role==='host'&&s.role!=='host'){clearToken('host');es?.close();s=null;renderError('Ведущий не назначен','Отправьте запрос на назначение ведущего и подтвердите его на большом экране.',room?'/?room='+encodeURIComponent(room):'/');return}
  if(role==='tv'&&getToken('tv')&&s.role!=='screen'){clearToken('tv');clearLastRoom()}
  // Keep the DOM stable on reconnect if the state didn't change.
  if(!old||old.rev!==next.rev||old.role!==next.role)render();
  else updateConnection();
}
function updateConnection(){const el=document.getElementById('connection');if(el)el.innerHTML='<i class="dot '+(online?'':'off')+'"></i>'+(online?'В сети':'Переподключение…')}
function connect(){
  const qs='?room='+encodeURIComponent(room)+'&token='+encodeURIComponent(getToken());
  if(!window.EventSource){poll(qs);return}
  es=new EventSource('/api/events'+qs);
  es.onmessage=e=>{try{receive(JSON.parse(e.data))}catch(err){console.error(err);notify('Ошибка отображения игры.',true)}};
  es.onerror=()=>{online=false;updateConnection();if(!s){api('/api/state'+qs).then(receive).catch(e=>{if(e.message.includes('не найдена')){es.close();clearToken(role);if(role==='tv')clearLastRoom();renderError('Комната не найдена','Проверьте код или создайте новую игровую комнату.',role==='tv'?'/?role=tv':'/?role=player')}})}};
}
let pollBusy=false;
function poll(qs){if(pollBusy)return;pollBusy=true;api('/api/state'+qs).then(receive).catch(e=>{online=false;updateConnection();if(!s)renderError('Нет соединения',e.message)}).finally(()=>{pollBusy=false;setTimeout(()=>poll(qs),400)})}
function renderError(title,message,back='/'){app.className='app';app.innerHTML=header()+'<section class="panel join"><h2>'+E(title)+'</h2><p class="muted">'+E(message)+'</p><a class="btn" href="'+E(back)+'">Вернуться</a></section>'}
function renderHome(){
  app.className='app';app.innerHTML=header()+'<section class="home"><div class="hero"><h1>ЭФИР<span>.</span></h1><p class="lead">Темы, вопросы, скорость реакции и неожиданные ставки. Один экран, вся компания.</p></div><div class="homecards">'+
    '<article class="panel homecard"><div class="homeicon">▣</div><div><h2>Большой экран</h2><p class="muted">Создать игровую комнату и показать QR-код на телевизоре.</p></div>'+button('Создать комнату','create','primary block')+'</article>'+
    '<article class="panel homecard"><div class="homeicon">●</div><div><h2>Подключиться</h2><p class="muted">Войти в игровую комнату.</p></div><a class="btn block" href="/?role=player">Присоединиться</a></article>'+
    '<article class="panel homecard"><div class="homeicon">✦</div><div><h2>Готовая комната</h2><p class="muted">Открыть уже созданную комнату на большом экране.</p></div><a class="btn block" href="/?role=tv">Открыть экран</a></article></div><p class="small muted">Все устройства должны быть в одной локальной сети. Интернет не нужен.</p></section>';
}
function renderTvSetup(){
  app.className='television';
  const recent=lastRoom();
  app.innerHTML=header(button('На весь экран','fullscreen','smallbtn ghost'))+'<section class="tv-start"><div class="hero"><h1>ЭФИР<span>.</span></h1><p class="lead">Создайте комнату. Все игроки подключатся по QR-коду. Ведущий не нужен.</p></div><div class="panel section tv-start-panel">'+button('Создать комнату','create','primary block tv-create')+
    (recent?'<a class="btn block" href="'+E(url('tv',recent))+'">Вернуться в комнату '+E(recent)+'</a>':'')+'<div class="rule"></div><form id="tvJoinForm" class="stack"><label class="field">Или откройте существующую комнату<input id="joinCode" class="roominput" maxlength="5" autocomplete="off" placeholder="ABCDE" required></label><button class="btn block" type="submit">Подключить экран</button></form></div></section>';
}
function renderJoin(){
  app.className='app playerapp';
  app.innerHTML=header()+'<section class="join panel"><h2>Войти в эфир</h2><p class="muted">'+(room?'Введите своё имя и присоединяйтесь.':'Введите код с телевизора и своё имя.')+'</p>'+
    '<form id="joinForm" class="stack"><label class="field">Код комнаты<input id="joinCode" class="roominput" maxlength="5" autocomplete="off" placeholder="ABCDE" required value="'+E(room)+'"></label>'+
    '<label class="field">Ваше имя<input id="joinName" autocomplete="nickname" maxlength="24" placeholder="Например, Артём" required></label><div class="field">Аватар игрока<div class="avatar-options">'+avatars.map(a=>'<button type="button" class="'+(a===selectedAvatar?'active':'')+'" data-act="avatar" data-avatar="'+E(a)+'">'+E(a)+'</button>').join('')+'</div></div>'+
    '<button class="btn primary block" type="submit">Войти в игру</button></form></section>';
}
function claimContent(){
  return '<section class="join panel"><span class="badge" style="justify-self:start">Ведущий</span><h2>Запрос отправлен</h2><p class="muted">Подтвердите своё имя на телевизоре. Панель ведущего откроется здесь автоматически.</p><div class="notice"><i class="dot"></i> Ожидаем подтверждения</div>'+button('Отменить запрос','cancel-host','ghost block')+'</section>';
}
function avatar(p){return '<span class="avatar" style="--accent:'+E(p.color)+'">'+E(p.avatar)+'</span>'}
function person(p,{controls=false,rank='',active=false,kick=false}={}){
  return '<div class="person '+(active?'active ':'')+(rank===1?'winner':'')+'" style="--accent:'+E(p.color)+'">'+(rank?'<span class="ranknum">'+rank+'</span>':'')+avatar(p)+'<span class="name" title="'+E(p.name)+'">'+E(p.name)+'</span><span class="score '+(p.score<0?'negative':'')+'">'+p.score+'</span>'+
    (controls?'<div class="scorebuttons">'+button('±','score','smallbtn','data-player="'+p.id+'" title="Изменить счёт"')+'</div>':'')+(kick?button('×','kick','smallbtn','data-player="'+p.id+'" title="Удалить игрока"'):'')+'</div>';
}
function listPlayers(options={}){return s.players.length?s.players.map(p=>person(p,{...options,active:s.responder===p.id||s.selector===p.id})).join(''):'<p class="empty">Пока никто не подключился.</p>'}
function ranks(){return '<div class="rank">'+[...s.players].sort((a,b)=>b.score-a.score).map((p,i,arr)=>person(p,{rank:arr.findIndex(x=>x.score===p.score)+1})).join('')+'</div>'}
function roundLabel(){return '<div class="roundlabel">Раунд '+s.round+' из '+s.roundCount+' · '+E(s.roundName)+'</div>'}
function board(interactive){
  const rows=Math.max(...s.board.map(c=>c.questions.length));
  return '<div class="board" style="--cols:'+s.board.length+';--rows:'+rows+'">'+s.board.map((cat,c)=>'<div class="category"><h3>'+E(cat.name)+'</h3>'+Array.from({length:rows},(_,q)=>{
    const question=cat.questions[q];if(!question)return '<div class="cell blank"></div>';
    if(!interactive)return '<div class="cell '+(question.used?'used':'')+'">'+(question.used?'—':question.value)+'</div>';
    return '<button class="cell '+(question.used?'used':'')+'" data-act="choose" data-category="'+c+'" data-question="'+q+'" '+disabled(question.used)+'>'+ (question.used?'—':question.value)+'</button>';
  }).join('')+'</div>').join('')+'</div>';
}
function timer(){
  if(s.paused)return '<div class="notice warn">Пауза</div>';
  if(!s.deadline)return '';
  return '<div class="timer"><div class="timerbar"><i id="timebar"></i></div><strong id="timer">--</strong></div>';
}
function updateTimer(){
  if(!s?.deadline)return;
  const t=document.getElementById('timer'),bar=document.getElementById('timebar');if(!t||!bar)return;
  const seconds=Math.max(0,s.deadline-(Date.now()/1000-offset));
  const dur=s.duration||(s.phase==='answering'?s.settings.answerSeconds:s.settings.buzzSeconds);
  t.textContent=Math.ceil(seconds)+' с';bar.style.width=Math.max(0,Math.min(100,seconds/dur*100))+'%';t.parentElement.classList.toggle('urgent',seconds<=5);
}
setInterval(updateTimer,200);
function media(q){if(!q.media)return '';const {type,src}=q.media;if(type==='image')return '<img class="media" alt="Изображение к вопросу" src="'+E(src)+'">';if(type==='video')return '<video class="media" controls playsinline preload="metadata" src="'+E(src)+'"></video>';if(type==='audio')return '<audio class="media" controls preload="metadata" src="'+E(src)+'"></audio>';return ''}
function lastNotice(){if(!s.last)return '';const p=s.last.player;return '<div class="notice '+(s.last.delta>0?'good':s.last.delta<0?'bad':'')+'">'+E(p?who(p)+': ':'')+E(s.last.message)+(s.last.delta?' · '+signed(s.last.delta):'')+'</div>'}
function phaseNotice(){
  if(s.phase==='reading')return s.auctionWinner?'Вопрос достался: '+who(s.auctionWinner):s.automatic?'Приготовьтесь отвечать':'Ведущий читает вопрос';
  if(s.phase==='buzz')return 'КНОПКА ОТКРЫТА';
  if(s.phase==='answering')return 'Отвечает: '+who(s.responder);
  if(s.phase==='checking')return 'Проверяет ответ: '+who(s.responder);
  if(s.phase==='reveal')return 'Правильный ответ';
  return '';
}
function questionView(showAnswer=false,allowMedia=true){
  const q=s.question;
  if(!q)return '';
  return '<div class="question"><div class="eyebrow">'+E(q.category)+' <span class="amount">'+q.value+'</span>'+(q.kind==='auction'?'<span class="badge">Аукцион</span>':'')+'</div><div class="qtext">'+E(q.text||'Вопрос откроется после ставок')+'</div>'+
    (allowMedia?media(q):'')+(phaseNotice()?'<div class="notice '+(s.phase==='buzz'?'good':'')+'">'+E(phaseNotice())+'</div>':'')+timer()+
    (showAnswer&&q.answer?'<div class="qanswer"><span class="small muted">Ответ</span><strong>'+E(q.answer)+'</strong>'+(q.note?'<p class="muted">'+E(q.note)+'</p>':'')+'</div>':'')+lastNotice()+'</div>';
}
function networkOptions(){
  return [...new Set([info.address,...(info.addresses||[])])].map((a,i)=>{
    const entry=(info.networks||[]).find(n=>n.address===a);
    const label=(entry?.label?entry.label+' · ':'')+a;
    return '<option value="'+E(a)+'" '+(a===info.address?'selected':'')+'>'+E(label)+'</option>';
  }).join('');
}
function lanHelp(){
  if(!info.addresses?.length)return '<div class="notice bad">Не найдена активная локальная сеть. Подключите ПК к Wi-Fi или Ethernet и перезапустите игру.</div>';
  if(info.firewall==='unconfirmed')return '<div class="notice warn">Доступ для телефонов не подтверждён Windows. Если QR не открывается, перезапустите игру и подтвердите запрос Windows.</div>';
  return '';
}
function connectionPanel(){
  return '<div class="stack"><div class="spread"><div><div class="small muted">Код комнаты</div><div class="roomcode">'+E(room)+'</div></div><span class="badge">'+s.players.length+' / 20</span></div><img class="qr" alt="QR-код для входа игрока" src="'+E(qrUrl())+'"><span class="url">'+E(joinUrl())+'</span>'+(info.addresses?.length>1?'<label class="field">Сетевой адрес<select id="lanAddress">'+networkOptions()+'</select></label>':'')+'<div class="row">'+button('Копировать приглашение','copy','smallbtn','data-copy="join"')+'<a class="btn smallbtn" href="'+E(tvUrl())+'" target="_blank" rel="noopener">Открыть ТВ ↗</a></div><span class="small muted">Для телевизора в другом браузере: '+E(tvUrl())+'</span><details><summary class="small muted">Перенести управление на телефон</summary><p class="small muted">Приватная ссылка ведущего. Не отправляйте её игрокам.</p>'+button('Копировать ссылку ведущего','copy','smallbtn','data-copy="host"')+'</details></div>';
}
function hostContent(){
  const phase=s.phase;
  if(phase==='lobby')return '<section class="split"><div class="panel section"><div><span class="badge">Лобби</span><h2 style="margin-top:10px">Подготовка игры</h2></div>'+connectionPanel()+'<div class="rule"></div><div class="spread"><div><h3>'+E(s.title)+'</h3><span class="small muted">'+s.roundCount+' раунд(а) · '+s.pack.rounds.reduce((n,r)=>n+r.categories.reduce((a,c)=>a+c.questions.length,0),0)+' вопросов</span></div>'+button('Редактор пакета','editor','smallbtn')+'</div><form id="settingsForm" class="stack"><div class="editorrow"><label class="field">Время на кнопку, сек.<input name="buzz" type="number" min="5" max="120" value="'+E(draft.buzz??s.settings.buzzSeconds)+'" data-draft="buzz"></label><label class="field">Время на ответ, сек.<input name="answer" type="number" min="5" max="120" value="'+E(draft.answer??s.settings.answerSeconds)+'" data-draft="answer"></label></div><button class="btn smallbtn" type="submit">Сохранить таймеры</button></form>'+act('Начать игру','start','primary block',disabled(!s.players.length))+'</div><aside class="panel section"><h2>Участники <span class="muted">'+s.players.length+'</span></h2><div class="playerlist">'+listPlayers({kick:true})+'</div></aside></section>';
  let main='';
  if(phase==='board')main=roundLabel()+'<div class="spread"><h2>Выбор вопроса</h2><div class="notice">Выбирает: '+E(who(s.selector))+'</div></div><div class="hostboard">'+board(true)+'</div><label class="field">Передать выбор<select id="selector">'+s.players.map(p=>'<option value="'+p.id+'" '+(p.id===s.selector?'selected':'')+'>'+E(p.name)+'</option>').join('')+'</select></label>';
  else if(phase==='auction')main=roundLabel()+'<h2>Аукцион · '+E(s.question.category)+'</h2><p class="muted">Игроки делают закрытые ставки от номинала '+s.auction.min+'. Нулевая ставка — пас. При равных ставках выигрывает первая принятая.</p><div class="playerlist">'+s.players.map(p=>'<div class="person">'+avatar(p)+'<span class="name">'+E(p.name)+'</span><strong>'+ (hasOwn(s.auction.bids,p.id)?(s.auction.bids[p.id]||'Пас'):'…')+'</strong></div>').join('')+'</div>'+act('Закрыть ставки','close_auction','primary block')+act('Пропустить','skip','ghost block');
  else if(['reading','buzz','answering','reveal'].includes(phase)){
    main=roundLabel()+questionView(true)+'<div class="host-actions">';
    if(phase==='reading')main+=act(s.auctionWinner?'Начать ответ':'Открыть кнопку','open','primary span')+act('Пропустить вопрос','skip','ghost span');
    if(phase==='buzz')main+=act('Закрыть без ответа','skip','warn span');
    if(phase==='answering')main+=act('✓ Верно','correct','primary')+act('× Неверно','wrong','danger')+act('Пропустить без штрафа','skip','ghost span');
    if(phase==='reveal')main+=act('На игровое поле →','continue','primary span');
    main+='</div>';
  } else if(phase==='round_end')main='<h2>Раунд завершён</h2>'+ranks()+act(s.round<s.roundCount?'Следующий раунд →':s.hasFinal?'Перейти к финалу →':'Завершить игру','next_round','primary block');
  else if(phase==='finished')main='<h2>Итоги игры</h2>'+ranks()+act('Новая партия','reset','primary block');
  else main=hostFinal();
  return '<section class="split"><div class="panel section">'+main+'</div><aside class="panel section"><div class="spread"><h2>Счёт</h2><span class="badge">'+s.players.length+'</span></div><div class="playerlist">'+listPlayers({controls:true})+'</div><a class="btn smallbtn" href="'+E(tvUrl())+'" target="_blank" rel="noopener">Открыть ТВ ↗</a><span class="small muted">Кнопка ± — ручная корректировка счёта.</span></aside></section>';
}
function hostFinal(){
  const f=s.final;
  if(s.phase==='final_bet')return '<h2>Финал · '+E(f.category)+'</h2><div class="notice">Ставка: от 0 до положительного счёта игрока.</div><div class="qanswer"><span class="muted small">Только ведущему</span><strong>'+E(f.text)+'</strong><p>'+E(f.answer)+'</p></div><div class="playerlist">'+s.players.map(p=>'<div class="person">'+avatar(p)+'<span class="name">'+E(p.name)+'</span><strong>'+(hasOwn(f.bets,p.id)?f.bets[p.id]:'…')+'</strong></div>').join('')+'</div>'+act('Открыть финальный вопрос','open_final','primary block')+'<p class="small muted">Не успевшие поставить получат ставку 0.</p>';
  if(s.phase==='final_answer')return '<h2>Финальный вопрос</h2><div class="qtext">'+E(f.text)+'</div><div class="qanswer"><span class="muted small">Ответ</span><strong>'+E(f.answer)+'</strong></div><div class="notice">Ответили '+f.answerSubmitted.length+' из '+s.players.length+'</div>'+act('Закрыть ответы','review_final','primary block');
  return '<h2>Проверка финала</h2><div class="qanswer"><span class="muted small">Правильный ответ</span><strong>'+E(f.answer)+'</strong></div><div class="final-grid">'+s.players.map(p=>'<div class="answerrow"><div class="spread"><strong>'+E(p.name)+'</strong><span class="muted">Ставка '+f.bets[p.id]+'</span></div><p>'+E(f.answers[p.id]||'Без ответа')+'</p>'+
  (hasOwn(f.judgments,p.id)?'<span class="'+(f.judgments[p.id]?'positive':'negative')+'">'+(f.judgments[p.id]?'✓ Верно':'× Неверно')+'</span>':'<div class="row">'+act('Верно','judge_final','primary smallbtn','data-player="'+p.id+'" data-correct="true"')+act('Неверно','judge_final','danger smallbtn','data-player="'+p.id+'" data-correct="false"')+'</div>')+'</div>').join('')+'</div>'+act('Показать результаты','finish','primary block',disabled(Object.keys(f.judgments).length!==s.players.length));
}
function presetPicker(){
  if(!s.presetOptions?.length)return '';
  return '<label class="field">Набор вопросов<select id="presetPicker">'+(!s.presetId?'<option value="" selected>Свой пакет</option>':'')+s.presetOptions.map(p=>'<option value="'+E(p.id)+'" '+(p.id===s.presetId?'selected':'')+'>'+E(p.title)+(p.played?' · сыграно':'')+'</option>').join('')+'</select></label>'+act('Другой случайный набор','random_preset','smallbtn block ghost');
}
function autoTvContent(){
  const manage=s.role==='screen', phase=s.phase;
  if(phase==='lobby'){
    const addressSelector=manage&&info.addresses?.length>1?'<label class="field tv-address">Сетевой адрес<select id="lanAddress">'+networkOptions()+'</select></label>':'';
    return '<section class="tv-lobby"><div class="section"><h1>'+E(s.title)+'</h1><div class="tventry"><img class="qr" alt="QR-код для входа в игру" src="'+E(qrUrl())+'"><div><p class="muted">Код комнаты</p><div class="roomcode">'+E(room)+'</div><p class="url">'+E(joinUrl())+'</p></div></div><p class="muted">Подключите телефоны к той же домашней сети и наведите камеру на QR-код.</p>'+addressSelector+lanHelp()+'</div><div class="panel section"><h2>Игроки · '+s.players.length+'</h2><div class="playerlist">'+listPlayers({kick:manage})+'</div>'+(manage?presetPicker()+act('Начать игру','start','primary block',disabled(!s.players.length))+'<details><summary>Настройки игры</summary><div class="stack">'+button('Редактор пакета','editor','smallbtn')+'<form id="settingsForm" class="stack"><div class="editorrow"><label class="field">Кнопка, сек.<input name="buzz" type="number" min="5" max="120" value="'+E(draft.buzz??s.settings.buzzSeconds)+'" data-draft="buzz"></label><label class="field">Ответ, сек.<input name="answer" type="number" min="5" max="120" value="'+E(draft.answer??s.settings.answerSeconds)+'" data-draft="answer"></label></div><button class="btn smallbtn" type="submit">Сохранить таймеры</button></form></div></details>':'<p class="muted">Ожидаем запуска игры.</p>')+'</div></section>';
  }
  let inner='';
  if(phase==='board')inner='<div class="spread"><div>'+roundLabel()+'<h1>'+E(s.title)+'</h1></div><div class="notice">Выбирает: '+E(who(s.selector))+'</div></div>'+timer()+board(false);
  else if(phase==='auction')inner='<section class="tv-question"><div class="question"><div class="eyebrow">'+E(s.question.category)+' · АУКЦИОН</div><div class="qtext">Сделайте ставки</div><div class="amount">Номинал '+s.auction.min+'</div><div class="notice">Ставки приняты: '+s.auction.submitted.length+' / '+s.players.length+'</div>'+timer()+'</div></section>';
  else if(['reading','buzz','answering','checking','reveal'].includes(phase)){
    const attempts=phase==='reveal'?(s.attempts||[]).map(a=>'<div class="attempt-row"><span>'+E(who(a.player))+' · '+(a.timedOut?'Время вышло':a.correct?'Верно':'Неверно')+'</span><strong class="'+(a.correct?'positive':'negative')+'">'+signed(a.delta)+'</strong></div>').join(''):'';
    inner='<section class="tv-question">'+questionView(phase==='reveal')+(attempts?'<div class="attempts">'+attempts+'</div>':'')+(phase==='reveal'&&manage?act('Дальше →','continue','smallbtn ghost'):'')+'</section>';
  }else if(phase==='round_end')inner='<section class="tv-question"><h1>Раунд завершён</h1>'+ranks()+timer()+'</section>';
  else if(phase==='finished'){
    const f=s.final;
    inner='<section class="tv-question"><h1>Итоги эфира</h1>'+ranks()+(f?'<div class="qanswer"><span class="small muted">Ответ на финальный вопрос</span><strong>'+E(f.answer)+'</strong></div><div class="attempts">'+s.players.map(p=>'<div class="attempt-row"><span>'+E(p.name)+' · '+(f.judgments[p.id]?'Верно':'Неверно')+'</span><strong class="'+(f.judgments[p.id]?'positive':'negative')+'">'+signed((f.bets[p.id]||0)*(f.judgments[p.id]?1:-1))+'</strong>'+'</div>').join('')+'</div>':'')+(manage?act('Новая партия','reset','primary'):'')+'</section>';
  }else if(phase==='final_review'){
    const f=s.final;
    inner='<section class="tv-question"><div class="question"><div class="eyebrow">ФИНАЛ · '+E(f.category)+'</div><div class="qanswer"><span class="small muted">Правильный ответ</span><strong>'+E(f.answer)+'</strong></div><div class="notice">Игроки проверяют свои ответы: '+f.judged.length+' / '+s.players.length+'</div>'+timer()+'</div></section>';
  }else{
    const f=s.final;
    inner='<section class="tv-question"><div class="question"><div class="eyebrow">ФИНАЛ · '+E(f.category)+'</div><div class="qtext">'+E(phase==='final_bet'?'Сделайте финальную ставку':f.text)+'</div><div class="notice">'+(phase==='final_bet'?'Ставки: '+f.betSubmitted.length:'Готовы: '+f.answerSubmitted.length)+' / '+s.players.length+'</div>'+timer()+'</div></section>';
  }
  return inner+(['finished','round_end'].includes(phase)?'':'<div class="tvscore">'+listPlayers()+'</div>')+'<div class="tv-footer">'+roundLabel()+'<span class="mono">'+E(room)+'</span></div>';
}
function tvContent(){
  if(s.automatic)return autoTvContent();
  if(s.phase==='lobby'){
    const manage=s.role==='screen';
    const requests=s.hostRequests||[];
    const addressSelector=manage&&info.addresses?.length>1?'<label class="field tv-address">Сетевой адрес<select id="lanAddress">'+networkOptions()+'</select></label>':'';
    const hostStatus=s.hostReady?'<div class="spread"><div><span class="small muted">Ведущий</span><h3 class="positive">'+E(s.hostName||'Подключён')+'</h3></div>'+(manage?button('Сменить','release-host','smallbtn ghost'):'')+'</div>':
      '<div class="stack"><h3>Ожидаем ведущего</h3><p class="small muted">Отсканируйте этот же QR-код и выберите «Стать ведущим».</p>'+
      (manage?requests.map(r=>'<div class="host-request"><strong>'+E(r.name)+'</strong><div class="row">'+button('Подтвердить','approve-host','primary smallbtn','data-request="'+E(r.id)+'"')+button('Отклонить','reject-host','smallbtn ghost','data-request="'+E(r.id)+'"')+'</div></div>').join(''):'')+'</div>';
    return '<section class="tv-lobby"><div class="section"><span class="badge" style="justify-self:start">Присоединяйтесь к игре</span><h1>'+E(s.title)+'</h1><div class="tventry"><img class="qr" alt="QR-код для входа игрока или ведущего" src="'+E(qrUrl())+'"><div><p class="muted">Код комнаты</p><div class="roomcode">'+E(room)+'</div><p class="url">'+E(joinUrl())+'</p></div></div><p class="muted">Наведите камеру телефона на QR-код и выберите роль.</p>'+addressSelector+'</div><div class="panel section">'+hostStatus+'<div class="rule"></div><h2>Игроки · '+s.players.length+'</h2><div class="playerlist">'+listPlayers()+'</div><p class="muted">'+(s.hostReady?'Ведущий начнёт игру, когда все будут готовы.':'Ожидаем подключения ведущего и игроков.')+'</p></div></section>';
  }
  let inner='';
  if(s.phase==='board')inner='<div class="spread"><div>'+roundLabel()+'<h1>'+E(s.title)+'</h1></div><div class="notice">Выбирает: '+E(who(s.selector))+'</div></div>'+board(false);
  else if(s.phase==='auction')inner='<section class="tv-question"><div class="question"><div class="eyebrow">'+E(s.question.category)+' · АУКЦИОН</div><div class="qtext">Сделайте ставки</div><div class="amount">Номинал '+s.auction.min+'</div><div class="notice">Ставки приняты: '+s.auction.submitted.length+' / '+s.players.length+'</div></div></section>';
  else if(['reading','buzz','answering','reveal'].includes(s.phase))inner='<section class="tv-question">'+questionView(s.phase==='reveal')+'</section>';
  else if(s.phase==='round_end')inner='<section class="tv-question"><h1>Раунд завершён</h1>'+ranks()+'</section>';
  else if(s.phase==='finished')inner='<section class="tv-question"><h1>Итоги эфира</h1>'+ranks()+(s.final?'<div class="qanswer"><span class="small muted">Ответ на финальный вопрос</span><strong>'+E(s.final.answer)+'</strong></div>':'')+'</section>';
  else{
    const f=s.final;
    inner='<section class="tv-question"><div class="question"><div class="eyebrow">ФИНАЛ · '+E(f.category)+'</div><div class="qtext">'+E(s.phase==='final_bet'?'Сделайте финальную ставку':f.text)+'</div><div class="notice">'+(s.phase==='final_bet'?'Ставки: '+f.betSubmitted.length:s.phase==='final_answer'?'Ответы: '+f.answerSubmitted.length:'Ведущий проверяет ответы')+(s.phase==='final_review'?'':' / '+s.players.length)+'</div></div></section>';
  }
  return inner+(s.phase==='finished'||s.phase==='round_end'?'':'<div class="tvscore">'+listPlayers()+'</div>')+'<div class="tv-footer"><span>'+roundLabel()+'</span><span class="mono">'+E(room)+'</span></div>';
}
function playerContent(){
  const me=player(s.me);if(!me)return '';
  let body='';
  const phase=s.phase;
  if(phase==='lobby')body='<div class="panel section"><span class="badge" style="justify-self:start">Лобби</span><h2>Вы в игре!</h2><p class="muted">Ожидайте запуска игры с телевизора.</p><div class="playerlist">'+listPlayers()+'</div></div>';
  else if(phase==='board')body='<div class="panel section">'+roundLabel()+'<h2>'+(s.selector===s.me?'Ваш ход':'Выбирает '+E(who(s.selector)))+'</h2>'+(s.selector===s.me?'<p class="muted small">Выберите тему и стоимость вопроса.</p>'+board(true):'<div class="notice">Следите за телевизором. Кнопка появится после выбора вопроса.</div>')+(s.automatic?timer():'')+'</div>';
  else if(phase==='auction'){
    const a=s.auction;
    body='<div class="panel section"><span class="badge">Аукцион</span><h2>'+E(s.question.category)+'</h2><p class="muted">Ставка от '+a.min+' до '+a.max+'. Победитель отвечает без кнопки.</p>'+
      (a.mine!==undefined&&a.mine!==null?'<div class="notice good">Ставка принята: '+(a.mine||'пас')+'</div>':'<form id="bidForm" class="stack"><label class="field">Ваша ставка<input type="number" name="value" min="'+a.min+'" max="'+a.max+'" value="'+E(draft.bid??a.min)+'" data-draft="bid" required></label><button class="btn primary" type="submit">Поставить</button>'+button('Пас','pass','ghost')+'</form>')+(s.automatic?timer():'')+'</div>';
  }else if(phase==='checking'){
    const own=s.responder===s.me;
    body='<div class="panel section"><div class="spread"><span class="badge">'+E(s.question.category)+'</span><span class="amount">'+s.question.value+'</span></div>'+timer()+
      (own?'<h2>Проверьте свой ответ</h2>'+answerReference(s.question)+judgmentButtons('self_judge',s.question.value):'<div class="notice">'+E(who(s.responder))+' сверяет ответ. Следите за телевизором.</div>')+'</div>';
  }else if(['reading','buzz','answering'].includes(phase)){
    const blocked=s.blocked.includes(s.me), can=phase==='buzz'&&!blocked&&!s.paused, own=s.responder===s.me;
    let label=can?'ОТВЕТИТЬ':own?'ВАШ ОТВЕТ':blocked?'ПОПЫТКА БЫЛА':phase==='answering'?'ОТВЕЧАЕТ '+E(who(s.responder)):'ОЖИДАЙТЕ';
    body='<div class="panel section"><div class="spread"><span class="badge">'+E(s.question.category)+'</span><span class="amount">'+s.question.value+'</span></div><div class="qtext" style="font-size:1.28rem">'+E(s.question.text)+'</div>'+timer()+
      (s.automatic&&own?'<div class="stack"><h2>Ваш ход!</h2><p class="muted">Ответьте вслух, затем сверяйтесь с правильным ответом. Не показывайте его другим игрокам.</p>'+act('Показать правильный ответ','show_answer','primary block selfcheck-show',disabled(s.paused))+'</div>':'<div class="buzzer-wrap"><button class="buzzer" data-act="buzz" '+disabled(!can)+'>'+label+'</button><p class="muted">'+(own?'Ответьте ведущему вслух.':can?'Нажмите первым, если знаете ответ.':blocked?'Вы уже отвечали на этот вопрос.':phase==='reading'?(s.automatic?'Кнопка откроется автоматически.':'Ведущий откроет кнопку.'):E(who(s.responder))+' отвечает.')+'</p></div>')+lastNotice()+'</div>';
  } else if(phase==='reveal')body='<div class="panel section">'+questionView(true,false)+'<p class="muted small">Ожидайте следующего вопроса.</p></div>';
  else if(phase==='round_end'||phase==='finished')body='<div class="panel section"><h2>'+(phase==='finished'?'Итоги игры':'Раунд завершён')+'</h2>'+ranks()+(s.automatic?timer():'')+'</div>';
  else body=playerFinal();
  return '<div class="mebar" style="--accent:'+E(me.color)+'">'+avatar(me)+'<div class="spacer"><div class="small muted">Ваш счёт</div><strong>'+E(me.name)+'</strong></div><span class="score">'+me.score+'</span></div>'+body;
}
function answerReference(q){
  return '<div class="qanswer selfcheck-reference"><span class="small muted">Правильный ответ</span><strong>'+E(q.answer)+'</strong>'+(q.note?'<p class="muted">'+E(q.note)+'</p>':'')+(q.aliases?.length?'<p class="small muted">Также: '+E(q.aliases.join(' · '))+'</p>':'')+'</div>';
}
function judgmentButtons(command,value){
  return '<div class="selfcheck-actions">'+act('✓ Правильно <span>+'+value+'</span>',command,'primary selfcheck-button','data-correct="true"'+disabled(s.paused))+act('✕ Неправильно <span>−'+value+'</span>',command,'danger selfcheck-button','data-correct="false"'+disabled(s.paused))+'</div>';
}
function playerFinal(){
  const f=s.final;
  if(s.phase==='final_bet')return '<div class="panel section"><span class="badge">Финал</span><h2>'+E(f.category)+'</h2>'+(f.myBet!==undefined&&f.myBet!==null?'<div class="notice good">Ваша ставка: '+f.myBet+'</div>':'<p class="muted">Поставьте от 0 до '+f.maxBet+'. При верном ответе ставка прибавится к счёту, при неверном — вычтется.</p><form id="finalBetForm" class="stack"><label class="field">Ставка<input type="number" name="value" min="0" max="'+f.maxBet+'" value="'+E(draft.finalbet??0)+'" data-draft="finalbet" required></label><button class="btn primary" type="submit">Подтвердить ставку</button></form>')+(s.automatic?timer():'')+'</div>';
  if(s.automatic&&s.phase==='final_answer')return '<div class="panel section"><h2>Финальный вопрос</h2><div class="qtext">'+E(f.text)+'</div>'+(f.myAnswer?'<div class="notice good">Ответ готов. Ждём остальных.</div>':'<p class="muted">Подумайте над ответом, не подсказывая другим. Когда определились, нажмите кнопку.</p>'+act('Ответ готов','final_answer','primary block',disabled(s.paused)))+timer()+'</div>';
  if(s.automatic&&s.phase==='final_review')return '<div class="panel section"><h2>Проверьте свой ответ</h2>'+answerReference(f)+(f.myJudgment!==null&&f.myJudgment!==undefined?'<div class="notice '+(f.myJudgment?'good':'bad')+'">'+(f.myJudgment?'Верно — ставка засчитана':'Неверно — ставка вычтена')+'</div>':judgmentButtons('final_self_judge',f.myBet||0))+timer()+'</div>';
  if(s.phase==='final_answer')return '<div class="panel section"><h2>Финальный вопрос</h2><div class="qtext">'+E(f.text)+'</div>'+(f.myAnswer!==undefined&&f.myAnswer!==null?'<div class="notice good">Ответ принят: '+E(f.myAnswer||'Без ответа')+'</div>':'<form id="finalAnswerForm" class="stack"><label class="field">Ваш ответ<textarea name="value" maxlength="500" data-draft="finalanswer" placeholder="Введите ответ">'+E(draft.finalanswer||'')+'</textarea></label><button class="btn primary" type="submit">Отправить ответ</button></form>')+(s.automatic?timer():'')+'</div>';
  return '<div class="panel section"><h2>Финал</h2><div class="notice good">Ведущий проверяет ответы.</div><p>Ваш ответ: '+E(f.myAnswer||'Без ответа')+'</p></div>';
}
function render(){
  if(!s)return;
  const oldActive=document.activeElement, focusKey=oldActive?.dataset?.draft;
  let selection=null;try{if(focusKey)selection=[oldActive.selectionStart,oldActive.selectionEnd]}catch{}
  const oldMedia=app.querySelector('video,audio');
  let oldMediaSrc=oldMedia?.getAttribute('src');
  app.className=role==='tv'?'television':['player','claim'].includes(role)?'playerapp':'app';
  const extra=role==='tv'?((s.automatic&&s.role==='screen'&&(s.deadline||s.paused)?act(s.paused?'Продолжить':'Пауза',s.paused?'resume':'pause','smallbtn ghost'):'')+button('На весь экран','fullscreen','smallbtn ghost')):'';
  app.innerHTML=header(extra)+(role==='tv'?tvContent():role==='host'?hostContent():role==='claim'?claimContent():playerContent());
  if(oldMedia&&oldMediaSrc){
    const fresh=app.querySelector('video,audio');
    if(fresh&&fresh.getAttribute('src')===oldMediaSrc)fresh.replaceWith(oldMedia);
  }
  if(focusKey&&!editor.open){const el=app.querySelector('[data-draft="'+focusKey+'"]');if(el){el.focus({preventScroll:true});try{if(selection)el.setSelectionRange(...selection)}catch{}}}
  updateTimer();
}
function copyText(text){
  if(navigator.clipboard&&window.isSecureContext)return navigator.clipboard.writeText(text).then(()=>notify('Ссылка скопирована')).catch(()=>prompt('Скопируйте ссылку',text));
  // HTTP LAN pages are not secure contexts on most phones.
  const input=document.createElement('textarea');input.value=text;input.style.position='fixed';input.style.opacity='0';document.body.append(input);input.select();
  let ok=false;try{ok=document.execCommand('copy')}catch{}input.remove();if(ok)notify('Ссылка скопирована');else prompt('Скопируйте ссылку',text);
}
function defaultQuestion(value=100){return {value,text:'',answer:'',kind:'normal'}}
function defaultCategory(){return {name:'Новая тема',questions:[defaultQuestion()]}}
function defaultRound(){return {name:'Новый раунд',categories:[defaultCategory()]}}
function editField(label,path,value,type='text',extra=''){return '<label class="field">'+label+(type==='textarea'?'<textarea data-path="'+path+'" '+extra+'>'+E(value??'')+'</textarea>':'<input type="'+type+'" data-path="'+path+'" value="'+E(value??'')+'" '+extra+'>')+'</label>'}
function editBtn(label,act,path='',cls='smallbtn'){return button(label,'edit-'+act,cls,'data-path="'+path+'"')}
function drawEditor(){
  let html='<div class="editorhead spread"><div><h2>Редактор пакета</h2><p class="small muted">Изменения вступят в силу после сохранения.</p></div>'+button('Закрыть','edit-close','smallbtn ghost')+'</div><div class="editorbody">'+editField('Название пакета','title',editPack.title)+'<div class="row">'+editBtn('Импорт JSON','import')+editBtn('Скачать JSON','export')+'<input type="file" id="importFile" accept=".json,application/json" hidden></div>';
  editPack.rounds.forEach((r,ri)=>{
    const rp='rounds.'+ri;
    html+='<div class="editorround"><div class="spread"><h3>Раунд '+(ri+1)+'</h3>'+editBtn('Удалить раунд','remove',rp,'smallbtn danger')+'</div>'+editField('Название раунда',rp+'.name',r.name);
    r.categories.forEach((c,ci)=>{
      const cp=rp+'.categories.'+ci;
      html+='<div class="editorcat"><div class="spread"><h3>Тема '+(ci+1)+'</h3>'+editBtn('Удалить тему','remove',cp,'smallbtn danger')+'</div>'+editField('Название темы',cp+'.name',c.name);
      c.questions.forEach((q,qi)=>{
        const qp=cp+'.questions.'+qi;
        html+='<details class="editorq" '+(q.text?'':'open')+'><summary>'+E(q.value)+' · '+E((q.text||'Новый вопрос').slice(0,70))+'</summary><div class="editorrow">'+editField('Стоимость',qp+'.value',q.value,'number','min="1" max="100000"')+'<label class="field">Тип<select data-path="'+qp+'.kind"><option value="normal" '+(q.kind!=='auction'?'selected':'')+'>Обычный</option><option value="auction" '+(q.kind==='auction'?'selected':'')+'>Аукцион</option></select></label></div>'+editField('Вопрос',qp+'.text',q.text,'textarea')+editField('Ответ',qp+'.answer',q.answer,'textarea')+editField('Допустимые варианты (через |)',qp+'.aliases',(q.aliases||[]).join(' | '))+editField('Комментарий (необязательно)',qp+'.note',q.note)+'<div class="editorrow"><label class="field">Медиа<select data-path="'+qp+'.media.type"><option value="">Нет</option>'+['image','video','audio'].map(t=>'<option value="'+t+'" '+(q.media?.type===t?'selected':'')+'>'+({image:'Картинка',video:'Видео',audio:'Аудио'}[t])+'</option>').join('')+'</select></label>'+editField('Путь к файлу',qp+'.media.src',q.media?.src,'text','placeholder="/media/photo.jpg"')+'</div>'+editBtn('Удалить вопрос','remove',qp,'smallbtn danger')+'</details>';
      });
      html+=editBtn('+ Вопрос','question',cp+'.questions')+'</div>';
    });
    html+=editBtn('+ Тема','category',rp+'.categories')+'</div>';
  });
  html+=editBtn('+ Раунд','round','rounds')+'<div class="editorround"><div class="spread"><h3>Финал</h3>'+editBtn(editPack.final?'Убрать финал':'+ Добавить финал','final')+'</div>'+(editPack.final?editField('Тема','final.category',editPack.final.category)+editField('Финальный вопрос','final.text',editPack.final.text,'textarea')+editField('Ответ','final.answer',editPack.final.answer,'textarea')+editField('Допустимые варианты (через |)','final.aliases',(editPack.final.aliases||[]).join(' | ')):'<p class="muted small">Финал отключён.</p>')+'</div></div><div class="editorfoot"><span class="small muted" id="editorStatus" role="status" aria-live="polite">Поля вопроса и ответа обязательны.</span>'+button('Применить пакет','edit-save','primary')+'</div>';
  editor.innerHTML=html;
}
function editGet(path){return path.split('.').reduce((obj,key)=>obj[key],editPack)}
function editSet(path,value){const keys=path.split('.');let obj=editPack;for(const k of keys.slice(0,-1)){if(!obj[k])obj[k]={};obj=obj[k]}obj[keys[keys.length-1]]=value}
function cleanEditor(){const pack=JSON.parse(JSON.stringify(editPack));for(const r of pack.rounds)for(const c of r.categories)for(const q of c.questions){if(!q.media?.type&&!q.media?.src)delete q.media;else if(!q.media?.type||!q.media?.src)throw Error('Для медиа укажите и тип, и путь к файлу.')}return pack}
function validShape(pack){return pack&&typeof pack==='object'&&typeof pack.title==='string'&&Array.isArray(pack.rounds)&&pack.rounds.every(r=>r&&typeof r.name==='string'&&Array.isArray(r.categories)&&r.categories.every(c=>c&&typeof c.name==='string'&&Array.isArray(c.questions)&&c.questions.every(q=>q&&typeof q.text==='string'&&typeof q.answer==='string'&&typeof q.value==='number')))}
function openEditor(){editPack=JSON.parse(JSON.stringify(s.pack));drawEditor();editor.showModal()}
editor.addEventListener('input',e=>{const el=e.target;if(el.dataset.path)editSet(el.dataset.path,el.dataset.path.endsWith('.aliases')?el.value.split('|').map(v=>v.trim()).filter(Boolean):el.type==='number'?Number(el.value):el.value)});
editor.addEventListener('change',async e=>{if(e.target.id!=='importFile')return;try{const file=e.target.files[0];if(!file)return;if(file.size>1024*1024)throw Error('Файл слишком большой');const pack=JSON.parse(await file.text());if(!validShape(pack))throw Error('Неизвестный формат пакета. Используйте JSON из редактора.');editPack=pack;drawEditor();notify('Пакет импортирован. Нажмите «Применить пакет».')}catch(err){notify(err.message,true)}});
async function editorAction(a,el){
  const path=el.dataset.path;
  if(a==='close'){if(confirm('Закрыть редактор без применения изменений?'))editor.close();return}
  if(a==='import'){document.getElementById('importFile').click();return}
  if(a==='export'){try{const blob=new Blob([JSON.stringify(cleanEditor(),null,2)],{type:'application/json'}),u=URL.createObjectURL(blob),a=document.createElement('a');a.href=u;a.download='efir-pack.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)}catch(e){notify(e.message,true)}return}
  if(a==='save'){try{await api('/api/action',{room,token:getToken(),action:'pack',pack:cleanEditor()});editor.close();notify('Пакет применён')}catch(e){notify(e.message,true)}return}
  const scroll=editor.scrollTop;
  if(a==='remove'){const keys=path.split('.');const i=Number(keys.pop());const arr=editGet(keys.join('.'));if(arr.length<=1){notify('Нельзя удалить последний элемент.',true);return}if(!confirm('Удалить этот элемент?'))return;arr.splice(i,1)}
  if(a==='round'){const arr=editGet(path);if(arr.length>=8)return notify('Максимум 8 раундов',true);arr.push(defaultRound())}
  if(a==='category'){const arr=editGet(path);if(arr.length>=8)return notify('Максимум 8 тем',true);arr.push(defaultCategory())}
  if(a==='question'){const arr=editGet(path);if(arr.length>=6)return notify('Максимум 6 вопросов',true);arr.push(defaultQuestion(Math.max(...arr.map(q=>q.value),0)+100))}
  if(a==='final'){if(editPack.final)delete editPack.final;else editPack.final={category:'Финал',text:'',answer:''}}
  drawEditor();editor.scrollTop=scroll;
}
document.addEventListener('click',async e=>{
  const el=e.target.closest('[data-act]');if(!el||el.disabled)return;
  const a=el.dataset.act;
  if(a.startsWith('edit-'))return editorAction(a.slice(5),el);
  if(a==='create'){
    el.disabled=true;try{const r=await api('/api/create',{mode:'auto'});setToken('tv',r.room,r.token);rememberRoom(r.room);location.href=url('tv',r.room)}catch(err){notify(err.message,true);el.disabled=false}
  }else if(a==='approve-host'||a==='reject-host'){sendAction(a==='approve-host'?'approve_host':'reject_host',{request:el.dataset.request})}
  else if(a==='release-host'){if(confirm('Сменить ведущего? Текущий ведущий потеряет доступ.'))sendAction('release_host')}
  else if(a==='cancel-host'){
    el.disabled=true;
    try{await api('/api/action',{room,token:getToken('claim'),turn:s.turn,action:'cancel_host'});clearToken('claim');es?.close();location.replace('/?room='+encodeURIComponent(room))}
    catch(err){notify(err.message,true);el.disabled=false}
  }
  else if(a==='avatar'){selectedAvatar=el.dataset.avatar;for(const x of app.querySelectorAll('.avatar-options button'))x.classList.toggle('active',x===el)}
  else if(a==='copy')copyText(el.dataset.copy==='host'?hostUrl():joinUrl());
  else if(a==='fullscreen'){try{if(document.fullscreenElement)await document.exitFullscreen();else if(document.documentElement.requestFullscreen)await document.documentElement.requestFullscreen();else notify('Используйте полноэкранный режим браузера')}catch{notify('Полноэкранный режим недоступен')}}
  else if(a==='choose')sendAction('choose',{category:Number(el.dataset.category),question:Number(el.dataset.question)});
  else if(a==='buzz'){el.disabled=true;el.textContent='ОТПРАВЛЕНО';if(navigator.vibrate)navigator.vibrate(40);sendAction('buzz')}
  else if(a==='command'){
    const cmd=el.dataset.cmd;const payload={};if(el.dataset.player)payload.player=el.dataset.player;if(el.dataset.correct)payload.correct=el.dataset.correct==='true';
    if(['close_auction','open_final','review_final'].includes(cmd)){const sub=cmd==='close_auction'?s.auction.submitted.length:cmd==='open_final'?s.final.betSubmitted.length:s.final.answerSubmitted.length;if(sub<s.players.length&&!confirm('Не все игроки отправили данные. Продолжить?'))return}
    if(cmd==='reset'&&!confirm('Начать новую партию с теми же игроками?'))return;
    if(cmd==='skip'&&!confirm('Закрыть вопрос без начисления очков?'))return;
    sendAction(cmd,payload);
  }else if(a==='kick'){if(confirm('Удалить игрока?'))sendAction('kick',{player:el.dataset.player})}
  else if(a==='score'){const raw=prompt('На сколько изменить счёт? Например 100 или -100','100');if(raw!==null&&raw.trim()!=='')sendAction('adjust',{player:el.dataset.player,delta:Number(raw)})}
  else if(a==='pass')sendAction('bid',{value:0});
  else if(a==='editor')openEditor();
});
document.addEventListener('submit',async e=>{
  const f=e.target;e.preventDefault();
  if(f.id==='joinForm'||f.id==='tvJoinForm'){
    const code=document.getElementById('joinCode').value.trim().toUpperCase();
    if(!/^[A-Z2-9]{5}$/.test(code))return notify('Введите пятизначный код комнаты.',true);
    if(f.id==='tvJoinForm'){navigate('tv',code);return}
    const asHost=false;
    const target=asHost?'host':'player';
    if(getToken(target,code)){navigate(target,code);return}
    if(asHost&&getToken('claim',code)){navigate('claim',code);return}
    const buttons=f.querySelectorAll('button[type=submit]');buttons.forEach(b=>b.disabled=true);
    try{
      const data={room:code,name:document.getElementById('joinName').value,avatar:selectedAvatar};
      const res=await api(asHost?'/api/request-host':'/api/join',data);
      const nextRole=asHost?'claim':'player';setToken(nextRole,code,res.token);location.href=url(nextRole,code);
    }catch(err){notify(err.message,true);buttons.forEach(b=>b.disabled=false)}
  }else if(f.id==='settingsForm'){sendAction('settings',{buzzSeconds:Number(f.elements.buzz.value),answerSeconds:Number(f.elements.answer.value)})}
  else if(f.id==='bidForm')sendAction('bid',{value:Number(f.elements.value.value)});
  else if(f.id==='finalBetForm')sendAction('final_bet',{value:Number(f.elements.value.value)});
  else if(f.id==='finalAnswerForm')sendAction('final_answer',{value:f.elements.value.value});
});
document.addEventListener('change',e=>{if(e.target.id==='selector')sendAction('selector',{player:e.target.value});if(e.target.id==='lanAddress'){info.address=e.target.value;render()}if(e.target.id==='presetPicker'&&e.target.value)sendAction('preset',{preset:e.target.value})});
document.addEventListener('input',e=>{if(e.target.dataset.draft)draft[e.target.dataset.draft]=e.target.value});
editor.addEventListener('cancel',e=>{e.preventDefault();if(confirm('Закрыть редактор без применения изменений?'))editor.close()});
(async()=>{
  if(room&&['host','player'].includes(role)&&location.hash.length>1){
    const t=decodeURIComponent(location.hash.slice(1));setToken(role,room,t);history.replaceState(null,'',location.pathname+location.search);
  }
  try{info=await api('/api/info')}catch{}
  if(!role){renderHome();return}
  if(!['tv','player','host','claim'].includes(role)){renderHome();return}
  if(role==='host'&&!room){renderError('Создайте игровую комнату','Нажмите «Создать игру» на главной странице.');return}
  if(role==='tv'&&!room){renderTvSetup();return}
  if(role==='player'&&room&&params.get('choose')==='1'){clearToken('claim');renderJoin();return}
  if(!room||(role==='player'&&!getToken())||(role==='claim'&&!getToken())){renderJoin();return}
  if(role==='host'&&!getToken()){renderError('Требуется ключ ведущего','Откройте приватную ссылку ведущего или создайте новую игровую комнату.');return}
  connect();
})();
