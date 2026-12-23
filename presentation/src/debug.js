/* Offline rehearsal narration. The audience window owns rehearsal state. */
const debugClips=/*DEBUG_AUDIO*/{};
const debugBadge=document.getElementById('debugBadge');
let debugMode=false, debugAudio=null, debugOwner=null, debugEpoch=0;
const debugKeys=new Set();
const pressedDigit=e=>e.key==='1'||e.key==='2'?e.key:null;
function stopDebugAudio(){
  ++debugEpoch;
  if(debugAudio){debugAudio.pause();debugAudio.removeAttribute('src');debugAudio.load()}
}
function playDebugStep(i,preferred=window){
  if(!debugMode)return;
  stopDebugAudio();
  const id=idOf(i), clip=debugClips[id];
  if(!clip){debugBadge.title='音声未収録: '+id;flash('音声未収録: '+id);return}
  if(!debugAudio||!debugOwner||debugOwner.closed){
    debugOwner=preferred?.closed||typeof preferred?.Audio!=='function'?window:preferred;
    debugAudio=new debugOwner.Audio();
  }
  const epoch=debugEpoch;
  debugBadge.title='デバッグモード · '+id;
  debugAudio.src='data:audio/mpeg;base64,'+clip;
  const failed=()=>{
    if(!debugMode||epoch!==debugEpoch)return;
    const msg='音声を再生できません。音を出す画面で 1+2 を押して入れ直してください。';
    debugBadge.title=msg;flash(msg);
  };
  try{debugAudio.play().catch(failed)}catch(e){failed()}
}
function debugKeydown(e){
  const digit=pressedDigit(e);
  if(!digit||e.shiftKey)return false;
  e.preventDefault();
  if(e.repeat||debugKeys.has(digit))return true;
  debugKeys.add(digit);
  if(debugKeys.size!==2)return true;
  debugMode=!debugMode;
  debugBadge.hidden=!debugMode;
  document.body.classList.toggle('debug-mode',debugMode);
  if(debugMode)playDebugStep(cur,e.view||window);
  else{stopDebugAudio();debugAudio=null;debugOwner=null}
  return true;
}
function watchDebugKeys(owner){
  owner.addEventListener('keyup',e=>{
    const code=e.code;
    const digit=code==='Digit1'||code==='Numpad1'?'1':code==='Digit2'||code==='Numpad2'?'2':pressedDigit(e);
    if(digit)debugKeys.delete(digit);
  });
  owner.addEventListener('blur',()=>debugKeys.clear());
  owner.addEventListener('pagehide',()=>{
    debugKeys.clear();
    if(debugOwner===owner){stopDebugAudio();debugAudio=null;debugOwner=null}
  });
}
watchDebugKeys(window);
