
"use strict";
const $=q=>document.querySelector(q), stage=$('#stage'), slides=window.SLIDES;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const svg=(inner,alt)=>'<svg viewBox="0 0 720 530" role="img" aria-label="'+esc(alt)+'" xmlns="http://www.w3.org/2000/svg">'+inner+'</svg>';
const meter=n=>'<div class="meter"><span style="width:'+n+'%"></span></div>';
const lab=(x,y,s,size=25,color='#13223a')=>'<text x="'+x+'" y="'+y+'" font-size="'+size+'" font-weight="750" fill="'+color+'">'+esc(s)+'</text>';
const parse=()=>{const m=location.hash.match(/^#(\d+)(?:\.(\d+))?$/);return m?[Math.min(slides.length-1,Math.max(0,+m[1]-1)),+(m[2]??1)-1]:[0,0];};
let [p,k]=parse(), previous=-1, lastCue=-1;
const pad=n=>String(n).padStart(2,'0');
function draw(){
 const s=slides[p];k=Math.max(0,Math.min(s[4].length-1,k));const b=s[4][k];
 const changed=previous!==p, oldP=previous, oldK=lastCue;
 if(!stage.firstElementChild)stage.innerHTML='<article><div class="sceneTop"><h1></h1></div><div class="workspace"><div class="visual"></div></div><div class="bridgeLine" aria-hidden="true"></div></article>';
 const v=$('.visual:not(.leaving)'),workspace=$('.workspace'), dir=p===previous?Math.sign(k-lastCue):Math.sign(p-previous);
 const retain=!changed&&[0,5,6].includes(p)&&v.firstChild;
 if(!retain){
   const next=document.createElement('div');next.className='visual '+s[3];next.dataset.beat=k;
   next.innerHTML=visualInk(stageArt(s,p,k));
   // Cross-pan two scene layers inside a single fixed canvas. No blank page between scenes.
   workspace.querySelectorAll('.leaving').forEach(el=>el.remove());
   if(v.firstChild&&v.animate&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
     v.classList.add('leaving');v.setAttribute('aria-hidden','true');
     v.animate([{opacity:Math.max(.28,Number(getComputedStyle(v).opacity)),transform:getComputedStyle(v).transform},{opacity:0,transform:'translateX('+(-dir*48)+'px) scale(.975)'}],{duration:370,easing:'cubic-bezier(.22,.7,.2,1)',fill:'forwards'}).finished.then(()=>v.remove(),()=>v.remove());
     workspace.prepend(next);
     next.animate([{opacity:.14,transform:'translateX('+(dir*50)+'px) scale(.98)'},{opacity:1,transform:'none'}],{duration:490,easing:'cubic-bezier(.2,.8,.2,1)'});
   } else v.replaceWith(next);
 } else {v.dataset.beat=k;v.querySelector('.sceneFoot').textContent=sceneFoot[p][k];}
 stage.dataset.slide=String(p+1);stage.dataset.cue=String(k+1);
 $('#chapter').textContent=story[p];
 $('h1').textContent=headlines[p][k];
 $('.bridgeLine').textContent=(k===s[4].length-1&&trail[p])||'';
 if(!$('#rail').firstChild)$('#rail').innerHTML=slides.map(()=>'<i></i>').join('');
 Array.from($('#rail').children).forEach((n,i)=>{n.className=i===p?'now':i<p?'done':'';});
 previous=p;lastCue=k;
 $('#count').textContent=pad(p+1)+' / '+slides.length+' · '+(k+1)+' / '+s[4].length;
 $('#progress').style.width=100*(p+(k+1)/s[4].length)/slides.length+'%';
 for(const [id,disabled] of [['prev',p===0],['next',p===slides.length-1],['up',k===0],['down',k===s[4].length-1]]) $('[data-act="'+id+'"]').disabled=disabled;
 history.replaceState(null,'','#'+(p+1)+'.'+(k+1));
 if(typeof writePresenter==='function')writePresenter();
 document.title=(p+1)+' · '+s[1]+' | CG Production';
}
function slide(n,last=false){if(n<0||n>=slides.length)return;p=n;k=last?slides[p][4].length-1:0;draw();}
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
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;const {act,to,close}=b.dataset;if(close)$('#'+close).close();else if(to!=null){$('#index').close();slide(+to);}else if(act==='prev')slide(p-1);else if(act==='next')slide(p+1);else if(act==='up')step(-1);else if(act==='down')step(1);else if(b.id==='full')full();else if(b.id==='overview')overview();else if(b.id==='notesButton')notes();if(act&&e.detail>0)stage.focus({preventScroll:true});});
for(const dialog of document.querySelectorAll('dialog'))dialog.addEventListener('close',()=>stage.focus({preventScroll:true}));
document.addEventListener('keydown',e=>{if(e.ctrlKey||e.metaKey||e.altKey||e.isComposing)return;const dialog=$('dialog[open]');if(dialog){if(['o','n','e'].includes(e.key.toLowerCase()))dialog.close();return;}if(e.target.closest('input,textarea,select,[contenteditable=true]'))return;const actions={ArrowRight:()=>slide(p+1),ArrowLeft:()=>slide(p-1),ArrowDown:()=>step(1),ArrowUp:()=>step(-1),' ':()=>walk(e.shiftKey?-1:1),PageDown:()=>walk(1),PageUp:()=>walk(-1),Home:()=>slide(0),End:()=>slide(slides.length-1),f:full,o:overview,n:notes,p:openPresenter,e:showEvidence,h:()=>document.body.classList.toggle('showControls'),l:()=>document.body.classList.toggle('lightStage')};const key=e.key.length===1?e.key.toLowerCase():e.key;if(key===' '&&e.target.closest('button'))return;if(actions[key]){e.preventDefault();actions[key]();}});
window.addEventListener('hashchange',()=>{[p,k]=parse();draw();});

