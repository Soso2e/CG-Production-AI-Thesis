
"use strict";
const $=q=>document.querySelector(q), stage=$('#stage'), slides=window.SLIDES;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const svg=(inner,alt)=>'<svg viewBox="0 0 720 530" role="img" aria-label="'+esc(alt)+'" xmlns="http://www.w3.org/2000/svg">'+inner+'</svg>';
const row=(a,b,i,k,color='')=>'<div class="row '+color+(i<=k?' seen':'')+(i===k?' current':'')+'"><span class="chip">'+esc(a)+'</span><span>'+esc(b)+'</span></div>';
const metric=(n,txt)=>'<div class="metric">'+esc(n)+'</div><div class="quiet">'+esc(txt)+'</div>';
const meter=n=>'<div class="meter"><span style="width:'+n+'%"></span></div>';
const gridBg='<defs><pattern id="dots" width="23" height="23" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r="1.4" fill="#cfdbf3"/></pattern></defs><rect width="720" height="530" fill="#f4f7ff"/><rect width="720" height="530" fill="url(#dots)"/>';
const lab=(x,y,s,size=25,color='#13223a')=>'<text x="'+x+'" y="'+y+'" font-size="'+size+'" font-weight="750" fill="'+color+'">'+esc(s)+'</text>';
function opening(){return svg(gridBg+
'<g class="camera"><rect x="96" y="134" width="274" height="227" rx="28" fill="#192e65"/><path d="M147 243h55l32-49 36 88 45-54" fill="none" stroke="#89abff" stroke-width="6" stroke-linejoin="round"/><circle cx="147" cy="243" r="8" fill="#99ecdd"/><circle cx="315" cy="228" r="8" fill="#99ecdd"/>'+lab(148,318,'LLM',32,'white')+'</g>'+
'<g class="person reveal"><path d="M387 260h67" stroke="#a0b3d6" stroke-width="4" stroke-dasharray="7 8"/><circle cx="537" cy="216" r="47" fill="#c0d9ff"/><path d="M460 356q0-86 77-86t77 86z" fill="#355dac"/><path d="M551 218q8 9 18 0" stroke="#19366e" stroke-width="3" fill="none"/><rect x="554" y="87" width="90" height="73" rx="22" fill="#e1ebff" stroke="#b6cdf7"/>'+lab(585,140,'?',44,'#224ecd')+lab(490,401,'Artist')+'</g>'+
'<g class="question2 reveal">'+lab(96,476,'What should we let AI do?',32,'#224ecd')+'</g>', 'Language model, then a pullback reveals an artist asking where it belongs.');}
function mesh(){let wire='';const pts=[[371,81],[426,116],[444,186],[406,240],[335,236],[295,181],[314,109],[369,145],[407,172],[341,184],[366,224],[329,264],[417,263],[260,316],[484,316],[291,396],[442,396],[347,434],[392,434],[369,317],[368,364]];
for(const [a,b] of [[0,1],[1,2],[2,3],[3,4],[4,5],[5,6],[6,0],[0,7],[1,7],[1,8],[2,8],[3,8],[3,10],[4,10],[4,9],[5,9],[6,7],[6,9],[7,8],[7,9],[8,9],[8,10],[9,10],[4,11],[3,12],[11,12],[11,13],[12,14],[13,15],[14,16],[15,17],[16,18],[17,18],[11,19],[12,19],[13,19],[14,19],[15,20],[16,20],[17,20],[18,20],[19,20]])wire+='<path d="M'+pts[a]+'L'+pts[b]+'"/>';
return svg(gridBg+'<path d="M369 81 426 116 444 186 406 244 417 263 484 316 442 396 392 434 347 434 291 396 260 316 329 264 335 236 295 181 314 109Z" fill="#dce8ff" stroke="#224ecd" stroke-width="4"/><path class="focus" d="M369 92 423 123 435 182 405 228 341 225 310 177 326 113Z" fill="#68cfbf"/><g class="detail" stroke="#5478b7" stroke-width="2.2" fill="none">'+wire+'</g><path d="M427 151h75l30-38" fill="none" stroke="#087e77" stroke-width="3"/>'+lab(493,99,'Face priority',22,'#087e77')+lab(25,496,'Schematic mesh · not an experimental image',20,'#455877'),'Stylized wireframe of a character; face priority and mesh simplification.');}
function tileIcon(check){return '<svg viewBox="0 0 150 108" aria-hidden="true"><path d="M20 79 43 20 114 26 132 83 64 95Z M43 20l21 75 50-69M20 79l94-53 18 57-89-63" fill="none" stroke="#5076bd" stroke-width="2"/>'+ (check?'<circle cx="108" cy="79" r="22" fill="#087e77"/><path d="m98 80 7 6 12-13" stroke="white" stroke-width="4" fill="none"/>':'<circle cx="58" cy="57" r="17" fill="#c5d6f8"/>')+'</svg>';}
function graphic(s,k){const kind=s[3], b=s[4][k], cues=s[4];
if(kind==='opening')return opening();
if(kind==='mesh')return mesh();
if(kind==='survey')return '<div class="pad">'+metric('85.4%','Negative attitude · N = 1,799')+'<div class="hist" aria-label="62.7% very negative, included within 85.4% negative"><span style="width:62.7%"></span><span style="width:22.7%"></span></div><div class="quiet">62.7% very negative · included in the 85.4%</div>'+(k===1?'<p class="quiet"><b>Different use, different response:</b> 26% positive about dynamic difficulty adjustment. Validation and optimization were not surveyed directly.</p>':'<p class="quiet">Quantic Foundry · 2025</p>')+'</div>';
if(kind==='contrast')return '<div class="pair"><div class="tile">'+tileIcon(false)+esc(b[2])+'</div><div class="tile">'+tileIcon(true)+esc(b[3])+'</div></div>';
if(kind==='false')return '<div class="stack">'+row('PASS','0 issues reported',0,0,'good')+(k>=1?row('MISSED','2 expected mismatches · V-02',1,1,'bad'):'')+(k>=2?row('4 / 10','Saved validator definitions reviewed',2,2,'bad'):'')+'</div>';
if(kind==='lod')return k===0?'<div class="stack">'+row('20.65 s','Semantic QEM · overall error 0.104',0,0)+row('21.85 s','Standard QEM · overall error 0.110',0,0)+row('0.20 s','Maya polyReduce · overall error 0.065',0,0,'good')+'<p class="quiet">Humanoid · 25% triangle-count target</p></div>':'<div class="pad"><p class="quiet">Separate sphere test · LOD2 · region selected by hand</p>'+metric('37.1%','Standard QEM · retained vertices in region')+meter(37.1)+metric('82.8%','Semantic QEM · retained vertices in region')+meter(82.8)+(k===2?'<p class="quiet"><b>Not evidence of LLM intent recognition.</b></p>':'')+'</div>';
if(kind==='results'){const values=[['WORKED','Read-only · approved operation · Undo','good'],['STOPPED','Missing LOD conditions · no end-to-end completion','bad'],['179','Automated tests · not Maya production runs','']];return '<div class="stack">'+values.map((v,i)=>row(v[0],v[1],i,k,v[2])).join('')+'</div>';}
return '<div class="stack">'+cues.map((v,i)=>row(kind==='flow'?v[2]:String(i+1).padStart(2,'0'),kind==='flow'?v[3]:v[2],i,k,i===3&&s[0]==='Safety'?'bad':i===2&&kind==='flow'?'good':'')).join('')+'</div>';
}
const parse=()=>{const m=location.hash.match(/^#(\d+)(?:\.(\d+))?$/);return m?[Math.min(slides.length-1,Math.max(0,+m[1]-1)),+(m[2]??1)-1]:[0,0];};
let [p,k]=parse(), previous=-1;
const pad=n=>String(n).padStart(2,'0');
function draw(){
 const s=slides[p];k=Math.max(0,Math.min(s[4].length-1,k));const b=s[4][k];
 if(previous!==p){stage.innerHTML='<article class="'+(p>=previous?'forward':'back')+'"><div><div class="eyebrow"></div><h1></h1><div class="sub"></div><div class="beat"></div></div><div class="visual '+s[3]+'"></div></article>';$('.eyebrow').textContent=s[0];$('h1').textContent=s[1];$('.sub').textContent=s[2];previous=p;}
 const v=$('.visual');v.dataset.beat=k;if(!['opening','mesh'].includes(s[3])||!v.firstChild)v.innerHTML=graphic(s,k);
 $('.beat').innerHTML='<div><strong>'+esc(b[0])+'</strong><p>'+esc(b[1])+'</p></div>';
 $('#count').textContent=pad(p+1)+' / '+slides.length+' · '+(k+1)+' / '+s[4].length;
 $('#progress').style.width=100*(p+(k+1)/s[4].length)/slides.length+'%';
 for(const [id,disabled] of [['prev',p===0],['next',p===slides.length-1],['up',k===0],['down',k===s[4].length-1]]) $('[data-act="'+id+'"]').disabled=disabled;
 history.replaceState(null,'','#'+(p+1)+'.'+(k+1));
 document.title=(p+1)+' · '+s[1]+' | CG Production';
}
function slide(n,last=false){if(n<0||n>=slides.length)return;p=n;k=last?slides[p][4].length-1:0;draw();}
function step(d){const n=k+d;if(n<0||n>=slides[p][4].length)return;k=n;draw();}
function walk(d){if(k+d>=0&&k+d<slides[p][4].length)step(d);else slide(p+d,d<0);}
function full(){if(document.fullscreenElement){document.exitFullscreen?.();return;}if(document.documentElement.requestFullscreen){document.documentElement.requestFullscreen().catch(()=>{});}else if(document.documentElement.webkitRequestFullscreen){document.documentElement.webkitRequestFullscreen();}}
function overview(){const dlg=$('#index');if(dlg.open){dlg.close();return;}$('#grid').innerHTML=slides.map((s,i)=>'<button data-to="'+i+'" aria-current="'+(i===p)+'">'+pad(i+1)+' · '+esc(s[1])+'</button>').join('');dlg.showModal();$('#grid button[aria-current=true]').focus();}
function notes(){const dlg=$('#notes');if(dlg.open){dlg.close();return;}const lines=window.PRIVATE_NOTES?.[p];$('#noteBody').innerHTML='<h3>Slide '+pad(p+1)+' · '+esc(slides[p][1])+'</h3><ol>'+slides[p][4].map(b=>'<li>'+esc(b[1])+'</li>').join('')+'</ol>'+(lines?'<h3>Full rehearsal script</h3>'+lines.map(t=>'<p>'+esc(t)+'</p>').join(''):'');dlg.showModal();}
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;const {act,to,close}=b.dataset;if(close)$('#'+close).close();else if(to!=null){$('#index').close();slide(+to);}else if(act==='prev')slide(p-1);else if(act==='next')slide(p+1);else if(act==='up')step(-1);else if(act==='down')step(1);else if(b.id==='full')full();else if(b.id==='overview')overview();else if(b.id==='notesButton')notes();});
document.addEventListener('keydown',e=>{if(e.ctrlKey||e.metaKey||e.altKey||e.isComposing)return;const dialog=$('dialog[open]');if(dialog){if(['o','n'].includes(e.key.toLowerCase()))dialog.close();return;}if(e.target.closest('input,textarea,select,[contenteditable=true]'))return;const actions={ArrowRight:()=>slide(p+1),ArrowLeft:()=>slide(p-1),ArrowDown:()=>step(1),ArrowUp:()=>step(-1),' ':()=>walk(e.shiftKey?-1:1),PageDown:()=>walk(1),PageUp:()=>walk(-1),Home:()=>slide(0),End:()=>slide(slides.length-1),f:full,o:overview,n:notes};const key=e.key.length===1?e.key.toLowerCase():e.key;if(key===' '&&e.target.closest('button'))return;if(actions[key]){e.preventDefault();actions[key]();}});
window.addEventListener('hashchange',()=>{[p,k]=parse();draw();});
draw();
