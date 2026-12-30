'use strict';
{
const $=i=>document.getElementById(i);
const L=['할 일','진행 중','검토','완료'];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const tab={get:k=>{try{return sessionStorage.getItem(k)||''}catch{return ''}},set:(k,v)=>{try{v?sessionStorage.setItem(k,v):sessionStorage.removeItem(k)}catch{}}};
/* S: 서버가 보낸 상태. U: 이 화면에만 있는 상태(d는 아직 보내지 않은 입력) */
let S=null, info=null, token=tab.get('token'), tm, sending=false;
const U={look:0,open:0,base:null,d:{},err:'',gone:0,sure:false};

const teacher=()=>S?.role==='teacher';
const card=i=>S.cards.find(c=>c.id===+i), of=g=>S.cards.filter(c=>c.g===g);
const groups=n=>Array.from({length:n},(_,i)=>i+1);
const pct=g=>{const a=of(g);return a.length?Math.round(a.filter(c=>c.st===3).length/a.length*100):0};
const say=m=>{$('toast').textContent=m;clearTimeout(tm);tm=setTimeout(()=>$('toast').textContent='',4000)};
const date=d=>{const[,m,n]=d.split('-');return `${+m}월 ${+n}일`};
const due=c=>!c.due?'마감일 없음':c.st<3&&c.due<S.today?`<span class="late">${date(c.due)} 마감 지남</span>`:c.st<3&&c.due===S.today?'<span class="late">오늘 마감</span>':date(c.due)+' 마감';
const bar=g=>{const a=of(g),n=a.length||1;return `<div class="bar" role="img" aria-label="${L.map((l,i)=>l+' '+a.filter(c=>c.st===i).length+'개').join(', ')}">${[3,2,1].map(s=>`<i class="s${s}" style="width:${a.filter(c=>c.st===s).length/n*100}%"></i>`).join('')}</div>`};
const fbDraft=c=>c.stuck?`막힌 부분을 알려 줘서 고마워요. '${c.t}'에서 지금 할 수 있는 가장 작은 일 하나를 골라 볼까요?`
  :c.st===2?`'${c.t}'을(를) 끝까지 해냈네요. 결과물에서 가장 중요한 부분이 무엇인지 한 문장을 덧붙이면 더 좋겠어요.`
  :`'${c.t}'을(를) 어떻게 진행하고 있는지 궁금해요. 다음에 할 일을 한 가지 적어 볼까요?`;
const ART='<svg viewBox="0 0 300 140" aria-hidden="true"><path d="M60 80a75 62 0 0 1 150 0q-19-15-37 0-19-15-38 0-19-15-38 0-18-15-37 0z" fill="#ffd23f"/><path d="M135 78v42q0 14 13 14t13-14" fill="none" stroke="#fff" stroke-width="6" stroke-linecap="round"/><path d="M245 22q11 17 0 23-11-6 0-23z" fill="#fff"/></svg>';
const error=()=>U.err?`<p class="err" role="alert">${esc(U.err)}</p>`:'';

function cardHTML(c){
  const can=teacher()||c.st<3, left=c.st>0&&can, right=c.st<(teacher()?3:2);
  return `<li class="card" draggable="${can}" data-c="${c.id}"><h3><button data-a="open" data-i="${c.id}">${esc(c.t)}</button></h3>
  <p class="meta">${esc(c.who||'담당 미정')}, ${due(c)}</p>
  ${c.stuck?`<p class="stuck">막혔어요: ${esc(c.stuck)}</p>`:''}
  ${c.steps.length?`<p class="note">단계 ${c.steps.filter(s=>s.ok).length}/${c.steps.length} 끝냄</p>`:''}
  ${c.req?`<p class="note">${teacher()?'단계 초안 확인 필요':'도움말을 선생님이 확인하는 중'}</p>`:''}
  ${c.link?'<p class="note">결과물 링크 있음</p>':''}${c.fb.length?`<p class="note">선생님 피드백 ${c.fb.length}개</p>`:''}
  ${left||right?`<div class="row mv">${left?`<button data-a="move" data-i="${c.id}" data-n="${c.st-1}">← ${L[c.st-1]}</button>`:''}${right?`<button data-a="move" data-i="${c.id}" data-n="${c.st+1}">${L[c.st+1]} →</button>`:''}</div>`:''}</li>`;
}
const lanes=g=>`<div class="lanes">${L.map((l,s)=>{const a=of(g).filter(c=>c.st===s);return `<div class="lane" data-l="${s}"><h2><span>${l}</span><span>${a.length}</span></h2><ul>${a.map(cardHTML).join('')||`<li class="empty">${s===3?'선생님이 확인한 과제가 여기에 모여요.':'카드가 없어요.'}</li>`}</ul></div>`}).join('')}</div>`;
const back=()=>U.gone?'<button id="b-back" data-a="restore">삭제 취소</button>':'';
const adder=()=>`<form class="row add" data-f="add"><input id="a-t" aria-label="새 과제 이름" placeholder="새 과제 이름" maxlength="60" autocomplete="off" required><button class="pri">카드 추가</button></form>`;
const head=(t,p,r)=>`<header><div class="in">${ART}<div><h1>${esc(t)}</h1><p>${p}</p></div>${r}</div></header>`;
const prog=g=>`<div class="prog"><span class="big">${pct(g)}%</span> 완료${bar(g)}</div>`;

function door(){
  if(!info)return '<main class="in"><p>불러오는 중이에요.</p></main>';
  const T=location.hash==='#teacher';
  if(T&&!info.ready)return head('수업 준비하기','이 컴퓨터에서 한 번만 설정하면 됩니다.','')+(info.local?`<main class="in"><form class="join" data-f="setup">
  <label>수업 이름 <input id="k-title" maxlength="40" placeholder="예: 우리 동네 빗물 지도" autocomplete="off" required></label>
  <label>모둠 수 <select id="k-groups">${groups(10).map(g=>`<option value="${g}" ${g===5?'selected':''}>${g}개</option>`).join('')}</select></label>
  <label>교사 비밀번호 (8자 이상) <input id="k-pass" type="password" minlength="8" maxlength="100" autocomplete="new-password" required></label>
  <p class="meta">다른 곳에서 쓰지 않는 비밀번호로 정해 주세요. 잊으면 화면에서 되찾을 수 없습니다.</p>
  <label class="chk"><input id="k-sample" type="checkbox" checked><span>모둠마다 예시 과제 5개 넣고 시작하기</span></label>${error()}<button class="pri">수업 만들기</button></form></main>`
  :'<main class="in"><p>처음 설정은 서버를 켠 컴퓨터에서 http://localhost 주소로 열어 주세요.</p></main>');
  if(T)return head('선생님 들어가기',esc(info.title),'')+`<main class="in"><form class="join" data-f="login"><label>교사 비밀번호 <input id="k-pass" type="password" maxlength="100" autocomplete="current-password" required></label>${error()}<button class="pri">들어가기</button><p><a href="#">학생으로 들어가기</a></p></form></main>`;
  if(!info.ready)return head('아직 준비 중이에요','선생님이 수업을 만들면 들어올 수 있어요.','')+'<main class="in"><p><a href="#teacher">선생님 화면 열기</a></p></main>';
  return head('수업에 들어가기','선생님이 알려 준 수업 코드를 입력하세요. 실명 대신 별명을 써 주세요.','')+`<main class="in"><form class="join" data-f="join"><label>수업 코드 <input id="j-code" autocomplete="off" autocapitalize="characters" maxlength="20" required></label>
  <label>모둠 <select id="j-g">${groups(info.groups).map(g=>`<option value="${g}">${g}모둠</option>`).join('')}</select></label>
  <label>별명 <input id="j-nick" maxlength="10" autocomplete="off" required></label>${error()}<button class="pri">들어가기</button><p><a href="#teacher">선생님 화면 열기</a></p></form></main>`;
}
function student(){
  return head(S.title,`${S.g}모둠, ${esc(S.nick)}`,prog(S.g))+`<main class="in"><div class="row sp">${adder()}<div class="row">${back()}<button id="b-leave" data-a="leave">수업 나가기</button></div></div>${lanes(S.g)}</main>`;
}
function teach(){
  if(U.look){const m=S.members[U.look]||[];
    return head(`${U.look}모둠 보드`,m.length?m.map(esc).join(', '):'아직 들어온 학생이 없어요.',prog(U.look))+`<main class="in"><div class="row sp">${adder()}<div class="row">${back()}<button id="b-all" data-a="look" data-i="0">← 전체 모둠</button></div></div>${lanes(U.look)}</main>`}
  const st=S.cards.filter(c=>c.stuck&&c.st<3), rv=S.cards.filter(c=>c.st===2), rq=S.cards.filter(c=>c.req);
  const mini=(c,x,b)=>`<li class="card"><h3>${esc(c.t)}</h3><p class="meta">${c.g}모둠 ${esc(c.who)}</p>${x}<div class="row mv">${b}</div></li>`;
  return head(S.title,`막힌 과제 ${st.length}개, 확인할 결과물 ${rv.length}개가 있어요.`,`<div><p>수업 코드</p><span class="big">${esc(S.code)}</span></div>`)+`<main class="in">
  <p class="addr">학생 접속 주소: ${S.urls.length?S.urls.map(u=>`<b>${esc(u)}</b>`).join(' 또는 '):'이 컴퓨터에서만 열려 있어요.'}</p>
  <section><div class="row sp"><h2>모둠별 진행 상황</h2><div class="row">${back()}<button id="b-leave" data-a="leave">로그아웃</button></div></div>
  <div class="row key"><span><i class="s3"></i>완료</span><span><i class="s2"></i>검토</span><span><i class="s1"></i>진행 중</span><span><i class="todo"></i>할 일</span></div>
  ${groups(S.groups).map(g=>{const k=of(g).filter(c=>c.stuck&&c.st<3).length;return `<div class="grp"><b>${g}모둠</b>${bar(g)}<span class="meta">완료 ${of(g).filter(c=>c.st===3).length}/${of(g).length}, 학생 ${(S.members[g]||[]).length}명${k?`, <span class="late">막힘 ${k}</span>`:''}</span><button data-a="look" data-i="${g}" aria-label="${g}모둠 보드 보기">보드 보기</button></div>`}).join('')}</section>
  <div class="cols"><section class="box"><h2>막힌 과제</h2><ul>${st.map(c=>mini(c,`<p class="stuck">${esc(c.stuck)}</p>`,`<button data-a="open" data-i="${c.id}">피드백 쓰기</button>`)).join('')||'<li class="empty">막힌 과제가 없어요.</li>'}</ul></section>
  <section class="box"><h2>확인할 결과물</h2><ul>${rv.map(c=>mini(c,c.link?`<p><a href="${esc(c.link)}" target="_blank" rel="noopener noreferrer">결과물 열기</a></p>`:'<p>결과물 링크 없음</p>',`<button data-a="open" data-i="${c.id}">피드백</button><button class="pri" data-a="move" data-i="${c.id}" data-n="3">완료 확인</button>`)).join('')||'<li class="empty">기다리는 결과물이 없어요.</li>'}</ul></section>
  <section class="box"><h2>단계 초안 확인</h2><ul>${rq.map(c=>mini(c,'<p>과제를 단계로 나누는 도움을 요청했어요.</p>',`<button data-a="open" data-i="${c.id}">초안 확인하기</button>`)).join('')||'<li class="empty">확인할 초안이 없어요.</li>'}</ul></section></div>
  <section><h2>모든 모둠에 과제 추가</h2><form class="row add" data-f="all"><input id="t-all" aria-label="모든 모둠에 줄 과제 이름" placeholder="예: 활동 소감 쓰기" maxlength="60" autocomplete="off" required><button class="pri">${S.groups}개 모둠에 추가</button></form></section>
  <section><h2>수업 관리</h2><p>새 코드를 만들면 들어와 있는 학생이 모두 나가고, 새 코드로 다시 들어와야 합니다. 보드 내용은 남습니다.</p><div class="row"><button id="b-code" data-a="code">새 수업 코드 만들기</button>${U.sure?'<button id="b-clear2" class="bad" data-a="clear">카드와 별명을 모두 지우기 (되돌릴 수 없음)</button><button id="b-no" data-a="unsure">취소</button>':'<button id="b-clear" data-a="sure">수업 자료 모두 지우기</button>'}</div></section></main>`;
}
function detail(c){
  const T=teacher(), lock=!T&&c.st===3, dis=lock?'disabled':'';
  const who=[...new Set([...(S.members[c.g]||[]),c.who])].filter(Boolean);
  return `<div class="dlg"><div class="row"><h2 id="dt">${esc(c.t)}</h2><button data-a="close" id="d-x">닫기</button></div><p class="meta">${c.g}모둠, ${L[c.st]}</p>
  <form data-f="save" class="pane"><label>과제 이름 <input id="c-t" value="${esc(c.t)}" maxlength="60" autocomplete="off" required ${dis}></label>
  <div class="two"><label>담당 <select id="c-who" ${dis}><option value="">담당 미정</option>${who.map(n=>`<option ${n===c.who?'selected':''}>${esc(n)}</option>`).join('')}</select></label><label>마감일 <input id="c-due" type="date" value="${esc(c.due)}" ${dis}></label></div>
  <label>결과물 링크 <input id="c-link" inputmode="url" placeholder="https://" maxlength="500" autocomplete="off" value="${esc(c.link)}" ${dis}></label>
  ${c.link?`<p><a href="${esc(c.link)}" target="_blank" rel="noopener noreferrer">제출한 결과물 열기</a></p>`:''}
  <label>막힌 점 <input id="c-stuck" placeholder="막힌 점이 있으면 적어 주세요" maxlength="100" autocomplete="off" value="${esc(c.stuck)}" ${dis}></label>
  ${error()}${lock?'<p class="meta">완료 확인을 받은 과제라 고칠 수 없어요.</p>':`<div class="row"><button class="pri">저장</button><button type="button" data-a="del" data-i="${c.id}">카드 삭제</button></div>`}</form>
  ${c.steps.length?`<section class="pane"><h3>작은 단계</h3>${c.steps.map((s,i)=>`<label class="chk"><input type="checkbox" id="s-${i}" data-s="${i}" ${s.ok?'checked':''} ${dis}><span>${esc(s.t)}</span></label>`).join('')}</section>`:''}
  ${!T&&!lock?`<section class="pane"><h3>단계 나누기 도우미</h3>${c.req?'<p>선생님이 도움말을 확인하고 있어요. 확인이 끝나면 여기에 단계가 나타나요.</p>':`<p>과제가 크게 느껴지면 작은 단계로 나누는 도움을 받을 수 있어요. 선생님이 먼저 확인해요.</p><div><button data-a="ask" data-i="${c.id}">단계 나누기 요청</button></div>`}</section>`:''}
  ${T&&c.req?`<form class="pane" data-f="req"><h3>단계 초안</h3><p class="meta">아직 학생에게 보이지 않아요. 한 줄이 한 단계입니다. 실제 AI가 아닌 예시 문구입니다.</p><textarea id="r-t" rows="5" maxlength="1000" aria-label="단계 초안" required>${esc(c.req)}</textarea><div class="row"><button class="pri">학생에게 보내기</button><button type="button" data-a="drop" data-i="${c.id}">보내지 않기</button></div></form>`:''}
  <section class="pane"><h3>선생님 피드백</h3>${c.fb.length?`<ul>${c.fb.map(f=>`<li class="card">${esc(f)}</li>`).join('')}</ul>`:'<p class="meta">아직 피드백이 없어요.</p>'}
  ${T?`<form data-f="fb" class="fb"><textarea id="f-t" maxlength="500" aria-label="피드백 내용" placeholder="학생에게 보낼 피드백" required></textarea><div class="row"><button class="pri">피드백 보내기</button><button type="button" data-a="fbai" data-i="${c.id}">예시 문구 넣기</button></div></form>`:''}</section>
  ${T&&c.st===2?`<div class="row"><button class="pri" data-a="move" data-i="${c.id}" data-n="3">완료 확인</button><button data-a="move" data-i="${c.id}" data-n="1">다시 해 보기</button></div>`:''}</div>`;
}
function draw(){
  const f=document.activeElement, id=f?.id, sel=f?.dataset?.a&&`[data-a="${f.dataset.a}"][data-i="${f.dataset.i}"]`;
  let a=null,b=null;try{a=f.selectionStart;b=f.selectionEnd}catch{}
  $('app').innerHTML=!S?door():teacher()?teach():student();
  document.title=S?S.title+' 보드':'모둠 프로젝트 보드';
  const D=$('dlg'), c=S&&U.open&&card(U.open), y=D.scrollTop;
  if(U.open&&!c&&S)say('이 카드를 다른 사람이 지웠어요.');
  if(c){D.innerHTML=detail(c);if(!D.open)D.showModal();D.scrollTop=y}else{shut();if(D.open)D.close();D.innerHTML=''}
  for(const k in U.d){const e=$(k);if(e)e.type==='checkbox'?e.checked=U.d[k]:e.value=U.d[k]}
  const r=c?D:document, to=(id&&$(id))||(sel&&r.querySelector(sel));
  if(to&&r.contains(to)){to.focus({preventScroll:true});if(a!=null)try{to.setSelectionRange(a,b)}catch{}}
  dirty=false;
}
const clear=p=>{for(const k in U.d)if(k.startsWith(p))delete U.d[k]};
function shut(){U.open=0;U.base=null;if(S)U.err='';['c-','r-','f-'].forEach(clear)}

/* ---- 서버와 주고받기 ---- */
async function api(path,body){
  const stop=new AbortController(),t=setTimeout(()=>stop.abort(),10000);
  try{
    const r=await fetch('/api/'+path,{method:body?'POST':'GET',signal:stop.signal,headers:{...(body&&{'Content-Type':'application/json'}),...(token&&{Authorization:'Bearer '+token})},body:body&&JSON.stringify(body)});
    const j=await r.json();
    $('net').hidden=true;
    if(!r.ok)throw Object.assign(new Error(j.error),{status:r.status});
    return j;
  }catch(e){if(!e.status){$('net').hidden=false;e=Object.assign(new Error('서버에 연결하지 못했어요. 잠시 뒤 다시 해 주세요.'),{status:0})}throw e}
  finally{clearTimeout(t)}
}
function out(m){token='';tab.set('token','');S=null;U.look=0;U.gone=0;U.sure=false;shut();U.d={};if(m)say(m)}
async function pull(){
  if(!token){if(!info||!info.ready){const j=await api('info');if(JSON.stringify(j)!==JSON.stringify(info)){info=j;dirty=true}}return}
  const mine=token;
  try{const j=await api('state?v='+(S?S.v:''));if(token===mine&&!j.same&&(!S||j.v>=S.v||j.role!==S.role)){S=j;dirty=true}}
  catch(e){if(e.status===401&&token===mine){out('수업에서 나왔어요. 다시 들어와 주세요.');info=null;dirty=true;return pull()}throw e}
}
/* 성공하면 true. 실패하면 쓰던 내용을 남긴 채 이유를 보여 준다. */
async function send(path,body,done,form){
  if(sending)return false;
  sending=true;let ok=false;
  try{await api(path,body);ok=true;U.err=''}
  catch(e){if(e.status===401){out('수업에서 나왔어요. 다시 들어와 주세요.');info=null}else if(form)U.err=e.message;else say(e.message)}
  sending=false;
  if(ok&&done)done();
  await pull().catch(()=>{});
  draw();return ok;
}
async function enter(path,body){
  if(sending)return;
  sending=true;
  try{const j=await api(path,body);token=j.token;tab.set('token',token);U.err='';U.d={};S=null;await pull();scrollTo(0,0)}
  catch(e){U.err=e.message;if(e.status===409){info=null;await pull().catch(()=>{})}}
  sending=false;draw();
}

const A={
  look(i){U.look=+i;U.sure=false;scrollTo(0,0);draw()},
  open(i){shut();U.open=+i;const c=card(i);U.base=c&&{t:c.t,who:c.who,due:c.due,link:c.link,stuck:c.stuck};draw()},
  close(){shut();draw()},
  move(i,n){const c=card(i);if(!c||c.st===+n)return;
    if(!teacher()&&+n===3)return say('완료는 선생님이 결과물을 확인한 뒤 바뀌어요.');
    if(!teacher()&&c.st===3)return say('완료 확인을 받은 카드는 옮길 수 없어요.');
    return send('move',{id:c.id,from:c.st,st:+n},()=>{shut();say(`'${L[n]}'(으)로 옮겼어요.`)})},
  del(i){return send('del',{id:+i},()=>{shut();U.gone=+i;say('카드를 삭제했어요. 삭제 취소로 되살릴 수 있어요.')})},
  restore(){return send('restore',{id:U.gone},()=>{U.gone=0;say('카드를 되살렸어요.')})},
  ask(i){return send('ask',{id:+i},()=>say('선생님에게 요청을 보냈어요.'))},
  drop(i){return send('drop',{id:+i},()=>{clear('r-');say('초안을 보내지 않았어요.')})},
  fbai(i){U.d['f-t']=fbDraft(card(i));draw()},
  leave(){return send('leave',{},()=>{out();info=null})},
  code(){return send('code',{},()=>say('새 수업 코드를 만들었어요.'))},
  sure(){U.sure=true;draw()}, unsure(){U.sure=false;draw()},
  clear(){return send('clear',{},()=>{U.sure=false;U.gone=0;say('수업 자료를 모두 지웠어요.')})}
};
const F={
  setup:()=>enter('setup',{title:$('k-title').value,groups:+$('k-groups').value,password:$('k-pass').value,sample:$('k-sample').checked}),
  login:()=>enter('login',{password:$('k-pass').value}),
  join:()=>enter('join',{code:$('j-code').value,g:+$('j-g').value,nick:$('j-nick').value}),
  add(){return send('add',{t:$('a-t').value,g:U.look||S.g},()=>{clear('a-');say('할 일에 카드를 추가했어요.')})},
  all(){return send('all',{t:$('t-all').value},()=>{clear('t-');say('모든 모둠에 과제를 추가했어요.')})},
  save(){const fields={};for(const k of ['t','who','due','link','stuck'])if($('c-'+k).value!==U.base[k])fields[k]=$('c-'+k).value;
    /* 내가 고치지 않은 칸은 보내지 않아 다른 사람의 수정이 지워지지 않는다. */
    for(const k in fields)if(!('c-'+k in U.d))delete fields[k];
    return send('save',{id:U.open,fields,base:U.base},()=>{shut();say('저장했어요.')},true)},
  req(){return send('req',{id:U.open,text:$('r-t').value},()=>{clear('r-');say('확인한 단계를 학생에게 보냈어요.')})},
  fb(){return send('fb',{id:U.open,text:$('f-t').value},()=>{clear('f-');say('피드백을 보냈어요.')})}
};

/* ---- 입력 중에는 화면을 다시 그리지 않는다(한글 조합, 끌기, 목록 선택 보호) ---- */
let dirty=false, composing=false, down=false, typed=0, drag=0;
const busy=()=>composing||down||drag||sending||Date.now()-typed<2500||/^(select-one|date)$/.test(document.activeElement?.type);
document.addEventListener('compositionstart',()=>composing=true);
document.addEventListener('compositionend',()=>composing=false);
document.addEventListener('pointerdown',()=>down=true,true);
for(const n of ['pointerup','pointercancel'])document.addEventListener(n,()=>setTimeout(()=>down=false,50),true);
document.addEventListener('click',e=>{const b=e.target.closest('[data-a]');if(b)A[b.dataset.a](b.dataset.i,b.dataset.n)});
document.addEventListener('submit',e=>{e.preventDefault();composing=false;F[e.target.dataset.f]()});
document.addEventListener('input',e=>{const t=e.target;if(t.id&&!t.dataset.s&&t.type!=='password'){U.d[t.id]=t.type==='checkbox'?t.checked:t.value}typed=Date.now()});
document.addEventListener('change',e=>{const s=e.target.dataset.s;if(s)send('step',{id:U.open,i:+s,ok:e.target.checked})});
$('dlg').addEventListener('cancel',e=>{e.preventDefault();shut();draw()});
addEventListener('hashchange',()=>{if(!S){U.err='';draw()}});
const over=l=>document.querySelectorAll('.lane').forEach(x=>x.classList.toggle('over',x===l));
document.addEventListener('dragstart',e=>{const c=e.target.closest?.('[data-c]');if(c){drag=+c.dataset.c;e.dataTransfer.setData('text/plain',String(drag))}});
document.addEventListener('dragover',e=>{const l=e.target.closest('.lane');if(drag&&l){e.preventDefault();over(l)}});
document.addEventListener('drop',e=>{const l=e.target.closest('.lane');if(drag&&l){e.preventDefault();const i=drag;drag=0;over();A.move(i,l.dataset.l)}});
document.addEventListener('dragend',()=>{drag=0;down=false;over()});

async function loop(){
  if(!sending)await pull().catch(()=>{});
  if(dirty&&!busy())draw();
  setTimeout(loop,document.hidden?10000:2000);
}
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!sending)pull().then(()=>{if(dirty&&!busy())draw()}).catch(()=>{})});
loop();
}
