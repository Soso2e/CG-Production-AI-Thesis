/* Optional second-window presenter view. No information leaves the browser. */
let presenterWindow=null, presenterTicker=null, elapsedFrom=0, pausedAt=0;
const formatTime=sec=>{const n=Math.max(0,sec|0);return String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0');};
function clockView(){
 if(!presenterWindow||presenterWindow.closed){clearInterval(presenterTicker);presenterTicker=null;return;}
 const target=presenterWindow.document.querySelector('#timer');if(!target)return;
 const sec=elapsedFrom?((pausedAt||performance.now())-elapsedFrom)/1000:0;
 target.textContent=formatTime(sec)+' / 15:00';
 target.classList.toggle('over',sec>=900);
}
function writePresenter(){
 if(!presenterWindow||presenterWindow.closed)return;
 const d=presenterWindow.document,s=slides[p], b=s[4][k];
 d.querySelector('#pos').textContent='Slide '+pad(p+1)+' / '+slides.length+'  ·  Cue '+(k+1)+' / '+s[4].length;
 d.querySelector('h1').textContent=cueHeadline(p,k);
 d.querySelector('#current').textContent=b[1];
 const next=s[4][k+1]?.[0]||slides[p+1]?.[1]||'End of presentation';
 d.querySelector('#nextcue').textContent=next;
 d.querySelector('#bridge').textContent=k===s[4].length-1?(bridges[p]||''):'';
 const lines=window.PRESENTATION_SENTENCES?.[p]||window.PRIVATE_NOTES?.[p];const note=d.querySelector('#script');
 if(note.dataset.page!==String(p)){
  note.dataset.page=String(p);
  note.replaceChildren();
  for(const line of lines||s[4].map(x=>x[1])){const q=d.createElement('p');q.textContent=line;note.append(q);}
  note.scrollTop=0;
 }
 clockView();
}
function openPresenter(){
 if(presenterWindow&&!presenterWindow.closed){presenterWindow.focus();return;}
 if(document.fullscreenElement){openPresenterFallback();return;}
 presenterWindow=window.open('','cgPresenterStage','popup,width=760,height=750');
 if(!presenterWindow){openPresenterFallback();return;}
 const d=presenterWindow.document;d.open();d.write(`<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Presenter view · CG research</title><style>
 body{margin:0;background:#112333;color:#eef7ff;padding:1.2rem;font:18px/1.55 system-ui,sans-serif}header{display:flex;justify-content:space-between;align-items:center;gap:1rem;color:#aad0ef} h1{font-size:clamp(1.6rem,4vw,2.5rem);line-height:1.12;letter-spacing:-.035em;margin:.35em 0}button{font:inherit;color:#f5faff;background:#204057;border:1px solid #7296b4;border-radius:.5rem;padding:.25rem .6rem;cursor:pointer}button:focus-visible{outline:3px solid #aad0ef}#timer{font-variant-numeric:tabular-nums;font-weight:800;color:#dbefbc;white-space:nowrap}#timer.over{color:#ffc3aa}.note{background:#1a3348;padding:.65rem 1rem;border-radius:.85rem;margin-top:.7rem}.note p{margin:.22rem 0}h2{margin:.65rem 0 .1rem;font-size:1.1rem;color:#aad0ef}#script{max-height:39vh;overflow:auto;overscroll-behavior:contain}.next{color:#aad0ef;font-size:.92rem}.keys{display:flex;gap:.4rem;flex-wrap:wrap;align-items:center}small{color:#a8c0d4}</style><body><header><span id="pos"></span><span id="timer"></span></header><h1></h1><div class="note"><p id="current"></p><p class="next">Next: <span id="nextcue"></span></p><p id="bridge"></p></div><h2>Slide script</h2><div id="script" tabindex="0"></div><div class="keys"><button data-k="left" aria-label="Previous slide">←</button><button data-k="up" aria-label="Previous reveal">↑</button><button data-k="down" aria-label="Next reveal">↓</button><button data-k="right" aria-label="Next slide">→</button><button data-k="timer" aria-label="Start or pause timer">Start / pause timer</button><button data-k="reset" aria-label="Reset timer">Reset</button></div><small>Keep this window on the presenter display. Only the other window should be projected.</small></body></html>`);d.close();
 const timer=()=>{
  if(!elapsedFrom)elapsedFrom=performance.now();
  else if(pausedAt){elapsedFrom+=performance.now()-pausedAt;pausedAt=0;}
  else pausedAt=performance.now();
  clockView();
 };
 const actions={left:()=>slide(p-1),right:()=>slide(p+1),up:()=>step(-1),down:()=>step(1),timer,reset:()=>{elapsedFrom=0;pausedAt=0;clockView();}};
 d.addEventListener('click',e=>{const key=e.target.closest('button')?.dataset.k;if(key)actions[key]?.();});
 d.addEventListener('keydown',e=>{
  if(e.altKey||e.ctrlKey||e.metaKey)return;
  if(e.target.closest('#script')&&['ArrowUp','ArrowDown','PageDown','PageUp',' '].includes(e.key))return;
  const dir={ArrowLeft:'left',ArrowRight:'right',ArrowUp:'up',ArrowDown:'down'};
  if(dir[e.key]){e.preventDefault();actions[dir[e.key]]();}
  else if(e.key===' '&&!e.target.closest('button')){e.preventDefault();walk(e.shiftKey?-1:1);}
 });
 if(!presenterTicker)presenterTicker=setInterval(clockView,250);
 writePresenter();
}
function openPresenterFallback(){
 notes();
 const msg=document.createElement('p');
 msg.textContent='For a separate presenter window, open this file in a desktop browser and press P before entering full screen. These cues are the fallback.';
 $('#noteBody').prepend(msg);
}
