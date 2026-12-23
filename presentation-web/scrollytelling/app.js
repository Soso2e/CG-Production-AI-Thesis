
"use strict";
const $=q=>document.querySelector(q), stage=$('#stage'), baseSlides=window.SLIDES;
let slides=baseSlides;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const svg=(inner,alt)=>'<svg viewBox="0 0 720 530" role="img" aria-label="'+esc(alt)+'" xmlns="http://www.w3.org/2000/svg">'+inner+'</svg>';
const meter=n=>'<div class="meter"><span style="width:'+n+'%"></span></div>';
const lab=(x,y,s,size=25,color='#13223a')=>'<text x="'+x+'" y="'+y+'" font-size="'+size+'" font-weight="750" fill="'+color+'">'+esc(s)+'</text>';
const parse=()=>{const m=location.hash.match(/^#(\d+)(?:\.(\d+))?$/);return m?[Math.min(slides.length-1,Math.max(0,+m[1]-1)),+(m[2]??1)-1]:[0,0];};
let [p,k]=parse(), previous=-1, lastCue=-1, previousMapped=-1, scroller=null, scrollGuard=0, frame=0, layoutPositions=null;
const pad=n=>String(n).padStart(2,'0');
const cueHeadline=(i,j)=>sentencePlan[i][j][1];
const reduced=()=>matchMedia('(prefers-reduced-motion: reduce)').matches;
function sizeStory(){
 if(!scroller)return;
 const h=scroller.clientHeight, mobile=innerWidth<=760;
 if(h<50)return;
 layoutPositions=null;
 scroller.style.setProperty('--story-width',scroller.clientWidth+'px');
 const pin=Math.round(h*(mobile?.56:1));
 scroller.style.setProperty('--story-window',h+'px');
 scroller.style.setProperty('--pin-height',pin+'px');
 scroller.style.setProperty('--step-height',Math.max(mobile?132:164,Math.round(h*(mobile?.33:.43)))+'px');
 scroller.style.setProperty('--rail-top',Math.round(mobile?h*.13:h*.46)+'px');
 scroller.style.setProperty('--rail-bottom',Math.round(h*(mobile?.52:.48))+'px');
}
function beatPositions(){
 if(layoutPositions)return layoutPositions;
 const root=scroller.getBoundingClientRect(), focus=root.height*(innerWidth<=760?.69:.46);
 return layoutPositions=Array.from(scroller.querySelectorAll('.readingStep'),q=>{
   const title=q.querySelector('h2').getBoundingClientRect();
   return title.top-root.top+scroller.scrollTop-focus;
 });
}
function syncScroll(wanted,smooth){
 if(!scroller||!scroller.clientHeight)return;
 const q=beatPositions()[wanted];if(q===undefined)return;
 const top=Math.max(0,q);
 if(Math.abs(scroller.scrollTop-top)>2){
   scrollGuard=performance.now()+(smooth?570:70);
   scroller.scrollTo({top,behavior:smooth&&!reduced()?'smooth':'instant'});
 }
}
function startManuscript(){
 slides=baseSlides.map((s,i)=>[...s.slice(0,4),sentencePlan[i].map((j,k)=>[j[1],window.PRESENTATION_SENTENCES?.[i]?.[k]||j[1]])]);
 draw();
}
function analog(positions,top){
 const mix=(from,to)=>{
   if(positions[from]===undefined||positions[to]===undefined)return 0;
   if(reduced())return k>=to?1:0;
   return Math.min(1,Math.max(0,(top-positions[from])/Math.max(1,positions[to]-positions[from])));
 };
 stage.style.setProperty('--opening-reveal',p===0?mix(2,3):0);
 stage.style.setProperty('--mesh-reveal',p===6?mix(6,7):0);
 stage.style.setProperty('--error-reveal',p===5?mix(3,4):0);
 stage.dataset.analogError=String(p===5&&top>positions[3]-12&&top<positions[4]+18);
}
function scrolled(){
 if(frame)return;
 frame=requestAnimationFrame(()=>{
   frame=0;
   const positions=beatPositions(), top=scroller.scrollTop;
   let index=0;while(index+1<positions.length&&top>=positions[index+1]-18)index++;
   const prev=positions[index]||0,next=positions[index+1]??prev+scroller.clientHeight;
   const v=Math.min(1,Math.max(0,(top-prev)/Math.max(1,next-prev)));
   stage.style.setProperty('--scroll-phase',String(v));
   stage.style.setProperty('--scroll-line',String(top)+'px');
   if(performance.now()>=scrollGuard&&index!==k){k=index;draw('native');}
   analog(positions,top);
 });
}
function setupManuscript(){
 stage.innerHTML='<article><div class="sceneTop"><div><div class="sceneChapter"></div><h1></h1></div><button class="cueHint" data-act="walk"></button></div><div class="workspace" aria-label="Read vertically within this page" tabindex="0"><div class="scrolly"><div class="figurePin"><div class="figureType"></div><div class="artMount"><div class="visual"></div></div><div class="figureLabel"></div></div><div class="cueScroll"></div></div></div></article>';
 scroller=$('.workspace');
 scroller.addEventListener('scroll',scrolled,{passive:true});
 scroller.addEventListener('wheel',()=>{scrollGuard=0;},{passive:true});
 let touch=null;
 scroller.addEventListener('touchstart',e=>{scrollGuard=0;const t=e.touches[0];touch=t&&[t.clientX,t.clientY];},{passive:true});
 scroller.addEventListener('touchend',e=>{if(!touch)return;const t=e.changedTouches[0];if(!t)return;const dx=touch[0]-t.clientX,dy=touch[1]-t.clientY;touch=null;if(Math.abs(dx)>70&&Math.abs(dx)>Math.abs(dy)*1.65)slide(p+Math.sign(dx));},{passive:true});
 if(window.ResizeObserver)new ResizeObserver(()=>{sizeStory();syncScroll(k,false);}).observe(scroller);
 else window.addEventListener('resize',()=>requestAnimationFrame(()=>{sizeStory();syncScroll(k,false);}),{passive:true});
}
function draw(source){
 const s=slides[p];k=Math.max(0,Math.min(s[4].length-1,k));
 const changed=previous!==p,m=sentencePlan[p][k][0],shift=changed?Math.sign(p-previous):Math.sign(k-lastCue),intro=previous<0;
 if(!stage.firstElementChild)setupManuscript();
 if(changed){
   if(frame){cancelAnimationFrame(frame);frame=0;}
   scrollGuard=performance.now()+110;
   const rail=$('.cueScroll');
   rail.innerHTML=s[4].map(([label,line],i)=>
    '<section class="readingStep" data-reading="'+i+'"><div class="stepNo">'+pad(i+1)+'</div><div><h2>'+esc(label)+'</h2>'+(line===label?'':'<p>'+esc(line)+'</p>')+'</div></section>'
   ).join('')+
   '<div class="chapterExit">'+(bridges[p]?'<p>'+esc(bridges[p])+'</p>':'')+
   (p<slides.length-1?'<button data-act="next">Next page <span aria-hidden="true">→</span><small>'+esc(baseSlides[p+1][1])+'</small></button>':'<button data-act="first">Back to the opening</button>')+'</div>';
   scroller.scrollTop=0;
   if(!intro&&!reduced()&&rail.animate)rail.animate([{opacity:.45,transform:'translateX('+(shift*17)+'%)'},{opacity:1,transform:'none'}],{duration:570,easing:'cubic-bezier(.22,.76,.22,1)'});
 }
 if(changed){
   $('#chapter').textContent=story[p];
   $('.sceneChapter').textContent=pad(p+1)+'  /  '+baseSlides[p][0];
   $('h1').textContent=pageHeadlines[p];
   sizeStory();
 }
 if(source!=='native')syncScroll(k,!changed); 
 const mount=$('.artMount'),v=$('.visual:not(.leaving)');
 const markup=visualInk(sentenceArtwork(baseSlides[p],p,k,m));
 const stableArtwork=!changed&&v.currentMarkup===markup;
 const sharedShape=!changed&&[0,5,6].includes(p)&&v.firstChild&&!(p===5&&[8].includes(k)||p===5&&[8].includes(lastCue)||p===6&&[3].includes(k)||p===6&&[3].includes(lastCue));
 if(stableArtwork||sharedShape){
   v.dataset.beat=m;v.dataset.sentence=k;
   if(sharedShape&&m!==previousMapped)v.querySelector('.sceneFoot').textContent=sceneFoot[p][m]||'';
   v.currentMarkup=markup;
 }else{
   const next=document.createElement('div');next.className='visual '+s[3];next.dataset.beat=m;next.dataset.sentence=k;
   next.innerHTML=markup;next.currentMarkup=markup;
   mount.querySelectorAll('.leaving').forEach(el=>el.remove());
   if(v.firstChild&&shift&&v.animate&&!reduced()){
     v.classList.add('leaving');v.setAttribute('aria-hidden','true');mount.prepend(next);
     const axis=changed?'X':'Y',travel=changed?42:11,duration=changed?680:385,easing='cubic-bezier(.22,.76,.22,1)';
     v.animate([{opacity:Math.max(.30,Number(getComputedStyle(v).opacity)),transform:getComputedStyle(v).transform},{opacity:0,transform:'translate'+axis+'('+(-shift*travel)+'%) scale(.97)'}],{duration,easing,fill:'forwards'}).finished.then(()=>v.remove(),()=>v.remove());
     next.animate([{opacity:.12,transform:'translate'+axis+'('+(shift*travel)+'%) scale(.985)'},{opacity:1,transform:'none'}],{duration,easing});
   }else v.replaceWith(next);
 }
 stage.dataset.slide=String(p+1);stage.dataset.cue=String(k+1);stage.dataset.axis=changed?'x':'y';
 stage.style.setProperty('--pan-x',(-p*21)+'px');
 $('.figureLabel').textContent=cueHeadline(p,k);
 $('.figureType').textContent=figureKind(p,k);
 $('.cueHint').textContent=k===s[4].length-1?(p===slides.length-1?'End of presentation':'Next page  →'):'Read down  ↓';
 $('.cueHint').disabled=p===slides.length-1&&k===s[4].length-1;
 scroller.querySelectorAll('.readingStep').forEach((el,i)=>{el.dataset.state=i===k?'active':i<k?'past':'queued';if(i===k)el.setAttribute('aria-current','step');else el.removeAttribute('aria-current');});
 if(!$('#rail').firstChild)$('#rail').innerHTML=baseSlides.map(()=>'<i></i>').join('');
 Array.from($('#rail').children).forEach((n,i)=>{n.className=i===p?'now':i<p?'done':'';});
 previous=p;lastCue=k;previousMapped=m;
 $('#count').textContent='Page '+pad(p+1)+' / '+slides.length+'  ·  '+(k+1)+' / '+s[4].length;
 $('#progress').style.width=100*(p+(k+1)/s[4].length)/slides.length+'%';
 for(const [id,disabled] of [['prev',p===0],['next',p===slides.length-1],['up',k===0],['down',k===s[4].length-1]]) $('footer [data-act="'+id+'"]').disabled=disabled;
 history[source==='page'?'pushState':'replaceState'](null,'','#'+(p+1)+'.'+(k+1));
 analog(beatPositions(),scroller.scrollTop);
 if(typeof writePresenter==='function')writePresenter();
 document.title=(p+1)+' · '+s[1]+' | CG Production';
}
function slide(n,last=false){if(n<0||n>=slides.length)return;const changesPage=n!==p;p=n;k=last?slides[p][4].length-1:0;draw(changesPage?'page':'key');}
function step(d){const n=k+d;if(n<0||n>=slides[p][4].length)return;k=n;draw();}
function walk(d){if(k+d>=0&&k+d<slides[p][4].length)step(d);else slide(p+d,d<0);}
function full(){if(document.fullscreenElement){document.exitFullscreen?.();return;}if(document.documentElement.requestFullscreen){document.documentElement.requestFullscreen().catch(()=>{});}else if(document.documentElement.webkitRequestFullscreen){document.documentElement.webkitRequestFullscreen();}}
function overview(){const dlg=$('#index');if(dlg.open){dlg.close();return;}$('#grid').innerHTML=slides.map((s,i)=>'<button data-to="'+i+'" aria-current="'+(i===p)+'">'+pad(i+1)+' · '+esc(s[1])+'</button>').join('');dlg.showModal();$('#grid button[aria-current=true]').focus();}
function notes(){const dlg=$('#notes');if(dlg.open){dlg.close();return;}const lines=window.PRIVATE_NOTES?.[p];$('#noteBody').innerHTML='<h3>Slide '+pad(p+1)+' · '+esc(slides[p][1])+'</h3><ol>'+slides[p][4].map(b=>'<li>'+esc(b[1])+'</li>').join('')+'</ol>'+(lines?'<h3>Full rehearsal script</h3>'+lines.map(t=>'<p>'+esc(t)+'</p>').join(''):'')+(bridges[p]?'<h3>Optional hand-off</h3><p>'+esc(bridges[p])+'</p>':'');dlg.showModal();}
function showEvidence(){
 const dlg=$('#evidence');
 if(dlg.open){dlg.close();return;}
 $('#evidenceBody').innerHTML=sourceNotes.map(([name,claim])=>'<section><h3>'+esc(name)+'</h3><p>'+esc(claim)+'</p></section>').join('');
 dlg.showModal();
}
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;const {act,to,close}=b.dataset;if(close)$('#'+close).close();else if(to!=null){$('#index').close();slide(+to);}else if(act==='prev')slide(p-1);else if(act==='next')slide(p+1);else if(act==='first')slide(0);else if(act==='walk')walk(1);else if(act==='up')step(-1);else if(act==='down')step(1);else if(b.id==='full')full();else if(b.id==='overview')overview();else if(b.id==='notesButton')notes();if(act&&e.detail>0)stage.focus({preventScroll:true});});
for(const dialog of document.querySelectorAll('dialog'))dialog.addEventListener('close',()=>stage.focus({preventScroll:true}));
document.addEventListener('keydown',e=>{if(e.ctrlKey||e.metaKey||e.altKey||e.isComposing)return;const dialog=$('dialog[open]');if(dialog){if(['o','n','e'].includes(e.key.toLowerCase()))dialog.close();return;}if(e.target.closest('input,textarea,select,[contenteditable=true]'))return;const actions={ArrowRight:()=>slide(p+1),ArrowLeft:()=>slide(p-1),ArrowDown:()=>step(1),ArrowUp:()=>step(-1),' ':()=>walk(e.shiftKey?-1:1),PageDown:()=>walk(1),PageUp:()=>walk(-1),Home:()=>slide(0),End:()=>slide(slides.length-1),f:full,o:overview,n:notes,p:openPresenter,t:()=>document.body.classList.toggle('hideText'),e:showEvidence,h:()=>document.body.classList.toggle('showControls'),l:()=>document.body.classList.toggle('lightStage')};const key=e.key.length===1?e.key.toLowerCase():e.key;if(key===' '&&e.target.closest('button'))return;if(actions[key]){e.preventDefault();actions[key]();}});
function readLocation(){const [page,beat]=parse();if(page===p&&beat===k)return;p=page;k=beat;draw('history');}
window.addEventListener('hashchange',readLocation);
window.addEventListener('popstate',readLocation);

