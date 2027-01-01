'use strict';
{
const $=i=>document.getElementById(i);
const L=['할 일','작업 중','검토 요청','검토 결과'];
const pass=c=>c.st===3&&c.res==='ok', redo=c=>c.st===3&&c.res==='redo';
/* 진행 막대의 구간: [색, 이름, 해당하는 카드] */
const K=[['s3','통과',pass],['sr','보완 필요',redo],['s2','검토 요청',c=>c.st===2],['s1','작업 중',c=>c.st===1],['todo','할 일',c=>c.st===0]];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const tab={get:k=>{try{return sessionStorage.getItem(k)||''}catch{return ''}},set:(k,v)=>{try{v?sessionStorage.setItem(k,v):sessionStorage.removeItem(k)}catch{}}};
/* S: 서버가 보낸 상태. U: 이 화면에만 있는 상태(d는 아직 보내지 않은 입력) */
let S=null, info=null, token=tab.get('token'), tm, sending=false;
const U={look:0,open:0,stu:0,by:'group',qr:'',op:{},rv:null,all:false,img:{},base:null,d:{},err:'',gone:0,sure:false};

const teacher=()=>S?.role==='teacher';
const card=i=>S.cards.find(c=>c.id===+i), of=g=>S.cards.filter(c=>c.g===g);
const groups=n=>Array.from({length:n},(_,i)=>i+1);
const pct=g=>{const a=of(g);return a.length?Math.round(a.filter(pass).length/a.length*100):0};
const say=m=>{$('toast').textContent=m;clearTimeout(tm);tm=setTimeout(()=>$('toast').textContent='',4000)};
const date=d=>{const[,m,n]=d.split('-');return `${+m}월 ${+n}일`};
const due=c=>!c.due?'마감일 없음':!pass(c)&&c.due<S.today?`<span class="late">${date(c.due)} 마감 지남</span>`:!pass(c)&&c.due===S.today?'<span class="late">오늘 마감</span>':date(c.due)+' 마감';
const mine=s=>S.cards.filter(c=>c.g===s.g&&c.who===s.nick);
const bar=g=>{const a=Array.isArray(g)?g:of(g),n=a.length||1;return `<div class="bar" role="img" aria-label="${K.map(k=>k[1]+' '+a.filter(k[2]).length+'개').join(', ')}">${K.slice(0,4).map(k=>`<i class="${k[0]}" style="width:${a.filter(k[2]).length/n*100}%"></i>`).join('')}</div>`};
const fbDraft=c=>c.stuck?`막힌 부분을 알려 줘서 고마워요. '${c.t}'에서 지금 할 수 있는 가장 작은 일 하나를 골라 볼까요?`
  :c.st===2?`'${c.t}'을(를) 끝까지 해냈네요. 결과물에서 가장 중요한 부분이 무엇인지 한 문장을 덧붙이면 더 좋겠어요.`
  :`'${c.t}'을(를) 어떻게 진행하고 있는지 궁금해요. 다음에 할 일을 한 가지 적어 볼까요?`;
const ART='<svg viewBox="0 0 300 140" aria-hidden="true"><path d="M60 80a75 62 0 0 1 150 0q-19-15-37 0-19-15-38 0-19-15-38 0-18-15-37 0z" fill="#ffd23f"/><path d="M135 78v42q0 14 13 14t13-14" fill="none" stroke="#fff" stroke-width="6" stroke-linecap="round"/><path d="M245 22q11 17 0 23-11-6 0-23z" fill="#fff"/></svg>';
const size=n=>n<1048576?Math.max(1,Math.round(n/1024))+'KB':(n/1048576).toFixed(1)+'MB';
const MAX=30*1048576, TYPES='.jpg,.jpeg,.png,.gif,.webp,.heic,.mp4,.mov,.mp3,.m4a,.pdf,.hwp,.hwpx,.doc,.docx,.ppt,.pptx,.xls,.xlsx,.csv,.txt';
const op=i=>`id="${i}"${U.op[i]?' open':''}`;
const when=a=>a?`${date(a.slice(0,10))} ${a.slice(11)}`:'';
const error=at=>U.err&&(!at||U.at===at)?`<p class="err" role="alert">${esc(U.err)}</p>`:'';

const tag=c=>pass(c)?'<p class="tag ok">통과</p>'+(c.again?'<p class="tag">수정 요청 보냄</p>':''):redo(c)?'<p class="tag redo">보완 필요</p>':c.res!=='redo'?'':c.st===2?'<p class="tag">보완해서 다시 낸 과제</p>':'<p class="tag redo">보완하는 중</p>';
function cardHTML(c){
  const T=teacher(), can=T||!pass(c), mv=(n,t)=>`<button data-a="move" data-i="${c.id}" data-n="${n}">${t}</button>`;
  const take=!T&&!c.who&&c.st<2?`<button data-a="take" data-i="${c.id}">내가 맡기</button>`:'';
  const act=c.st===0?take+mv(1,'작업 중 →'):c.st===1?take+mv(0,'← 할 일')+mv(2,c.res==='redo'?'다시 검토 요청 →':'검토 요청 →')
    :c.st===2?(T?mv(1,'← 작업 중')+`<button class="pri" data-a="open" data-i="${c.id}">검토하기</button>`:mv(1,'← 요청 취소'))
    :T?mv(2,'← 다시 검토하기'):redo(c)?mv(1,'← 보완 시작하기'):`<button data-a="open" data-i="${c.id}">${c.again?'수정 요청 보기':'수정 요청하기'}</button>`;
  return `<li class="card" draggable="${can}" data-c="${c.id}"><h3><button data-a="open" data-i="${c.id}">${esc(c.t)}</button></h3>
  ${tag(c)}<p class="meta">${esc(c.who||'담당 미정')}, ${due(c)}</p>
  ${c.stuck?`<p class="stuck">막혔어요: ${esc(c.stuck)}</p>`:''}
  ${c.steps.length?`<p class="note">단계 ${c.steps.filter(s=>s.ok).length}/${c.steps.length} 끝냄</p>`:''}
  ${c.req?`<p class="note">${teacher()?'단계 초안 확인 필요':'도움말을 선생님이 확인하는 중'}</p>`:''}
  ${c.link?'<p class="note">결과물 링크 있음</p>':''}${c.files.length?`<p class="note">첨부 파일 ${c.files.length}개</p>`:''}${c.fb.length?`<p class="note">선생님 피드백 ${c.fb.length}개</p>`:''}
  ${act?`<div class="row mv">${act}</div>`:''}</li>`;
}
const lanes=g=>`<div class="lanes">${L.map((l,s)=>{const a=of(g).filter(c=>c.st===s);return `<div class="lane" data-l="${s}"><h2><span>${l}</span><span>${a.length}</span></h2><ul>${a.map(cardHTML).join('')||`<li class="empty">${s===3?'선생님이 검토한 결과가 여기에 나타나요.':'카드가 없어요.'}</li>`}</ul></div>`}).join('')}</div>`;
const back=()=>U.gone?'<button id="b-back" data-a="restore">삭제 취소</button>':'';
const adder=()=>`<form class="row add" data-f="add"><input id="a-t" aria-label="새 과제 이름" placeholder="새 과제 이름" maxlength="60" autocomplete="off" required><button class="pri">카드 추가</button></form>`;
const head=(t,p,r)=>`<header><div class="in">${ART}<div><h1>${esc(t)}</h1><p>${p}</p></div>${r}</div></header>`;
const prog=g=>`<div class="prog"><span class="big">${pct(g)}%</span> 통과${bar(g)}</div>`;

function door(){
  if(!info)return '<main class="in"><p>불러오는 중이에요.</p></main>';
  if(info.online&&!info.ready)return head('지금은 수업 시간이 아니에요','선생님이 온라인 수업을 열면 이 화면이 저절로 바뀌어요.','')+'<main class="in"></main>';
  const T=location.hash==='#teacher'&&!info.online;
  if(T&&!info.ready)return head('수업 준비하기','이 컴퓨터에서 한 번만 설정하면 됩니다.','')+(info.local?`<main class="in"><form class="join" data-f="setup">
  <label>수업 이름 <input id="k-title" maxlength="40" placeholder="예: 우리 동네 빗물 지도" autocomplete="off" required></label>
  <label>모둠 수 <select id="k-groups">${groups(10).map(g=>`<option value="${g}" ${g===5?'selected':''}>${g}개</option>`).join('')}</select></label>
  <label>교사 비밀번호 (8자 이상) <input id="k-pass" type="password" minlength="8" maxlength="100" autocomplete="new-password" required></label>
  <p class="meta">다른 곳에서 쓰지 않는 비밀번호로 정해 주세요. 잊으면 화면에서 되찾을 수 없습니다.</p>
  <label class="chk"><input id="k-sample" type="checkbox" checked><span>모둠마다 예시 과제 5개 넣고 시작하기</span></label>${error()}<button class="pri">수업 만들기</button></form></main>`
  :'<main class="in"><p>처음 설정은 서버를 켠 컴퓨터에서 http://localhost 주소로 열어 주세요.</p></main>');
  if(T)return head('선생님 들어가기',esc(info.title),'')+`<main class="in"><form class="join" data-f="login"><label>교사 비밀번호 <input id="k-pass" type="password" maxlength="100" autocomplete="current-password" required></label>${error()}<button class="pri">들어가기</button><p><a href="#">학생으로 들어가기</a></p></form></main>`;
  if(!info.ready)return head('아직 준비 중이에요','선생님이 수업을 만들면 들어올 수 있어요.','')+'<main class="in"><p><a href="#teacher">선생님 화면 열기</a></p></main>';
  return head('수업에 들어가기','선생님이 알려 준 수업 코드를 입력하세요. 실명 대신 별명을 써 주세요.','')+`<main class="in"><form class="join" data-f="join"><label>수업 코드 <input id="j-code" autocomplete="off" autocapitalize="characters" maxlength="20" value="${esc((location.hash.match(/^#c=([A-Za-z0-9]{1,20})$/)||[])[1])}" required></label>
  <label>모둠 <select id="j-g">${groups(info.groups).map(g=>`<option value="${g}">${g}모둠</option>`).join('')}</select></label>
  <label>별명 <input id="j-nick" maxlength="10" autocomplete="off" required></label>
  <label>개인 번호 (숫자 4자리) <input id="j-pin" type="password" inputmode="numeric" pattern="[0-9]{4}" maxlength="4" autocomplete="off" required></label><p class="meta">처음이면 새로 정하고 기억해 주세요. 다음에 같은 별명으로 들어올 때 필요해요. 생일이나 휴대폰 번호는 쓰지 마세요.</p>${error()}<button class="pri">들어가기</button>${info.online?'':'<p><a href="#teacher">선생님 화면 열기</a></p>'}</form></main>`;
}
/* ---- 수업 마무리 성찰 ---- */
const Q=[['did','오늘 한 일'],['hard','어려웠던 점'],['next','다음에 할 일']];
const noteText=n=>Q.filter(q=>n[q[0]]).map(q=>`<p class="ref"><b>${q[1]}</b> ${esc(n[q[0]])}</p>`).join('');
function reflectBox(){
  const n=S.notes.find(x=>x.d===S.today), draft=Object.keys(U.d).some(k=>k.startsWith('m-')&&U.d[k].trim()), old=S.notes.filter(x=>!S.wrap||x.d!==S.today).reverse();
  const form=S.wrap||draft?`<section class="box wrap"><h2>오늘 수업 돌아보기</h2><p class="meta">짧게 적어도 괜찮아요. 나와 선생님만 볼 수 있어요.</p>${!S.wrap?'<p><b>선생님이 마무리를 끝냈지만, 쓰던 글은 지금 보낼 수 있어요.</b></p>':''}
  <form data-f="reflect" class="fb">${Q.map(([k,t],i)=>`<label>${t}${i?'':' (꼭 적어 주세요)'} <textarea id="m-${k}" rows="2" maxlength="300" ${i?'':'required'}>${esc(n?.[k])}</textarea></label>`).join('')}${error('reflect')}<div class="row"><button class="pri">${n?'고친 글 보내기':'선생님에게 보내기'}</button>${n?'<span class="tag ok">보냈어요. 오늘은 고칠 수 있어요.</span>':''}</div></form></section>`:'';
  return form+(old.length?`<details ${op('h-m')}><summary id="s-m">내가 쓴 성찰 ${old.length}개</summary><ul>${old.map(x=>`<li class="card"><p class="meta">${date(x.d)}</p>${noteText(x)}</li>`).join('')}</ul></details>`:'');
}
const notesOn=d=>S.students.flatMap(s=>s.notes.filter(n=>n.d===d).map(n=>[s,n]));
const noteList=d=>`<ul>${notesOn(d).map(([s,n])=>`<li class="card file"><div><b>${s.g}모둠 ${esc(s.nick)}</b>${noteText(n)}</div><button data-a="stu" data-i="${s.id}" aria-label="${esc(s.nick)} 자세히 보고 피드백 쓰기">피드백 쓰기</button></li>`).join('')}</ul>`;
function wrapBox(){
  const a=notesOn(S.today), miss=S.students.filter(s=>!a.some(x=>x[0]===s));
  return `<section class="box wrap"><div class="row sp"><h2>수업 마무리 중: ${S.students.length}명 가운데 ${a.length}명이 적었어요</h2><button id="b-w0" data-a="wrap" data-i="0">마무리 끝내기</button></div>
  ${miss.length?`<p class="meta">아직 적지 않은 학생: ${miss.map(s=>`${s.g}모둠 ${esc(s.nick)}`).join(', ')}. 오늘 오지 않은 학생도 들어 있을 수 있어요.</p>`:''}${a.length?noteList(S.today):''}</section>`;
}
function recordBox(){
  const days=[...new Set(S.students.flatMap(s=>s.notes.map(n=>n.d)))].filter(d=>!S.wrap||d!==S.today).sort().reverse();
  return `<section><h2>수업 마무리와 기록</h2>${S.wrap?'':'<p>수업이 끝날 때 누르면 학생 화면에 오늘 한 일, 어려웠던 점, 다음에 할 일을 적는 칸이 나타납니다.</p><div><button id="b-w1" class="pri" data-a="wrap" data-i="1">수업 마무리 시작하기</button></div>'}
  ${days.map(d=>`<details ${op('w-'+d)}><summary id="ws-${d}">${date(d)} 성찰 ${notesOn(d).length}개</summary>${noteList(d)}</details>`).join('')}
  <h3>학생별 기록 내보내기</h3><p class="meta">과제, 피드백과 보완 과정, 성찰을 엑셀 파일로 저장합니다. 학생의 글이 들어 있으니 선생님만 보는 곳에 두세요.</p><div><button id="b-ex" data-a="save" data-i="0">모든 학생 기록 내보내기</button></div></section>`;
}
function student(){
  const m=mine(S);
  return head(S.title,`${S.g}모둠, ${esc(S.nick)}<br>${m.length?`내가 맡은 과제 ${m.length}개 중 ${m.filter(pass).length}개 통과`:'아직 맡은 과제가 없어요. 카드에서 내가 맡기를 눌러 보세요.'}`,prog(S.g))+`<main class="in">${reflectBox()}${S.fb.length?`<section class="box mail"><h2>나에게 온 피드백</h2><p class="meta">나와 선생님만 볼 수 있어요.</p><ul>${S.fb.slice().reverse().map(f=>`<li class="card">${esc(f.t)}<p class="meta">${date(f.d)}</p></li>`).join('')}</ul></section>`:''}<div class="row sp">${adder()}<div class="row">${back()}<button id="b-leave" data-a="leave">수업 나가기</button></div></div>${lanes(S.g)}</main>`;
}
const CHECK={'':'인터넷에서 들어와지는지 확인하고 있어요.',good:'인터넷 주소로 들어와지는 것을 확인했어요.',slow:'들어와지지만 연결이 느려요. 큰 파일은 나중에 올리게 해 주세요.',bad:'인터넷 주소로 들어와지지 않아요. Tunnel이 켜져 있는지, 네트워크가 막지 않는지 확인해 주세요. 계속 다시 확인하고 있어요.',wrong:'이 주소가 다른 곳으로 연결돼요. 고정 주소와 Cloudflare 설정을 확인해 주세요.'};
function onlineBox(){
  const o=S.online, sure=/good|slow/.test(o.check);
  if(o.open)return `<section class="box net on"><h2>${sure?'온라인 접속이 열려 있어요':'온라인 접속을 준비하고 있어요'}</h2>${o.url?`<p class="addr">온라인 학생 주소: <b>${esc(o.url)}</b></p><p><b>${esc(o.note||CHECK[o.check])}</b></p>`:`<p>${esc(o.note)}</p>`}<p class="meta">${esc(o.until)}에 저절로 닫힙니다. 주소와 수업 코드를 아는 사람은 누구나 들어올 수 있으니 수업 학생에게만 알려 주세요.</p><div class="row"><button id="b-off" class="bad" data-a="offline">지금 닫기</button><button id="b-more" data-a="extend">1시간 더 열기</button>${o.url?`<button id="b-copy" data-a="copy">주소 복사</button><button data-a="qr" data-i="${esc(o.url)}">QR 코드 크게 보기</button>`:''}</div></section>`;
  return `<section class="box net"><h2>온라인 접속 (시험 중)</h2><p>다른 네트워크에 있는 학생도 인터넷으로 들어올 수 있게 합니다. 정한 시간이 지나면 저절로 닫힙니다.</p>${o.note?`<p class="err" role="alert">${esc(o.note)}</p>`:''}
  ${o.ready?`<form class="row" data-f="online"><label class="when">여는 시간 <select id="o-h">${[1,2,3,4,6,8].map(h=>`<option value="${h}">${h}시간</option>`).join('')}</select></label><button class="pri">온라인 접속 열기</button></form>`:'<p class="meta">cloudflared 프로그램이 필요합니다. 사용안내의 온라인 접속 부분을 봐 주세요.</p>'}
  <details ${op('o-d')}><summary id="o-s">고정 주소 쓰기</summary><form data-f="url" class="fb"><label>미리 만들어 둔 Tunnel 주소 <input id="o-u" placeholder="https://board.example.com" maxlength="200" autocomplete="off" value="${esc(o.fixed)}"></label>${error('url')}<p class="meta">${o.auto?'연결 토큰 파일이 있어 이 보드가 연결을 직접 켜고, 끊기면 다시 잇고, 닫을 때 끕니다.':'따로 켜 둔 Tunnel을 씁니다. 연결 토큰 파일을 두면 보드가 직접 켜고 끕니다. 방법은 사용안내에 있습니다.'} Cloudflare에서 연결할 곳은 http://127.0.0.1:${o.port}입니다. 주소를 비워 두면 열 때마다 임시 주소를 새로 만듭니다.</p><div><button>주소 저장</button></div></form></details></section>`;
}
function teach(){
  if(U.look){const m=S.members[U.look]||[];
    return head(`${U.look}모둠 보드`,m.length?m.map(esc).join(', '):'아직 들어온 학생이 없어요.',prog(U.look))+`<main class="in"><div class="row sp">${adder()}<div class="row">${back()}<button id="b-all" data-a="look" data-i="0">← 전체 모둠</button></div></div>${lanes(U.look)}</main>`}
  const st=S.cards.filter(c=>c.stuck&&!pass(c)), rv=waiting(), ag=S.cards.filter(c=>c.again);
  return head(S.title,`막힌 과제 ${st.length}개, 검토 요청 ${rv.length}개, 수정 요청 ${ag.length}개가 있어요.`,`<div><p>수업 코드</p><span class="big">${esc(S.code)}</span></div>`)+`<main class="in">
  ${S.backup.temp?'<p class="warn" role="alert">압축 파일 안에서 바로 실행하고 있어 수업 자료가 사라질 수 있어요. 보드를 끄고 data 폴더를 안전한 곳에 복사한 뒤, 압축을 모두 푼 폴더에서 다시 켜 주세요.</p>':''}${S.backup.error?'<p class="warn" role="alert">자동 백업을 하지 못했어요. 저장 공간이 남아 있는지 확인해 주세요.</p>':''}
  <div class="addr">학생 접속 주소: ${S.urls.length?S.urls.map(u=>`<span class="row"><b>${esc(u)}</b><button data-a="qr" data-i="${esc(u)}">QR 코드 크게 보기</button></span>`).join(''):'이 컴퓨터에서만 열려 있어요.'}</div>
  ${S.online.open?onlineBox():''}
  ${S.wrap?wrapBox():''}
  ${queue()}
  <section><div class="row sp"><div class="row"><h2>진행 상황</h2><button id="b-g" data-a="by" data-i="group" aria-pressed="${U.by==='group'}">모둠별</button><button id="b-s" data-a="by" data-i="student" aria-pressed="${U.by==='student'}">학생별</button></div><div class="row">${back()}<button id="b-leave" data-a="leave">로그아웃</button></div></div>
  <div class="row key">${K.map(k=>`<span><i class="${k[0]}"></i>${k[1]}</span>`).join('')}</div>
  ${U.by==='student'?roster():groups(S.groups).map(g=>{const k=of(g).filter(c=>c.stuck&&!pass(c)).length;return `<div class="grp"><b>${g}모둠</b>${bar(g)}<span class="meta">통과 ${of(g).filter(pass).length}/${of(g).length}, 학생 ${(S.members[g]||[]).length}명${k?`, <span class="late">막힘 ${k}</span>`:''}</span><button data-a="look" data-i="${g}" aria-label="${g}모둠 보드 보기">보드 보기</button></div>`}).join('')}</section>
  ${recordBox()}
  ${S.online.open?'':onlineBox()}
  <section><h2>모든 모둠에 과제 추가</h2><form class="row add" data-f="all"><input id="t-all" aria-label="모든 모둠에 줄 과제 이름" placeholder="예: 활동 소감 쓰기" maxlength="60" autocomplete="off" required><button class="pri">${S.groups}개 모둠에 추가</button></form></section>
  <section><h2>휴지통과 변경 기록</h2><details ${op('h-t')}><summary id="s-t">휴지통 ${S.trash.length}개</summary>${S.trash.length?`<p class="meta">지운 카드는 선생님이 휴지통을 비울 때까지 첨부 파일과 함께 남아 있습니다.</p><ul>${S.trash.map(c=>`<li class="card file"><span>${esc(c.t)}<br><span class="meta">${c.g}모둠${c.by?`, ${esc(c.by)}이(가) ${when(c.at)}에 지움`:''}${c.files?`, 첨부 파일 ${c.files}개`:''}</span></span><button data-a="untrash" data-i="${c.id}" aria-label="${esc(c.t)} 되살리기">되살리기</button></li>`).join('')}</ul><div class="row">${U.sure==='t'?'<button id="b-purge2" class="bad" data-a="purge">지운 카드와 파일을 완전히 지우기 (되돌릴 수 없음)</button><button data-a="unsure" data-i="t">취소</button>':'<button id="b-purge" data-a="sure" data-i="t">휴지통 비우기</button>'}</div>`:'<p class="empty">지운 카드가 없어요.</p>'}</details>
  <details ${op('h-l')}><summary id="s-l">최근 변경 기록</summary>${S.log.length?`<p class="meta">최근 ${S.log.length}개를 보여 줍니다. 학생에게는 보이지 않습니다.</p><ul class="log">${S.log.map(logRow).join('')}</ul>`:'<p class="empty">아직 기록이 없어요.</p>'}</details></section>
  <section><h2>수업 관리</h2>${S.backup.at?`<p class="meta">마지막 자동 백업: ${when(S.backup.at)}</p>`:''}<p>새 코드를 만들면 들어와 있는 학생이 모두 나가고, 새 코드로 다시 들어와야 합니다. 보드 내용은 남습니다.</p><div class="row"><button id="b-code" data-a="code">새 수업 코드 만들기</button>${U.sure===true&&!U.stu?'<button id="b-clear2" class="bad" data-a="clear">카드, 파일, 별명, 기록, 백업을 모두 지우기 (되돌릴 수 없음)</button><button id="b-no" data-a="unsure">취소</button>':'<button id="b-clear" data-a="sure">수업 자료 모두 지우기</button>'}</div></section></main>`;
}
/* 지금 고칠 수 있는지, 고치려면 무엇을 해야 하는지 알려 준다. */
function state(c){
  const go=(n,t)=>`<div><button class="pri" data-a="move" data-i="${c.id}" data-n="${n}">${t}</button></div>`;
  if(teacher())return c.again?`<section class="pane"><h3>통과 후 수정 요청</h3><p>${esc(c.again)}</p><p class="meta">허락하면 통과가 풀리고 카드가 작업 중으로 돌아갑니다. 학생은 고친 뒤 다시 검토를 요청해야 합니다.</p><div class="row"><button class="pri" data-a="reopen" data-i="${c.id}" data-n="1">수정 허락하기</button><button data-a="reopen" data-i="${c.id}" data-n="0">통과 유지하기</button></div></section>`:'';
  if(c.st===2)return `<section class="pane"><p>선생님이 검토하고 있어요. 고칠 것이 있으면 요청을 취소하고 고친 뒤 다시 요청해 주세요.</p><div><button data-a="move" data-i="${c.id}" data-n="1">요청 취소하고 고치기</button></div></section>`;
  if(redo(c))return `<section class="pane"><p>아래 선생님 피드백을 읽고 보완한 뒤 다시 검토를 요청해 주세요.</p>${go(1,'보완 시작하기')}</section>`;
  if(!pass(c))return '';
  return c.again?`<section class="pane"><h3>수정 요청을 보냈어요</h3><p>${esc(c.again)}</p><p class="meta">선생님이 허락하면 작업 중으로 돌아가요.</p><div><button data-a="unask" data-i="${c.id}">수정 요청 취소</button></div></section>`
  :`<form class="pane" data-f="again"><h3>통과한 과제를 고치고 싶나요?</h3><label>고치고 싶은 까닭 <input id="g-t" maxlength="100" autocomplete="off" required></label><p class="meta">선생님이 허락하면 다시 고칠 수 있어요.</p>${error('again')}<div><button class="pri">수정 요청 보내기</button></div></form>`;
}
const logRow=l=>`<li><span class="meta">${when(l.at)}${l.g?`, ${l.g}모둠`:''}</span> <b>${esc(l.who)}</b> ${esc(l.what)}${l.t?` <span class="meta">(${esc(l.t)})</span>`:''}</li>`;
function qrBox(u){
  const m=qrMatrix(`${u}/#c=${S.code}`), n=m?m.length+8:0;
  return `<div class="dlg qr"><div class="row"><h2 id="dt">휴대폰으로 들어오기</h2><button data-a="close" id="d-x">닫기</button></div>${m?`<svg viewBox="0 0 ${n} ${n}" role="img" aria-label="학생 접속 QR 코드" shape-rendering="crispEdges"><path fill="#fff" d="M0 0h${n}v${n}H0z"/><path fill="#000" d="${m.map((r,y)=>r.map((b,x)=>b?`M${x+4} ${y+4}h1v1h-1z`:'').join('')).join('')}"/></svg>`:'<p>주소가 길어 QR 코드를 만들 수 없어요. 주소를 직접 알려 주세요.</p>'}<p class="addr"><b>${esc(u)}</b></p><p>수업 코드 <span class="big">${esc(S.code)}</span></p><p class="meta">QR 코드로 열면 수업 코드가 자동으로 들어갑니다. 새 수업 코드를 만들면 QR 코드도 바뀝니다.</p></div>`;
}
/* ---- 수업 한눈에 보기 ---- */
let skew=0;  /* 서버와 이 기기의 시계 차이(초) */
const clock=()=>Date.now()/1000+skew;
const ago=t=>{if(!t)return '';const m=Math.floor((clock()-t)/60);return m<1?'방금':m<60?`${m}분째`:m<1440?`${Math.floor(m/60)}시간째`:`${Math.floor(m/1440)}일째`};
const waiting=()=>S.cards.filter(c=>c.st===2).sort((a,b)=>a.asked_at-b.asked_at||a.id-b.id);
const IDLE=600, LIVE=1800;
/* 다른 모둠이 움직이고 있을 때만(수업 중일 때만) 조용한 모둠을 알린다. */
function quiet(){
  const at=g=>S.act[g]||0, live=clock()-Math.max(0,...Object.values(S.act))<LIVE;
  return !live?[]:groups(S.groups).filter(g=>(S.members[g]||[]).length&&of(g).some(c=>!pass(c))&&clock()-at(g)>IDLE).map(g=>({g,at:at(g)}));
}
function queue(){
  const open=(c,t,p)=>`<button ${p?'class="pri" ':''}data-a="open" data-i="${c.id}">${t}</button>`, late=[];
  for(const c of S.cards){
    if(c.stuck&&!pass(c))late.push(c.helped_at?{k:2,at:c.helped_at,c,n:'막힘, 답함',x:c.stuck,b:open(c,'카드 보기')}:{k:0,at:c.stuck_at,c,n:'막힘',x:c.stuck,b:open(c,'피드백 쓰기',1)});
    if(c.st===2&&!(c.stuck&&!c.helped_at))late.push({k:1,at:c.asked_at,c,n:c.res==='redo'?'보완 후 검토':'검토 요청',x:[c.link&&'링크 있음',c.files.length&&`파일 ${c.files.length}개`].filter(Boolean).join(', ')||'제출한 결과물 없음',b:open(c,'검토하기')});
    if(c.again)late.push({k:1,at:c.again_at,c,n:'수정 요청',x:c.again,b:open(c,'수정 요청 보기')});
    if(c.req)late.push({k:1,at:c.req_at,c,n:'단계 초안',x:'과제를 단계로 나누는 도움을 요청했어요.',b:open(c,'초안 확인하기')});
  }
  for(const q of quiet())late.push({k:1,at:q.at,g:q.g,n:'조용한 모둠',x:clock()-q.at>10800?'이번 수업에서 아직 보드에 변화가 없어요. 한번 살펴봐 주세요.':'보드에 변화가 없어요. 한번 살펴봐 주세요.',b:`<button data-a="look" data-i="${q.g}">보드 보기</button>`});
  late.sort((a,b)=>a.k-b.k||a.at-b.at);
  const w=waiting().length, show=U.all?late:late.slice(0,6);
  return `<section class="box now"><div class="row sp"><h2>지금 봐야 할 것 ${late.length}</h2>${w?`<button id="b-rv" class="pri" data-a="rv">검토 ${w}개 이어서 하기</button>`:''}</div>
  ${late.length?`<p class="meta">막힌 과제가 먼저 나오고, 나머지는 오래 기다린 순서입니다. 답한 과제는 학생이 막힌 점을 지울 때까지 맨 아래에 있습니다.</p><ul>${show.map(q=>`<li class="card need"><span class="tag ${q.k?'':'redo'}">${q.n}</span><div><b>${q.c?esc(q.c.t):q.g+'모둠'}</b><p class="meta">${q.c?`${q.c.g}모둠${q.c.who?' '+esc(q.c.who):''}`:''}${q.c&&q.at?', ':''}${q.at&&clock()-q.at<10800||q.c?ago(q.at):''}</p><p>${esc(q.x)}</p></div>${q.b}</li>`).join('')}</ul>${late.length>6?`<button id="b-more2" data-a="all">${U.all?'줄여 보기':`나머지 ${late.length-6}개 보기`}</button>`:''}`:'<p class="empty">지금 도움을 기다리는 학생이 없어요.</p>'}</section>`;
}
/* 저장한 문구. to는 문구를 넣을 입력 칸이다. */
const phrases=to=>`<div class="row chips">${S.phrases.map((p,i)=>`<button type="button" data-a="put" data-i="${i}" data-n="${to}">${esc(p)}</button>`).join('')}</div>
  <details ${op('h-p')}><summary id="s-p">문구 저장하고 정리하기</summary><div class="fb"><div><button type="button" data-a="phrase" data-i="${to}">지금 쓴 글을 문구로 저장</button></div>${S.phrases.map((p,i)=>`<div class="file"><span>${esc(p)}</span><button type="button" data-a="unphrase" data-i="${i}" aria-label="${esc(p)} 문구 지우기">지우기</button></div>`).join('')}</div></details>`;
const count=(a,f)=>a.filter(f).length;
const facts=a=>[`통과 ${count(a,pass)}/${a.length}`,...[['보완',c=>!pass(c)&&c.res==='redo'],['막힘',c=>c.stuck&&!pass(c)],['마감 지남',c=>!pass(c)&&c.due&&c.due<S.today]].filter(x=>count(a,x[1])).map(x=>`<span class="late">${x[0]} ${count(a,x[1])}</span>`)].join(', ');
function roster(){
  const free=count(S.cards,c=>!S.students.some(s=>s.g===c.g&&s.nick===c.who));
  if(!S.students.length)return '<p class="empty">아직 들어온 학생이 없어요.</p>';
  return `<p class="meta">카드의 담당으로 정한 과제만 셉니다.${free?` 담당 학생이 없는 과제가 ${free}개 있어요.`:''}</p>`+groups(S.groups).map(g=>S.students.filter(s=>s.g===g).map(s=>{const a=mine(s);return `<div class="grp stu"><span><b>${esc(s.nick)}</b><br><span class="meta">${g}모둠</span></span>${bar(a)}<span class="meta">${a.length?facts(a):'맡은 과제 없음'}</span><button data-a="stu" data-i="${s.id}" aria-label="${esc(s.nick)} 자세히 보기">자세히</button></div>`}).join('')).join('');
}
function person(s){
  const a=mine(s), files=S.cards.filter(c=>c.g===s.g).flatMap(c=>c.files.filter(f=>f.by===s.nick).map(f=>[c,f]));
  return `<div class="dlg"><div class="row"><h2 id="dt">${esc(s.nick)}</h2><button data-a="close" id="d-x">닫기</button></div><p class="meta">${s.g}모둠${a.length?', '+facts(a):''}</p>${bar(a)}
  <section class="pane"><h3>맡은 과제</h3>${a.length?`<ul>${a.map(c=>`<li class="card file"><span>${esc(c.t)}<br><span class="meta">${L[c.st]}${c.st===3?(pass(c)?', 통과':', 보완 필요'):c.res==='redo'?', 보완 후':''}, ${due(c)}</span></span><button data-a="open" data-i="${c.id}">카드 보기</button></li>`).join('')}</ul>`:'<p class="meta">담당으로 정한 과제가 없어요.</p>'}</section>
  ${files.length?`<section class="pane"><h3>올린 파일</h3><ul>${files.map(([c,f])=>`<li class="card">${esc(f.name)}<p class="meta">${esc(c.t)}</p></li>`).join('')}</ul></section>`:''}
  <section class="pane"><h3>개인 피드백</h3><p class="meta">이 학생과 선생님만 볼 수 있어요.</p>${s.fb.length?`<ul>${s.fb.map(f=>`<li class="card file"><span>${esc(f.t)}<br><span class="meta">${date(f.d)}</span></span><button data-a="unsfb" data-i="${f.id}">지우기</button></li>`).join('')}</ul>`:''}
  <form data-f="sfb" class="fb"><textarea id="p-t" maxlength="500" aria-label="개인 피드백 내용" placeholder="이 학생에게만 보낼 피드백" required></textarea>${phrases('p-t')}${error('sfb')}<div><button class="pri">개인 피드백 보내기</button></div></form></section>
  <section class="pane"><h3>수업 성찰과 기록</h3>${s.notes.length?`<ul>${s.notes.slice().reverse().map(n=>`<li class="card"><p class="meta">${date(n.d)}</p>${noteText(n)}</li>`).join('')}</ul>`:'<p class="meta">아직 적은 성찰이 없어요.</p>'}<div><button data-a="save" data-i="${s.id}">이 학생 기록 내보내기</button></div></section>
  <section class="pane"><h3>학생 관리</h3><p class="meta">개인 번호를 초기화하면 학생이 나가고, 같은 별명으로 다시 들어올 때 새 번호를 정합니다. 내보내면 개인 피드백과 성찰도 지워집니다. 맡은 카드는 남습니다.</p><div class="row"><button data-a="pin" data-i="${s.id}">개인 번호 초기화</button>${U.sure?`<button class="bad" data-a="kick" data-i="${s.id}">내보내고 개인 피드백과 성찰 지우기</button><button data-a="unsure" data-i="p">취소</button>`:`<button data-a="sure" data-i="p">학생 내보내기</button>`}</div></section></div>`;
}
function detail(c){
  const T=teacher(), lock=!T&&c.st>=2, dis=lock?'disabled':'';
  const who=[...new Set([...(S.members[c.g]||[]),c.who])].filter(Boolean);
  const top=T&&c.st===2, left=U.rv&&waiting().filter(x=>!U.rv.has(x.id)&&x.id!==c.id).length;
  const edit=`<form data-f="save" class="pane"><label>과제 이름 <input id="c-t" value="${esc(c.t)}" maxlength="60" autocomplete="off" required ${dis}></label>
  <div class="two"><label>담당 <select id="c-who" ${dis}><option value="">담당 미정</option>${who.map(n=>`<option ${n===c.who?'selected':''}>${esc(n)}</option>`).join('')}</select></label><label>마감일 <input id="c-due" type="date" value="${esc(c.due)}" ${dis}></label></div>
  <label>결과물 링크 <input id="c-link" inputmode="url" placeholder="https://" maxlength="500" autocomplete="off" value="${esc(c.link)}" ${dis}></label>
  ${c.link?`<p><a href="${esc(c.link)}" target="_blank" rel="noopener noreferrer">제출한 결과물 열기</a></p>`:''}
  <label>막힌 점 <input id="c-stuck" placeholder="막힌 점이 있으면 적어 주세요" maxlength="100" autocomplete="off" value="${esc(c.stuck)}" ${dis}></label>
  ${error('save')}${lock?'':`<div class="row"><button class="pri">저장</button><button type="button" data-a="del" data-i="${c.id}">카드 삭제</button></div>`}</form>`;
  const pic=f=>/\.(jpe?g|png|gif|webp)$/i.test(f.name);
  const files=`${c.files.length||!lock?`<section class="pane"><h3>결과물 파일</h3>${c.files.length?`<ul>${c.files.map(f=>`<li class="card file"><span>${esc(f.name)}<br><span class="meta">${size(f.size)}${f.by?', '+esc(f.by):''}</span></span><div class="row">${pic(f)?`<button data-a="see" data-i="${f.id}" aria-label="${esc(f.name)} ${U.img[f.id]?'접기':'바로 보기'}">${U.img[f.id]?'접기':'바로 보기'}</button>`:''}<button data-a="get" data-i="${f.id}">내려받기</button>${lock?'':`<button data-a="unfile" data-i="${f.id}" aria-label="${esc(f.name)} 지우기">지우기</button>`}</div>${U.img[f.id]?`<img class="shot" src="${U.img[f.id]}" alt="${esc(f.name)}">`:''}</li>`).join('')}</ul>`:''}
  ${lock?'':c.files.length>=5?'<p class="meta">파일은 5개까지 올릴 수 있어요.</p>':`<label>파일 올리기 <input id="u-f" type="file" accept="${TYPES}"></label><p class="meta">사진, 영상, PDF, 한글, 오피스 파일을 30MB까지 올릴 수 있어요. 얼굴이나 이름이 나오지 않게 해 주세요.</p>`}</section>`:''}`;
  const steps=`${c.steps.length?`<section class="pane"><h3>작은 단계</h3>${c.steps.map((s,i)=>`<label class="chk"><input type="checkbox" id="s-${i}" data-s="${i}" ${s.ok?'checked':''} ${dis}><span>${esc(s.t)}</span></label>`).join('')}</section>`:''}
  ${!T&&!lock?`<section class="pane"><h3>단계 나누기 도우미</h3>${c.req?'<p>선생님이 도움말을 확인하고 있어요. 확인이 끝나면 여기에 단계가 나타나요.</p>':`<p>과제가 크게 느껴지면 작은 단계로 나누는 도움을 받을 수 있어요. 선생님이 먼저 확인해요.</p><div><button data-a="ask" data-i="${c.id}">단계 나누기 요청</button></div>`}</section>`:''}
  ${T&&c.req?`<form class="pane" data-f="req"><h3>단계 초안</h3><p class="meta">아직 학생에게 보이지 않아요. 한 줄이 한 단계입니다. 실제 AI가 아닌 예시 문구입니다.</p><textarea id="r-t" rows="5" maxlength="1000" aria-label="단계 초안" required>${esc(c.req)}</textarea><div class="row"><button class="pri">학생에게 보내기</button><button type="button" data-a="drop" data-i="${c.id}">보내지 않기</button></div></form>`:''}`;
  const talk=`<section class="pane"><h3>선생님 피드백</h3>${c.fb.length?`<ul>${c.fb.map(f=>`<li class="card">${esc(f)}</li>`).join('')}</ul>`:'<p class="meta">아직 피드백이 없어요.</p>'}
  ${T?`<form data-f="fb" class="fb">${c.st===2?'<p>결과물을 보고 결과를 정해 주세요. 보완 필요를 고를 때는 피드백을 꼭 적어야 합니다.</p>':''}<textarea id="f-t" maxlength="500" aria-label="피드백 내용" placeholder="학생에게 보낼 피드백" required></textarea>${phrases('f-t')}${error('fb')}<div class="row">${c.st===2?'<button class="pri" name="ok" formnovalidate>통과</button><button name="redo">보완 필요</button><button>피드백만 보내기</button>':'<button class="pri">피드백 보내기</button>'}<button type="button" data-a="fbai" data-i="${c.id}">예시 문구 넣기</button></div></form>`:''}</section>`;
  const link=top&&c.link?`<section class="pane"><h3>결과물 링크</h3><p><a href="${esc(c.link)}" target="_blank" rel="noopener noreferrer">제출한 결과물 열기</a></p></section>`:'';
  return `<div class="dlg">${U.rv?`<div class="row rvbar"><b>이어서 검토하는 중</b><span>${left?`이 과제 다음에 ${left}개 남음`:'마지막 과제'}</span><button id="b-skip" data-a="skip">${left?'건너뛰기':'마치기'}</button></div>`:''}<div class="row"><h2 id="dt">${esc(c.t)}</h2><button data-a="close" id="d-x">닫기</button></div><p class="meta">${c.g}모둠${c.who?' '+esc(c.who):''}, ${L[c.st]}${T&&c.st===2&&c.asked_at?', '+ago(c.asked_at):''}</p>${tag(c)}${state(c)}
  ${top?link+files+talk+steps+edit:edit+files+steps+talk}${T&&S.log.some(l=>l.id===c.id)?`<section class="pane"><details ${op('h-c')}><summary id="s-c">이 카드의 변경 기록</summary><ul class="log">${S.log.filter(l=>l.id===c.id).map(logRow).join('')}</ul></details></section>`:''}</div>`;
}
function draw(){
  const f=document.activeElement, id=f?.id, sel=f?.dataset?.a&&`[data-a="${f.dataset.a}"][data-i="${f.dataset.i}"]`;
  let a=null,b=null;try{a=f.selectionStart;b=f.selectionEnd}catch{}
  $('app').innerHTML=!S?door():teacher()?teach():student();
  document.title=S?S.title+' 보드':'모둠 프로젝트 보드';
  const D=$('dlg'), c=S&&U.open&&card(U.open), s=!c&&teacher()&&U.stu&&S.students.find(x=>x.id===U.stu), q=!c&&!s&&teacher()&&U.qr, y=D.scrollTop;
  if(U.open&&!c&&S)say('이 카드를 다른 사람이 지웠어요.');
  if(c||s||q){D.innerHTML=c?detail(c):s?person(s):qrBox(q);if(!D.open)D.showModal();D.scrollTop=y}else{shut();if(D.open)D.close();D.innerHTML=''}
  for(const k in U.d){const e=$(k);if(e)e.type==='checkbox'?e.checked=U.d[k]:e.value=U.d[k]}
  const r=c||s||q?D:document, to=(id&&$(id))||(sel&&r.querySelector(sel));
  if(to&&r.contains(to)){to.focus({preventScroll:true});if(a!=null)try{to.setSelectionRange(a,b)}catch{}}
  dirty=false;
}
const clear=p=>{for(const k in U.d)if(k.startsWith(p))delete U.d[k]};
function shut(){U.open=0;U.stu=0;U.qr='';U.base=null;if(S)U.err='';['c-','r-','f-','g-','p-'].forEach(clear)}

/* ---- 서버와 주고받기 ---- */
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const ticket=()=>[...crypto.getRandomValues(new Uint8Array(12))].map(b=>b.toString(16).padStart(2,'0')).join('');
async function api(path,body,ms=10000,id=''){
  const stop=new AbortController(),t=setTimeout(()=>stop.abort(),ms);
  try{
    const r=await fetch('/api/'+path,{method:body?'POST':'GET',signal:stop.signal,headers:{...(body&&{'Content-Type':'application/json'}),...(id&&{'X-Request':id}),...(token&&{Authorization:'Bearer '+token})},body:body&&JSON.stringify(body)});
    const j=await r.json();
    $('net').hidden=true;
    if(!r.ok)throw Object.assign(new Error(j.error),{status:r.status});
    return j;
  }catch(e){if(!e.status){if(body)$('net').hidden=false;e=Object.assign(new Error('서버에 연결하지 못했어요. 잠시 뒤 다시 해 주세요.'),{status:0})}throw e}
  finally{clearTimeout(t)}
}
/* 답을 받지 못하면 같은 번호로 다시 보낸다. 서버는 같은 번호를 한 번만 처리하므로 카드가 두 번 생기지 않는다. */
async function post(path,body){
  const id=ticket();
  for(let n=0;;n++)try{return await api(path,body,10000,id)}
  catch(e){if(e.status||n>3)throw e;say('연결이 불안정해 다시 보내고 있어요.');await sleep(500*2**n)}
}
function out(m){token='';Object.values(U.img).forEach(u=>URL.revokeObjectURL(u));U.img={};U.rv=null;tab.set('token','');S=null;U.look=0;U.gone=0;U.sure=false;shut();U.d={};if(m)say(m)}
/* wait초 동안 바뀐 것을 기다린다. 서버는 내 화면이 달라질 때만 답한다. */
async function pull(wait=0){
  if(!token){if(!info||!info.ready||info.online){const j=await api('info');if(JSON.stringify(j)!==JSON.stringify(info)){info=j;dirty=true}}return}
  const mine=token;
  try{const j=await api(`state?h=${S?S.h:''}&wait=${wait}`,null,(wait+12)*1000);if(token===mine&&!j.same&&(!S||(j.v>=S.v&&j.h!==S.h)||j.role!==S.role)){S=j;if(j.now)skew=j.now-Date.now()/1000;dirty=true}}
  catch(e){if(e.status===503&&token===mine){if(S)say('온라인 수업이 닫혔어요. 다시 열리면 이어서 할 수 있어요.');if(S||!info){S=null;info={online:true,ready:false};dirty=true}return}
    if(e.status===401&&token===mine){out('수업에서 나왔어요. 다시 들어와 주세요.');info=null;dirty=true;return pull()}throw e}
}
/* 성공하면 true. 실패하면 쓰던 내용을 남긴 채 이유를 보여 준다. */
async function send(path,body,done,form){
  if(sending)return false;
  sending=true;let ok=false;
  try{await post(path,body);ok=true;U.err=''}
  catch(e){if(e.status===401){out('수업에서 나왔어요. 다시 들어와 주세요.');info=null}else if(form){U.err=e.message;U.at=form}else say(e.message)}
  sending=false;
  if(ok&&done)done();
  await pull().catch(()=>{});
  draw();return ok;
}
/* 휴대폰 사진은 다시 그려 크기를 줄인다. 이때 촬영 위치 같은 숨은 정보도 사라진다. */
async function lighter(f){
  if(!/\.jpe?g$/i.test(f.name))return f;
  try{
    const m=await createImageBitmap(f,{imageOrientation:'from-image'}),k=Math.min(1,2560/Math.max(m.width,m.height)),v=document.createElement('canvas');
    v.width=Math.round(m.width*k);v.height=Math.round(m.height*k);v.getContext('2d').drawImage(m,0,0,v.width,v.height);
    return await new Promise(r=>v.toBlob(b=>r(b||f),'image/jpeg',.88));
  }catch{return f}
}
async function upload(f){
  if(sending||!f)return;
  sending=true;const id=U.open, key=ticket();let m='파일을 올렸어요.';
  try{
    const b=await lighter(f);
    if(b.size>MAX)throw new Error('파일은 30MB까지 올릴 수 있어요.');
    say('파일을 올리고 있어요.');
    const go=()=>new Promise((ok,no)=>{const x=new XMLHttpRequest();x.open('POST','/api/upload');x.timeout=600000;
      x.setRequestHeader('Authorization','Bearer '+token);x.setRequestHeader('Content-Type','application/octet-stream');x.setRequestHeader('X-Card',id);x.setRequestHeader('X-Request',key);x.setRequestHeader('X-File-Name',encodeURIComponent(f.name));
      x.upload.onprogress=e=>say(`파일을 올리고 있어요. ${Math.round(e.loaded/e.total*100)}%`);
      x.onload=()=>{let j={};try{j=JSON.parse(x.responseText)}catch{}x.status===200?ok():no(Object.assign(new Error(j.error||'파일을 올리지 못했어요.'),{told:!!j.error}))};
      x.onerror=x.ontimeout=()=>no(new Error('파일을 올리지 못했어요. 형식과 연결을 확인하고 다시 해 주세요.'));x.send(b)});
    for(let n=0;;n++)try{await go();break}catch(e){if(e.told||n>1)throw e;say('연결이 끊겨 파일을 다시 올리고 있어요.');await sleep(1500*2**n)}
  }catch(e){m=e.message}
  sending=false;say(m);await pull().catch(()=>{});draw();
}
async function grab(path){
  const r=await fetch('/api/'+path,{headers:{Authorization:'Bearer '+token}});
  if(!r.ok)throw new Error((await r.json()).error);
  return r.blob();
}
function keepFile(b,name){const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),60000)}
async function get(id){
  const f=card(U.open)?.files.find(x=>x.id===id);if(!f)return;
  say('파일을 내려받고 있어요.');
  try{
    keepFile(await grab('file?id='+id),f.name);say('파일을 내려받았어요.');
  }catch(e){say(e.message||'파일을 내려받지 못했어요.')}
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
  open(i){U.rv=null;A.show(i)},
  show(i){shut();U.open=+i;const c=card(i);U.base=c&&{t:c.t,who:c.who,due:c.due,link:c.link,stuck:c.stuck};draw()},
  /* 오래 기다린 과제부터 하나씩 연다. U.rv에는 이번에 이미 본 과제를 담는다. */
  rv(){U.rv=new Set();A.next()},
  next(){const c=waiting().find(x=>!U.rv.has(x.id));if(c)return A.show(c.id);const n=U.rv.size;U.rv=null;shut();draw();say(n?'기다리던 검토를 모두 확인했어요.':'기다리는 검토가 없어요.')},
  skip(){U.rv.add(U.open);A.next()},
  all(){U.all=!U.all;draw()},
  put(i,n){const was=$(n).value.trim();U.d[n]=(was?was+' ':'')+S.phrases[i];draw();$(n).focus()},
  phrase(n){const t=$(n).value.trim();if(!t)return say('저장할 글을 먼저 적어 주세요.');if(t.length>200)return say('문구는 200자까지 저장할 수 있어요.');return send('phrase',{text:t},()=>say('문구를 저장했어요.'))},
  unphrase(i){return send('unphrase',{text:S.phrases[i]},()=>say('문구를 지웠어요.'))},
  async see(id){
    if(U.img[id]){URL.revokeObjectURL(U.img[id]);delete U.img[id];return draw()}
    const f=card(U.open)?.files.find(x=>x.id===id);if(!f)return;
    try{const b=await grab('file?id='+id), k=f.name.split('.').pop().toLowerCase();U.img[id]=URL.createObjectURL(new Blob([b],{type:'image/'+(k==='jpg'?'jpeg':k)}));draw()}catch(e){say(e.message||'사진을 불러오지 못했어요.')}
  },
  wrap(i){return send('wrap',{on:i==='1'},()=>{if(i==='1')scrollTo(0,0);say(i==='1'?'학생 화면에 돌아보기 칸을 열었어요.':'수업 마무리를 끝냈어요. 쓰던 학생은 오늘 안에 보낼 수 있어요.')})},
  async save(i){
    const s=S.students.find(x=>x.id===+i), name=`${S.title} ${s?`${s.g}모둠 ${s.nick}`:'학생별'} 기록 ${S.today}.xlsx`.replace(/[\\/:*?"<>|]/g,'_');
    say('기록을 만들고 있어요.');
    try{keepFile(await grab('export?sid='+i),name);say('기록을 엑셀 파일로 내려받았어요.')}catch(e){say(e.message||'기록을 내보내지 못했어요.')}
  },
  close(){U.rv=null;shut();U.sure=false;draw()},
  by(i){U.by=i;draw()},
  qr(i){shut();U.qr=i;draw()},
  untrash(i){return send('restore',{id:+i},()=>{if(U.gone===+i)U.gone=0;say('카드를 되살렸어요.')})},
  purge(){return send('purge',{},()=>{U.sure=false;U.gone=0;say('휴지통을 비웠어요.')})},
  extend(){return send('extend',{},()=>say('1시간 더 열어 두었어요.'))},
  offline(){return send('offline',{},()=>say('온라인 접속을 닫았어요.'))},
  copy(){navigator.clipboard?.writeText(S.online.url).then(()=>say('주소를 복사했어요.'),()=>say('복사하지 못했어요. 주소를 직접 선택해 주세요.'))},
  stu(i){shut();U.sure=false;U.stu=+i;draw()},
  take(i){return send('save',{id:+i,fields:{who:S.nick},base:{who:''}},()=>say('내가 맡은 과제가 되었어요.'))},
  unsfb(i){return send('unsfb',{sid:U.stu,fid:i},()=>say('개인 피드백을 지웠어요.'))},
  pin(i){return send('pin',{sid:+i},()=>say('개인 번호를 초기화했어요.'))},
  kick(i){return send('kick',{sid:+i},()=>{shut();U.sure=false;say('학생을 내보냈어요.')})},
  move(i,n){const c=card(i);if(!c||c.st===+n)return;
    if(+n===3){if(!teacher())return say('검토 결과는 선생님이 정하면 나타나요. 다 했다면 검토 요청으로 옮겨 주세요.');
      if(c.st!==2)return say('검토 요청에 있는 카드만 검토할 수 있어요.');
      A.open(i);return say('통과 또는 보완 필요를 골라 주세요.')}
    if(!teacher()&&pass(c))return say('통과한 카드예요. 고치려면 수정 요청을 보내 주세요.');
    if(!teacher()&&c.st===3&&+n!==1)return say('보완 시작하기를 눌러 고친 뒤 다시 요청해 주세요.');
    return send('move',{id:c.id,from:c.st,st:+n},()=>{shut();say(`'${L[n]}'(으)로 옮겼어요.`)})},
  del(i){return send('del',{id:+i},()=>{shut();U.gone=+i;say('카드를 삭제했어요. 삭제 취소로 되살릴 수 있어요.')})},
  restore(){return send('restore',{id:U.gone},()=>{U.gone=0;say('카드를 되살렸어요.')})},
  ask(i){return send('ask',{id:+i},()=>say('선생님에게 요청을 보냈어요.'))},
  get(i){return get(i)},
  unfile(i){return send('unfile',{id:U.open,file:i},()=>say('파일을 지웠어요.'))},
  unask(i){return send('again',{id:+i,text:''},()=>say('수정 요청을 취소했어요.'))},
  reopen(i,n){return send('reopen',{id:+i,ok:n==='1'},()=>{shut();say(n==='1'?'작업 중으로 돌려보냈어요.':'통과를 유지했어요.')})},
  drop(i){return send('drop',{id:+i},()=>{clear('r-');say('초안을 보내지 않았어요.')})},
  fbai(i){U.d['f-t']=fbDraft(card(i));draw()},
  leave(){return send('leave',{},()=>{out();info=null})},
  code(){return send('code',{},()=>say('새 수업 코드를 만들었어요.'))},
  sure(i){U.sure=i||true;draw()}, unsure(){U.sure=false;draw()},
  clear(){return send('clear',{},()=>{U.sure=false;U.gone=0;say('수업 자료를 모두 지웠어요.')})}
};
const F={
  setup:()=>enter('setup',{title:$('k-title').value,groups:+$('k-groups').value,password:$('k-pass').value,sample:$('k-sample').checked}),
  login:()=>enter('login',{password:$('k-pass').value}),
  join:()=>enter('join',{code:$('j-code').value,g:+$('j-g').value,nick:$('j-nick').value,pin:$('j-pin').value}),
  add(){return send('add',{t:$('a-t').value,g:U.look||S.g},()=>{clear('a-');say('할 일에 카드를 추가했어요.')})},
  all(){return send('all',{t:$('t-all').value},()=>{clear('t-');say('모든 모둠에 과제를 추가했어요.')})},
  save(){const fields={};for(const k of ['t','who','due','link','stuck'])if($('c-'+k).value!==U.base[k])fields[k]=$('c-'+k).value;
    /* 내가 고치지 않은 칸은 보내지 않아 다른 사람의 수정이 지워지지 않는다. */
    for(const k in fields)if(!('c-'+k in U.d))delete fields[k];
    return send('save',{id:U.open,fields,base:U.base},()=>{shut();say('저장했어요.')},'save')},
  req(){return send('req',{id:U.open,text:$('r-t').value},()=>{clear('r-');say('확인한 단계를 학생에게 보냈어요.')})},
  online(){return send('online',{hours:+$('o-h').value},()=>{clear('o-');say('온라인 접속을 열었어요.')})},
  url(){return send('url',{url:$('o-u').value},()=>{clear('o-');say('주소를 저장했어요.')},'url')},
  sfb(){return send('sfb',{sid:U.stu,text:$('p-t').value},()=>{clear('p-');say('개인 피드백을 보냈어요.')},'sfb')},
  reflect(){return send('reflect',{did:$('m-did').value,hard:$('m-hard').value,next:$('m-next').value},()=>{clear('m-');say('선생님에게 보냈어요. 수고했어요!')},'reflect')},
  again(){return send('again',{id:U.open,text:$('g-t').value},()=>{clear('g-');say('선생님에게 수정 요청을 보냈어요.')},'again')},
  fb(b){const res=b?.name;if(res)return send('review',{id:U.open,res,text:$('f-t').value},()=>{const m=res==='ok'?'통과로 정했어요.':'보완할 점을 학생에게 보냈어요.';if(U.rv){U.rv.add(U.open);A.next();if(U.rv)say(m)}else{shut();say(m)}},'fb');
    return send('fb',{id:U.open,text:$('f-t').value},()=>{clear('f-');say('피드백을 보냈어요.')})}
};

/* ---- 입력 중에는 화면을 다시 그리지 않는다(한글 조합, 끌기, 목록 선택 보호) ---- */
let dirty=false, composing=false, down=false, typed=0, drag=0;
const busy=()=>composing||down||drag||sending||Date.now()-typed<2500||/^(select-one|date)$/.test(document.activeElement?.type);
document.addEventListener('compositionstart',()=>composing=true);
document.addEventListener('compositionend',()=>composing=false);
document.addEventListener('pointerdown',()=>down=true,true);
for(const n of ['pointerup','pointercancel'])document.addEventListener(n,()=>setTimeout(()=>down=false,50),true);
document.addEventListener('click',e=>{const b=e.target.closest('[data-a]');if(b)A[b.dataset.a](b.dataset.i,b.dataset.n)});
document.addEventListener('submit',e=>{e.preventDefault();composing=false;F[e.target.dataset.f](e.submitter)});
document.addEventListener('input',e=>{const t=e.target;if(t.id&&!t.dataset.s&&t.type!=='password'&&t.type!=='file'){U.d[t.id]=t.type==='checkbox'?t.checked:t.value}typed=Date.now()});
document.addEventListener('change',e=>{const s=e.target.dataset.s;if(e.target.id==='u-f')upload(e.target.files[0]);if(s)send('step',{id:U.open,i:+s,ok:e.target.checked})});
$('dlg').addEventListener('cancel',e=>{e.preventDefault();A.close()});
addEventListener('hashchange',()=>{if(!S){U.err='';draw()}});
const over=l=>document.querySelectorAll('.lane').forEach(x=>x.classList.toggle('over',x===l));
document.addEventListener('dragstart',e=>{const c=e.target.closest?.('[data-c]');if(c){drag=+c.dataset.c;e.dataTransfer.setData('text/plain',String(drag))}});
document.addEventListener('dragover',e=>{const l=e.target.closest('.lane');if(drag&&l){e.preventDefault();over(l)}});
document.addEventListener('drop',e=>{const l=e.target.closest('.lane');if(drag&&l){e.preventDefault();const i=drag;drag=0;over();A.move(i,l.dataset.l)}});
document.addEventListener('dragend',()=>{drag=0;down=false;over()});

/* 연결이 끊기면 간격을 늘려 가며 다시 잇는다. 여럿이 한꺼번에 몰리지 않게 조금씩 어긋나게 한다. */
let fails=0, wake=()=>{};
const nap=ms=>new Promise(r=>{const t=setTimeout(r,ms);wake=()=>{clearTimeout(t);r()}});
async function loop(){
  for(;;){
    const began=Date.now(), idle=document.hidden||!token||!S;let pause;
    try{
      if(!sending)await pull(idle||fails?0:20); /* 끊긴 뒤에는 바로 답을 받아 복구를 확인한다. */
      fails=0;pause=document.hidden?10000:!token||!S?3000+Math.random()*2000:!dirty&&Date.now()-began<1000?2000:300;
    }catch(e){
      if(!e.status&&++fails>1)$('net').hidden=false;
      pause=Math.min(8000,500*2**fails)*(.6+Math.random()*.4);
    }
    if(dirty&&!busy())draw();
    await nap(pause);
  }
}
setInterval(()=>{if(dirty&&!busy())draw()},400);
setInterval(()=>{if(teacher()&&!document.hidden)dirty=true},30000);  /* 기다린 시간 표시를 새로 고친다. */
document.addEventListener('visibilitychange',()=>{if(!document.hidden)wake()});
addEventListener('online',()=>wake());
// 화면을 다시 그려도 펼친 상태를 지킨다.
document.addEventListener('toggle',e=>{if(e.target.id&&e.target.isConnected)U.op[e.target.id]=e.target.open},true);
loop();
}
