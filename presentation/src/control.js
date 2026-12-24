/* ================= NAVIGATION =================
   ← → : previous / next page (slides sideways)
   ↑ ↓ / scroll : beats inside the page
   Space : next beat, crossing pages   F : fullscreen   B : black   P : presenter window
   The audience window owns all state; the presenter window only calls into it. */
const view=document.getElementById('view'),rail=document.getElementById('rail'),dots=document.getElementById('dots'),black=document.getElementById('black');
const DARK=[1,6,13];
const THUMB=new URLSearchParams(location.search).has('thumb');
if(THUMB){
  document.documentElement.classList.add('thumb');
  addEventListener('message',e=>{if(!Number.isInteger(e.data?.thumbStep))return;black.style.display=e.data.black?'block':'none';go(e.data.thumbStep)});
}
const FIRST=SCRIPT.map((_,s)=>at(s+1));
SLIDES.forEach((n,s)=>{const b=document.createElement('button');b.title=`${s+1}. ${n}`;b.innerHTML='<i></i>';b.onclick=()=>go(FIRST[s]);rail.appendChild(b)});

/* ---- storage (kept across restarts, per browser) ---- */
const store={
  get(k,d,area){try{const v=(area||localStorage).getItem(k);return v==null?d:JSON.parse(v)}catch(e){return d}},
  set(k,v,area){try{(area||localStorage).setItem(k,JSON.stringify(v));return true}catch(e){return false}}
};
const KEY='thesis-deck:edits:v2',DRAFT='thesis-deck:drafts:v2';
let edits=store.get(KEY,{}),drafts=store.get(DRAFT,{});
const idOf=i=>`${STEPS[i].s}.${STEPS[i].k}`;
const textOf=i=>({say:STEPS[i].say,memo:NOTES[STEPS[i].s-1][STEPS[i].k-1]||'',...edits[idOf(i)]});

/* ---- light / dark ----
   Going dark, a finished disc is only scaled up from the lower right; nothing is repainted. */
let first=true,discAnim=null;
function theme(dark){
  const body=document.body,disc=document.getElementById('disc'),was=body.classList.contains('dark');
  if(was===dark)return;
  discAnim?.cancel();discAnim=null;disc.style.display='none';body.style.background='';body.classList.remove('disc-on');
  body.classList.toggle('dark',dark);
  if(!dark||first||matchMedia('(prefers-reduced-motion:reduce)').matches)return;
  const x=innerWidth*.82,y=innerHeight*.88,r=Math.hypot(Math.max(x,innerWidth-x),Math.max(y,innerHeight-y));
  Object.assign(disc.style,{display:'block',left:x-r+'px',top:y-r+'px',width:2*r+'px',height:2*r+'px'});
  body.style.background='#f4f3ef';body.classList.add('disc-on');
  const mine=discAnim=disc.animate([{transform:'scale(0)'},{transform:'scale(1)'}],{duration:1400,easing:'cubic-bezier(.55,0,.35,1)',fill:'forwards'});
  mine.finished.then(()=>{if(mine!==discAnim)return;body.style.background='';body.classList.remove('disc-on');disc.style.display='none';mine.cancel();discAnim=null}).catch(()=>{});
}

/* ---- horizontal page change: a copy of the old page leaves as the new one arrives ---- */
let ghostPage=null,slideAnims=[];
function endSlide(){slideAnims.forEach(a=>a.cancel());slideAnims=[];ghostPage?.remove();ghostPage=null}
function slidePage(next,dir){
  endSlide();
  ghostPage=document.createElement('div');ghostPage.className='leaving '+(document.body.classList.contains('dark')?'was-dark':'was-light');
  ghostPage.appendChild(stage.cloneNode(true));
  /* bring the new page to its resting layout without transitions, then replay only its entrances */
  stage.classList.add('instant');instant=true;apply(next);
  stage.querySelectorAll('.t.on').forEach(n=>n.classList.remove('on'));
  stage.querySelectorAll('[data-in].in').forEach(n=>n.classList.remove('in'));
  stage.querySelectorAll('svg.wires path.on').forEach(n=>n.classList.remove('on'));
  void stage.offsetWidth;stage.classList.remove('instant');instant=false;
  view.appendChild(ghostPage);apply(next);
  const opt={duration:850,easing:'cubic-bezier(.75,0,.15,1)'};
  slideAnims=[ghostPage.animate([{transform:'translateX(0)',opacity:1},{transform:`translateX(${-1600*dir}px)`,opacity:1}],{...opt,fill:'forwards'}),
              stage.animate([{transform:`translateX(${1600*dir}px)`},{transform:'translateX(0)'}],opt)];
  const mine=ghostPage;slideAnims[0].finished.then(()=>{if(mine===ghostPage)endSlide()}).catch(()=>{});
}

/* ---- 15 minute timer ---- */
const LIMIT=15*60*1000;
const timer=store.get('thesis-deck:timer',{from:0,held:0},sessionStorage);
const elapsed=()=>timer.held+(timer.from?Date.now()-timer.from:0);
const saveTimer=()=>store.set('thesis-deck:timer',timer,sessionStorage);
function timerToggle(){if(timer.from){timer.held=elapsed();timer.from=0}else timer.from=Date.now();saveTimer();tickPres()}
function timerReset(){timer.from=0;timer.held=0;saveTimer();tickPres()}

/* ---- moving ---- */
let cur=0;
function go(i){
  const next=Math.max(0,Math.min(STEPS.length-1,i));
  if(!first&&next===cur)return;
  const from=STEPS[cur].s,to=STEPS[next].s,moved=!first;
  const page=moved&&from!==to&&!matchMedia('(prefers-reduced-motion:reduce)').matches;
  if(page){slidePage(next,to>from?1:-1);cur=next}else{cur=next;apply(cur)}
  theme(DARK.includes(to));first=false;
  [...rail.children].forEach((b,s)=>b.firstChild.style.setProperty('--f',s+1<=to?'100%':'0%'));
  const n=SCRIPT[to-1].length;
  if(dots.childElementCount!==n)dots.innerHTML='<i></i>'.repeat(n);
  [...dots.children].forEach((d,k)=>d.className=k===STEPS[cur].k-1?'now':k<STEPS[cur].k?'seen':'');
  history.replaceState(null,'',`#${idOf(cur)}`);
  if(moved)document.getElementById('help').style.opacity=0;
  if(moved)playDebugStep(cur);
  renderPres();
}
/* the timer starts on the first forward move of the talk */
function forward(i){if(!timer.from&&!timer.held&&i>cur)timerToggle();go(i)}
const nextBeat=()=>forward(cur+1),prevBeat=()=>go(cur-1);
const down=()=>{const i=cur+1;if(i<STEPS.length&&STEPS[i].s===STEPS[cur].s)forward(i)};
const up=()=>{const i=cur-1;if(i>=0&&STEPS[i].s===STEPS[cur].s)go(i)};
const nextPage=()=>{const s=STEPS[cur].s;if(s<SCRIPT.length)forward(FIRST[s])};
const prevPage=()=>{const s=STEPS[cur].s;if(s>1)go(FIRST[s-2])};
function toggleBlack(){black.style.display=black.style.display==='block'?'none':'block';renderPres()}
function fullscreen(doc){
  if(doc.fullscreenElement)return doc.exitFullscreen();
  return doc.documentElement.requestFullscreen();
}

function key(e){
  if(e.metaKey||e.ctrlKey||e.altKey||e.isComposing)return;
  const fromPres=e.view!==window,k=e.key;
  if(fromPres&&editing!=null)return;           /* typing: presentation keys are off */
  if(debugKeydown(e))return;
  const act={ArrowRight:nextPage,ArrowLeft:prevPage,ArrowDown:down,ArrowUp:up,
    ' ':e.shiftKey?prevBeat:nextBeat,Enter:nextBeat,PageDown:nextBeat,PageUp:prevBeat,Backspace:prevBeat,
    Home:()=>go(0),End:()=>go(STEPS.length-1),b:toggleBlack,'.':toggleBlack,p:openPres,
    f:()=>{const d=fromPres?pres.document:document;fullscreen(document).catch(()=>fullscreen(d).then(()=>flash('観客画面の全画面は、観客画面をクリックして F')).catch(()=>flash('観客画面をクリックして F を押してください')))},
    e:fromPres?openEditor:null,'+':fromPres?()=>textSize(6):null,'=':fromPres?()=>textSize(6):null,'-':fromPres?()=>textSize(-6):null,r:fromPres?timerReset:null,t:fromPres?timerToggle:null}[k.length===1?k.toLowerCase():k];
  if(!act)return;
  e.preventDefault();
  if(e.repeat)return;
  act();
}
if(!THUMB)addEventListener('keydown',key);
/* one scroll gesture = one beat (trackpad inertia is swallowed) */
let quiet=0,lock=0;
function wheel(e){
  e.preventDefault();if(editing!=null)return;
  const now=Date.now(),fresh=now-quiet>160;quiet=now;
  if(Math.abs(e.deltaY)<8||Math.abs(e.deltaY)<Math.abs(e.deltaX)||(!fresh&&now-lock<900))return;
  lock=now;e.deltaY>0?down():up();
}
addEventListener('wheel',wheel,{passive:false});
let ty=null,tx=null;
addEventListener('touchstart',e=>{ty=e.touches[0].clientY;tx=e.touches[0].clientX});
addEventListener('touchend',e=>{if(ty==null)return;const dy=ty-e.changedTouches[0].clientY,dx=tx-e.changedTouches[0].clientX;ty=null;
  if(Math.max(Math.abs(dx),Math.abs(dy))<40)return;Math.abs(dx)>Math.abs(dy)?(dx>0?nextPage():prevPage()):(dy>0?down():up())});

/* ================= PRESENTER WINDOW ================= */
let pres=null,editing=null,flashUntil=0;
const $=id=>pres.document.getElementById(id);
const live=()=>pres&&!pres.closed&&pres.document.getElementById('now');
const PRES_HTML=`<!doctype html><html lang="ja"><head><meta charset="utf-8"><title>発表者画面</title><style>
*{box-sizing:border-box;margin:0;padding:0}
body{background:#0f1115;color:#eef0f3;font:16px/1.6 Inter,system-ui,"Hiragino Sans","Yu Gothic UI",sans-serif;height:100vh;display:flex;flex-direction:column;padding:18px 24px;gap:14px;overflow:hidden}
header{display:flex;justify-content:space-between;align-items:center;gap:16px}
#pos{color:#9aa1ad}#pos b{color:#fff;font-size:28px;margin-right:12px}
#time{font:700 56px/1 Inter,system-ui;font-variant-numeric:tabular-nums}
#time.warn{color:#ffb020}#time.over{color:#ff5a4f}
#sub{color:#9aa1ad;font-size:13px;text-align:right}
button{background:#232833;color:#eef0f3;border:1px solid #343b49;border-radius:8px;padding:6px 14px;font:inherit;font-size:14px;cursor:pointer}
button.primary{background:#2457e6;border-color:#2457e6}
main{flex:1;min-height:0;overflow:auto;display:flex;flex-direction:column;gap:14px}
h2{font-size:12px;letter-spacing:.14em;color:#6d93ff;font-weight:600}
u{text-decoration-thickness:.08em;text-underline-offset:.16em;text-decoration-color:#6d93ff}
#now{font-size:var(--say,68px);line-height:1.3;white-space:pre-wrap;flex:none}
#memo{flex:none;font-size:18px;color:#cfd4dc;background:#171b23;border-radius:10px;padding:12px 16px;white-space:pre-wrap}#memo:empty{display:none}
#nextbox{border-top:1px solid #2a303b;padding-top:12px}#next{font-size:calc(var(--say,68px) * .5);line-height:1.4;color:#9aa1ad;white-space:pre-wrap}
#bottom{display:flex;gap:16px;align-items:flex-end}
footer{flex:1;min-width:0;display:flex;flex-wrap:wrap;gap:8px;align-items:center;color:#777f8c;font-size:13px}
#thumb{flex:none;width:clamp(220px,28vw,340px);aspect-ratio:16/9;border:1px solid #343b49;border-radius:8px;pointer-events:none}
#msg{color:#ffb020}
#ed{position:fixed;inset:0;background:#0f1115;padding:18px 24px;display:none;flex-direction:column;gap:10px}
#ed.open{display:flex}
textarea{width:100%;background:#171b23;color:#eef0f3;border:1px solid #343b49;border-radius:10px;padding:12px;font:18px/1.55 Inter,system-ui,"Hiragino Sans","Yu Gothic UI",sans-serif;resize:none}
textarea:focus{outline:2px solid #2457e6}#esay{flex:3}#ememo{flex:4}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
</style></head><body>
<header><div id="pos"></div><div><div id="time"></div><div id="sub"></div></div></header>
<main><h2>NOW</h2><div id="now"></div><div id="memo"></div><div id="nextbox"><h2>NEXT</h2><div id="next"></div></div></main>
<div id="bottom">
<footer>
<button id="bPrevPage">← ページ</button><button id="bNextPage">ページ →</button><button id="bNext" class="primary">次の説明 (Space)</button>
<button id="bEdit">編集 (E)</button><button id="bTimer">開始 / 停止 (T)</button><button id="bReset">タイマー戻す (R)</button><button id="bSmaller">文字を小さく (−)</button><button id="bBigger">文字を大きく (＋)</button><button id="bBlack">暗転 (B)</button>
<span id="msg"></span></footer>
<iframe id="thumb" title="観客画面の縮小表示" tabindex="-1"></iframe>
</div>
<div id="ed">
<div class="row" style="justify-content:space-between"><h2 id="etitle"></h2><span id="estate" style="color:#ffb020;font-size:13px"></span></div>
<div class="row"><h2>読み上げ原稿</h2><button id="euline" title="選択した部分の下線を付ける・外す"><u>下線</u> (Ctrl / ⌘ + U)</button></div><textarea id="esay"></textarea>
<h2>詳細メモ</h2><textarea id="ememo"></textarea>
<div class="row"><button id="esave" class="primary">保存 (Ctrl / ⌘ + S)</button><button id="eclose">閉じる (Esc)</button><button id="erevert">この説明を初期状態に戻す</button>
<span style="flex:1"></span><button id="eexport">全ての編集を書き出す</button><button id="eimport">読み込む</button><input id="efile" type="file" accept=".json,application/json" hidden></div>
</div></body></html>`;

/* reading size in the presenter window, kept across restarts */
let saySize=store.get('deck-say-size',68);
const sentences=t=>t.replace(/([.?!。]["”’]?(?:\[\/u\])?)\s+/g,'$1\n');   /* one sentence per line, on screen only */
/* underline is kept in the script as [u]...[/u]; drawn here without ever parsing the text as HTML */
const UL=/\[u\]([\s\S]*?)\[\/u\]/g;
function paintScript(el,text){
  el.replaceChildren(...text.split(UL).map((part,i)=>{
    if(!(i%2))return pres.document.createTextNode(part);
    const u=pres.document.createElement('u');u.textContent=part;return u;
  }));
}
function textSize(d){
  if(!live())return;saySize=Math.max(26,Math.min(116,saySize+d));pres.document.body.style.setProperty('--say',saySize+'px');
  if(d){store.set('deck-say-size',saySize);flash(`原稿の文字 ${saySize}px`)}
}
function openPres(){
  if(live()){pres.focus();return}
  pres=window.open('','thesis-presenter','width=1000,height=760');
  if(!pres){flashUntil=0;alert('ポップアップがブロックされました。このページのポップアップを許可してから、もう一度 P を押してください。');return}
  pres.document.open();pres.document.write(PRES_HTML);pres.document.close();
  editing=null;
  pres.addEventListener('keydown',presKey);
  watchDebugKeys(pres);
  pres.addEventListener('wheel',e=>{if(editing==null&&!e.target.closest('main'))wheel(e)},{passive:false});
  pres.addEventListener('pagehide',()=>{editing=null});
  const on=(id,fn)=>$(id).addEventListener('click',e=>{fn();if(e.currentTarget.closest('footer'))e.currentTarget.blur()});
  on('bPrevPage',prevPage);on('bNextPage',nextPage);on('bNext',nextBeat);on('bEdit',openEditor);on('bTimer',timerToggle);on('bReset',timerReset);on('bBlack',toggleBlack);on('bSmaller',()=>textSize(-6));on('bBigger',()=>textSize(6));
  on('euline',toggleUnderline);on('esave',saveEdit);on('eclose',closeEditor);on('erevert',revertEdit);on('eexport',exportEdits);on('eimport',()=>$('efile').click());
  $('esay').addEventListener('input',keepDraft);$('ememo').addEventListener('input',keepDraft);$('efile').addEventListener('change',importEdits);
  textSize(0);
  $('thumb').addEventListener('load',syncThumb);
  $('thumb').src=location.href.split(/[?#]/)[0]+'?thumb#'+idOf(cur);
  renderPres();tickPres();
}
/* the small slide is this same file opened with ?thumb; it only follows what it is told */
function syncThumb(){$('thumb').contentWindow?.postMessage({thumbStep:cur,black:black.style.display==='block'},'*')}
function presKey(e){
  if(editing==null)return key(e);
  if(e.isComposing||e.keyCode===229)return;       /* let the IME use Esc */
  if(e.key==='Escape'){e.preventDefault();closeEditor()}
  else if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){e.preventDefault();saveEdit()}
  else if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='u'){e.preventDefault();toggleUnderline()}
}
function flash(msg){if(!live())return;$('msg').textContent=msg;flashUntil=Date.now()+5000}
function renderPres(){
  if(!live())return;syncThumb();const st=STEPS[cur],t=textOf(cur),n=cur+1<STEPS.length?STEPS[cur+1]:null;
  $('pos').innerHTML=`<b>${st.s} / ${SCRIPT.length}</b>説明 ${st.k} / ${SCRIPT[st.s-1].length}${black.style.display==='block'?'　<span style="color:#ff5a4f">● 暗転中</span>':''}<br><span></span>`;
  $('pos').lastChild.textContent=SLIDES[st.s-1];
  if($('now').dataset.step!==String(cur)){$('now').dataset.step=cur;$('now').parentElement.scrollTop=0}
  paintScript($('now'),sentences(t.say));$('memo').textContent=t.memo;
  paintScript($('next'),n?(n.s!==st.s?`【${n.s}ページ】 `:'')+sentences(textOf(cur+1).say):'— 終わり —');
}
function tickPres(){
  if(!live())return;const ms=elapsed(),left=LIMIT-ms,fmt=v=>{const s=Math.floor(Math.abs(v)/1000);return Math.floor(s/60)+':'+String(s%60).padStart(2,'0')};
  $('time').textContent=(left<0?'+':'')+fmt(left<0?left:Math.ceil(left/1000)*1000);
  $('time').className=left<0?'over':left<=3*60000?'warn':'';
  $('sub').textContent=`経過 ${fmt(ms)} / 15:00${timer.from?'':ms?'（停止中）':'（最初に進むと開始）'}`;
  if(Date.now()>flashUntil)$('msg').textContent='';
}
setInterval(tickPres,250);

/* ---- editor (presenter window only; nothing here is ever drawn on the audience screen) ---- */
const fields=()=>({say:$('esay').value,memo:$('ememo').value});
function openEditor(){
  if(!live()||editing!=null)return;
  debugKeys.clear();
  editing=cur;const id=idOf(cur),d=drafts[id],t=d||textOf(cur);
  $('etitle').textContent=`${STEPS[cur].s}ページ・説明${STEPS[cur].k} を編集`;
  $('esay').value=t.say;$('ememo').value=t.memo;$('estate').textContent=d?'未保存の下書きを復元しました':'';
  $('ed').classList.add('open');$('esay').focus();
}
function closeEditor(){if(editing==null)return;editing=null;if(live()){$('ed').classList.remove('open');pres.document.activeElement?.blur();renderPres()}}
function keepDraft(){
  const id=idOf(editing),f=fields(),t=textOf(editing);
  if(f.say===t.say&&f.memo===t.memo)delete drafts[id];else drafts[id]=f;
  store.set(DRAFT,drafts);$('estate').textContent=drafts[id]?'未保存の変更があります':'';
}
/* underline the selection, or remove it when the whole selection already has it */
function toggleUnderline(){
  const box=$('esay'),raw=box.value,chars=[];
  let start=box.selectionStart,end=box.selectionEnd,on=false;
  for(let i=0;i<raw.length;){
    const tag=raw.startsWith('[u]',i)?'[u]':raw.startsWith('[/u]',i)?'[/u]':'';
    if(tag){on=tag==='[u]';i+=tag.length}else{chars.push({c:raw[i],u:on,at:i});i++}
  }
  const picked=chars.filter(x=>x.at>=start&&x.at<end);
  while(picked.length&&/\s/.test(picked[0].c))picked.shift();
  while(picked.length&&/\s/.test(picked[picked.length-1].c))picked.pop();
  if(!picked.length){$('estate').textContent='下線を付けたい文字を選択してください';box.focus();return}
  const add=!picked.every(x=>x.u);picked.forEach(x=>x.u=add);
  let out='',open=false;
  for(const x of chars){
    if(x.u!==open){out+=x.u?'[u]':'[/u]';open=x.u}
    if(x===picked[0])start=out.length;
    out+=x.c;
    if(x===picked[picked.length-1])end=out.length;
  }
  if(open)out+='[/u]';
  box.focus();box.select();
  if(!pres.document.execCommand('insertText',false,out))box.value=out;   /* insertText keeps Ctrl+Z */
  box.setSelectionRange(start,end);keepDraft();
}
function saveEdit(){
  const id=idOf(editing);edits[id]=fields();delete drafts[id];
  const ok=store.set(KEY,edits);store.set(DRAFT,drafts);
  $('estate').textContent=ok?'保存しました':'保存できませんでした。「書き出す」でファイルに残してください';
  renderPres();
}
function revertEdit(){
  const id=idOf(editing);if(!pres.confirm('この説明の原稿とメモを初期状態に戻しますか？'))return;
  delete edits[id];delete drafts[id];store.set(KEY,edits);store.set(DRAFT,drafts);
  const t=textOf(editing);$('esay').value=t.say;$('ememo').value=t.memo;$('estate').textContent='初期状態に戻しました';renderPres();
}
function exportEdits(){
  const a=pres.document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(edits,null,2)],{type:'application/json'}));
  a.download='thesis-deck-notes.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}
async function importEdits(e){
  const file=e.target.files[0];e.target.value='';if(!file)return;
  try{
    const data=JSON.parse(await file.text()),ok=Object.entries(data).filter(([id,v])=>/^\d+\.\d+$/.test(id)&&typeof v?.say==='string'&&typeof v?.memo==='string');
    if(!ok.length)throw 0;
    for(const[id,v]of ok){edits[id]={say:v.say,memo:v.memo};delete drafts[id]}
    store.set(KEY,edits);store.set(DRAFT,drafts);
    const t=textOf(editing);$('esay').value=t.say;$('ememo').value=t.memo;$('estate').textContent=`${ok.length}件を読み込みました`;renderPres();
  }catch(err){$('estate').textContent='このファイルは読み込めませんでした'}
}
addEventListener('pagehide',()=>{if(pres&&!pres.closed)pres.close()});

function fit(){const k=Math.min(innerWidth/1600,innerHeight/900);view.style.transform=`scale(${k}) translate(-50%,-50%)`;dpr=Math.min(1.5,(devicePixelRatio||1)*k)*quality;cv.width=1600*dpr;cv.height=900*dpr}
addEventListener('resize',fit);fit();
addEventListener('hashchange',()=>fromHash());
function fromHash(){let i=0;try{if(location.hash)i=at(location.hash.slice(1))}catch(e){}go(i)}
document.fonts.ready.then(()=>{fromHash();requestAnimationFrame(frame)});
window.deck={go,at,steps:STEPS.length,get index(){return cur},get presenter(){return pres}};
