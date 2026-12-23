/* One visual scene per slide: edit beats in slides.js; short display copy here. */
const headlines=[
 ["Where can AI help?","Where can AI help?","What should we let AI do?"],
 ["Players were concerned.","Could AI support the artist?"],
 ["Creating ≠ checking","Support can still go wrong.","What must we verify?"],
 ["Separate the responsibilities","What might players accept?","What does each part do?","Can the artist stay in control?","Two cases, one design question"],
 ["Start with a requirement","Turn it into a rule","Run it against the scene"],
 ["The check said PASS","But it missed the error","Not a one-off"],
 ["Which details should stay?","Intent becomes settings","The engine reduces the mesh"],
 ["Same triangle target","A separate sphere test","A human chose the region"],
 ["The artist decides","The LLM interprets","The engine executes"],
 ["One request","Select an existing tool","Run the right function"],
 ["Read ≠ edit","Ask before changing","Verify. Undo if supported.","Stop when a condition is missing"],
 ["Read-only","One approved operation","Multiple tools"],
 ["What worked","Where the workflow stopped","What the 179 tests measured"],
 ["Where can AI help?","What should AI be responsible for?"],
 ["Connect intent to verifiable operations","What still needs testing","Thank you"]
];
const evidence = {
  2:[["Create","Check"],["Miss an error","Damage a shape"],["What was asked?","What was checked?"]],
  13:[["Flexibility","More requests"],["Verifiability","More control"]],
};
const sceneLabels={
  3:[['Artist','LLM','Engine'],['Acceptance'],['Responsibility'],['Control'],['AssetChecker','LOD']],
  4:[['Request','Rule','Scene'],['Request','Rule','Scene'],['Request','Rule','Scene']],
  8:[['Artist','LLM','Engine'],['Artist','LLM','Engine'],['Artist','LLM','Engine']],
  9:[['Request','MayaAgent','Maya tools'],['Request','MayaAgent','Maya tools'],['Request','MayaAgent','Maya tools']],
  10:[['Read','Approve','Verify','Stop'],['Read','Approve','Verify','Stop'],['Read','Approve','Verify','Stop'],['Read','Approve','Verify','Stop']],
  11:[['Inspect'],['Approve','Run','Verify'],['Tool A','Tool B','Stop if blocked']],
  14:[['Artist','LLM','Engine'],['Acceptance','Artist benefit','End-to-end'],[]],
};
const sceneFoot={
  0:['Sota Suzuki · Requirement-adaptive AI assistance in CG production','',''],
  1:['Quantic Foundry · 1,799 respondents · 2025','Motivation, not proof of acceptance for validation or optimization'],
  3:['Working hypothesis, before the case studies','','','','Validation and mesh optimization'],
  4:['Example: check a mesh against a triangle budget','LLM proposes the condition','The engine runs the check'],
  5:['0 issues reported','V-02 · two expected mismatches were not reported · illustrative names','Saved validator definitions reviewed · not generation attempts'],
  6:['Example: preserve facial detail for a close-up','LLM proposes region priorities','Schematic, not an experimental mesh'],
  7:['Humanoid · 25% triangle-count target · overall surface error (lower is better)','LOD2 · retained vertices in the selected region','Manual selection does not demonstrate LLM understanding'],
  8:['Set the requirement','Interpret the intent and choose a tool','Check the result against the original request'],
  9:['Natural-language request','MayaAgent routes the request','Use existing implementations'],
  10:['Read-only investigation is separate from action','Review the plan before running it','Check the result against the request','Do not guess a required condition'],
  11:['Scenario-based evaluation','Single operation, with approval','Including stopping behavior · not a productivity comparison'],
  12:['Within the evaluated scope','Missing LOD conditions · not an end-to-end success','Automated implementation tests · not production tasks'],
  13:['Starting point','After the two case studies'],
  14:['Important decisions stay with the artist','Player acceptance, productivity, and complete workflows','Questions?']
};
const dots=(count,filled,base=0)=>'<div class="dotGrid" aria-hidden="true">'+Array.from({length:count},(_,i)=>'<i class="'+(i<filled?'lit':i<base?'muted':'')+'" style="--i:'+i+'"></i>').join('')+'</div>';
const medallion=(letter,kind)=>'<span class="medallion '+kind+'">'+esc(letter)+'</span>';
function showNodes(labels,active){
 const glyph={'Existing tools':'◇',Artist:'A',LLM:'L',Engine:'E',Request:'R',Rule:'✓',Scene:'◇',MayaAgent:'M','Maya tools':'◇',Read:'⌕',Approve:'✓',Verify:'◎',Stop:'Ⅱ'};
 return '<div class="pathVis">'+labels.map((n,i)=>'<div class="pathNode '+(i===active?'active':'')+'">'+medallion(glyph[n]||'0'+(i+1),n==='Stop'?'danger':n==='Engine'||n==='Verify'?'signal':'')+'<b>'+esc(n)+'</b></div>').join('')+'</div>';
}
function openingScene(){
 return '<div class="openingCanvas">'+svg(
 '<defs><linearGradient id="chipface" x1="0" x2="1" y1="0" y2="1"><stop stop-color="#243956"/><stop offset="1" stop-color="#102030"/></linearGradient></defs>'+
 '<g class="orbit-lines" fill="none" stroke="#7b9ab8" stroke-opacity=".25"><circle cx="358" cy="275" r="159"/><circle cx="358" cy="275" r="202"/><path d="M45 275H669M358 68v414" stroke-dasharray="3 10"/></g>'+
 '<g class="camera"><rect x="105" y="147" width="257" height="219" rx="40" fill="url(#chipface)" stroke="#95b7e7" stroke-width="2"/><path d="M150 249h50l32-49 36 82 50-58" stroke="#99cfff" fill="none" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/><circle cx="150" cy="249" r="6" fill="#c9e5ff"/><circle cx="318" cy="224" r="6" fill="#abded4"/>'+lab(204,320,'LLM',27,'#d4e8ff')+'</g>'+
 '<g class="person reveal"><path d="M368 251h82" stroke="#96bbd9" stroke-width="2" stroke-dasharray="4 8"/><circle cx="540" cy="209" r="40" fill="#b4cfe7"/><path d="M463 354q0-89 77-89t77 89z" fill="#598bb5"/>'+lab(503,401,'Artist',25,'#d4e8ff')+'<circle cx="619" cy="130" r="33" fill="#daeac3"/>'+lab(607,144,'?',36,'#17232b')+'</g>',
 'A language model in close-up; the view pulls back to reveal an artist and a question mark.')+'</div>';
}
// Small authored diagrams: the same visual changes meaning as the speaker advances.
function validationReveal(k){
 const tree='<path d="M88 96v190m0-136h80m-80 125h80" fill="none" stroke="#7fa6c8" stroke-width="3" stroke-linecap="round"/>'+lab(62,77,'Group: CHR_',25,'#c9e1f9')+'<path d="M186 115h326q15 0 15 15v39q0 15-15 15H186q-15 0-15-15v-39q0-15 15-15zm0 124h326q15 0 15 15v39q0 15-15 15H186q-15 0-15-15v-39q0-15 15-15z" fill="#193549" stroke="#6e8da6"/>'+lab(199,160,'PROP_body',27,'#f1f6fc')+lab(199,284,'BG_eyes',27,'#f1f6fc');
 return svg(tree+'<g class="revealMismatch"><rect x="169" y="113" width="360" height="73" rx="16" fill="none" stroke="#f99584" stroke-width="4"/><rect x="169" y="237" width="360" height="73" rx="16" fill="none" stroke="#f99584" stroke-width="4"/><path d="m567 142 23 23m0-23-23 23m0 101 23 23m0-23-23 23" stroke="#ff9b8b" stroke-width="6" stroke-linecap="round"/>'+lab(195,377,'Two mismatches the check skipped',25,'#ffad9f')+'</g>','Schematic example of two child meshes whose name prefixes do not match the group.');
}
function workflowSvg(k){
 const rows=[
 ['Read-only',178,88,'#b7d9f6'],
 ['Review plan',430,88,'#b7d9f6'],
 ['Verify / Undo',430,279,'#cce8ac'],
 ['Stop',178,279,'#ff9e8f']
 ];
 return svg('<path d="M234 157H387 M474 202v33 M388 339H237" fill="none" stroke="#5e7c92" stroke-width="3" stroke-dasharray="4 8"/>'+
 rows.map(([name,x,y,col],i)=>'<g class="gNode '+(i===k?'gActive':i<k?'gSeen':'gWait')+'"><rect x="'+(x-82)+'" y="'+y+'" width="220" height="108" rx="30" fill="#193345" stroke="'+col+'" stroke-width="'+(i===k?3:1)+'"/><circle cx="'+(x-48)+'" cy="'+(y+33)+'" r="6" fill="'+col+'"/>'+lab(x-49,y+76,name,25,col)+'</g>').join(''), 'Controlled execution: read-only, review plan, verify or Undo, and stop if needed.');
}
function integratedSvg(k){
 let edges='<path d="M220 218h110 M402 211l133-124 M412 233h129 M401 259l137 108" fill="none" stroke="#668baa" stroke-width="3" stroke-linecap="round"/>';
 return svg(edges+'<g class="gNode '+(k===0?'gActive':'gSeen')+'"><rect x="37" y="176" width="184" height="92" rx="20" fill="#1a364e" stroke="#aacdea"/>'+lab(61,230,'Request',27,'#e5f2ff')+'</g><g class="gNode '+(k===1?'gActive':'gSeen')+'"><circle cx="372" cy="232" r="72" fill="#26496a" stroke="#9ed1ff" stroke-width="2"/>'+lab(306,241,'MayaAgent',25,'#e5f2ff')+'</g>'+
 [['Validation',535,56],['Optimization',535,202],['Other tools',535,349]].map(([name,x,y],i)=>'<g class="gNode '+(k===2&&i===0?'gActive':'gWait')+'"><rect x="'+x+'" y="'+y+'" width="172" height="64" rx="16" fill="#20413f" stroke="#afdecd"/>'+lab(x+15,y+42,name,22,'#d6f3e8')+'</g>').join(''), 'MayaAgent routes an artist request to one of several existing Maya functions.');
}
function cinematicMesh(){
 return svg(
 '<defs><clipPath id="torsoClip"><path d="M304 278 347 250h47l44 32 55 102-47 79H293l-46-79z"/></clipPath></defs>'+
 '<path d="M346 250v-41h48v41l44 32 55 102-47 79H293l-46-79 57-106z" fill="#1b3548" stroke="#afcce8" stroke-width="3"/>'+
 '<path d="M370 64 424 94 451 138 435 199 398 243 343 242 304 203 291 143 318 99z" fill="#163d48" stroke="#b9e5db" stroke-width="3"/>'+
 '<g clip-path="url(#torsoClip)" class="scanFine" stroke="#83a9c6" stroke-width="1.35" opacity=".66" fill="none">'+
 Array.from({length:13},(_,i)=>'<path d="M'+(170+i*32)+' 245l-240 238M'+(180+i*31)+' 245l218 238"/>').join('')+
 Array.from({length:9},(_,i)=>'<path d="M220 '+(267+i*24)+'h299"/>').join('')+'</g>'+
 '<g class="scanCoarse" stroke="#99bad3" stroke-width="2" fill="none"><path d="M247 384h246M304 278l65 109 69-105M293 463l76-76 77 76M347 250l22 137 25-137M247 384l57-106 42 184m47 0 45-180 55 102"/></g>'+
 '<g class="meshFace" stroke="#a1dfd5" stroke-width="1.9" fill="none"><path d="M370 64 362 132 318 99 330 158 291 143m27-44-14 104 26-45 32-26 44 0 45 6-27-44-62 38 36 34 37 33-30 16-7-49 53-28m-45-6-1 83-62 27 15-40-54 1 39 39m0 0 55 1 7-28m-75-57 28 44 40-36 7-34m-43 0-4 70 47 13"/></g>'+
 '<g class="priorityStamp"><path d="M436 120h49l47-47" fill="none" stroke="#a4dfd3" stroke-width="2"/>'+lab(491,65,'Face priority',25,'#b5ece3')+'</g>'+
 '<g class="meshNotes">'+lab(498,416,'Coarser body',22,'#abc8e3')+'</g>',
 'Schematic character mesh: a priority is assigned to the face, then the body is simplified while face detail remains.');
}
function questionLenses(k){
 const tags=[
  {label:'Scope',x:176,y:246,tint:'#a9ccec'},
  {label:'Responsibility',x:362,y:246,tint:'#b4e2d4'},
  {label:'Control',x:548,y:246,tint:'#d3e3ad'},
 ];
 const active=k>0&&k<4?k-1:-1;
 const caption=k===4?'Two cases · validation and optimization':k===0?'Three questions behind the case studies':'';
 return svg('<path d="M176 202h372" stroke="#728b9e" stroke-opacity=".7" stroke-width="2"/>'+tags.map(({label,x,y,tint},i)=>'<g class="gNode '+(active===i?'gActive':active===-1?'gSeen':'gWait')+'"><circle cx="'+x+'" cy="202" r="65" stroke="'+tint+'" fill="#183346" stroke-width="'+(active===i?3:1.2)+'"/><circle cx="'+x+'" cy="202" r="54" stroke="'+tint+'" opacity=".24" fill="none"/><text x="'+x+'" y="213" text-anchor="middle" font-size="31" font-weight="750" fill="'+tint+'">0'+(i+1)+'</text><text x="'+x+'" y="'+(y+57)+'" text-anchor="middle" font-size="23" font-weight="750" fill="'+tint+'">'+label+'</text></g>').join('')+(caption?'<text x="360" y="407" text-anchor="middle" font-weight="650" font-size="24" fill="#bbd4e7">'+caption+'</text>':''),'Three research questions: scope, technical responsibility and artist control.');
}
function reflectionGraphic(k){
 const a=k===0?'Find a place for AI':'Give AI a verifiable role';
 const b=k===0?'The starting point':'What the two cases changed';
 return '<div class="reflectionVis"><p>'+esc(a)+'</p><div class="reflectionRule" aria-hidden="true"><i></i></div><p>'+esc(b)+'</p></div>';
}
function stageArt(s,j,k){
 const foot=sceneFoot[j]?.[k]||'';
 const fit=(x)=>x+'<div class="sceneFoot">'+esc(foot)+'</div>';
 if(j===0)return fit(openingScene());
 if(j===1)return fit(k===0?
  '<div class="surveyViz"><div class="heroFigure">85.4<span>%</span></div><div class="subfigure">Negative attitude toward generative AI</div><div class="compoundBar"><i></i><i></i><i></i></div><div class="subfigure">Includes 62.7% who were very negative</div></div>':
  '<div class="typeStatement">AI for the <em>artist</em>,<br>not instead of the artist.</div>');
 if(j===3)return fit('<div class="vectorStage">'+questionLenses(k)+'</div>');
 if(j===13)return fit(reflectionGraphic(k));
 if(j===2){const [a,b]=evidence[j][k];return fit('<div class="compareVis"><div>'+medallion(k===0?'◇':'!','')+'<b>'+esc(a)+'</b></div><span class="divider"></span><div>'+medallion(k===0?'◎':'✓','signal')+'<b>'+esc(b)+'</b></div></div>');}
 if(j===9)return fit('<div class="vectorStage">'+integratedSvg(k)+'</div>');
 if(j===10)return fit('<div class="vectorStage">'+workflowSvg(k)+'</div>');
 if(j===5)return fit('<div class="falseTimeline"><div class="passScreen falseLayer" data-layer="0"><div class="passMark">✓</div><strong>PASS</strong></div><div class="vectorStage falseLayer" data-layer="1">'+validationReveal(k)+'</div><div class="falseStats falseLayer" data-layer="2"><div class="heroFigure">4<span> / 10</span></div>'+dots(10,4,10)+'</div></div>');
 if(j===6)return fit('<div class="meshScene">'+cinematicMesh()+'</div>');
 if(j===7)return fit(k===0?
  '<div class="metricComparison"><div><span>Standard QEM</span><b>0.110</b><small>21.85 s · IoU 0.991</small></div><div><span>Semantic QEM</span><b>0.104</b><small>20.65 s · IoU 0.992</small></div><div><span>Maya polyReduce</span><b>0.065</b><small>0.20 s · IoU not reported</small></div></div>':
  '<div class="regionComparison '+(k===2?'qualified':'')+'"><div><span>Standard QEM</span><b>37.1%</b>'+meter(37.1)+'</div><div><span>Semantic QEM</span><b>82.8%</b>'+meter(82.8)+'</div>'+(k===2?'<span class="manualBadge">Manually selected region</span>':'')+'</div>');
 if(j===12)return fit(k===0?showNodes(['Read','Approve','Undo'],-1):k===1?showNodes(['Approved','Missing LOD criteria','Stop'],2):'<div class="surveyViz"><div class="heroFigure">179</div><div class="subfigure">Automated tests</div></div>');
 if(j===14&&k===2)return fit(showNodes(['Artist','LLM','Existing tools'],1));
 const labels=sceneLabels[j]?.[k]||[s[4][k][2]||s[4][k][0]];
 return fit(showNodes(labels,[4,8,9,10].includes(j)?k:-1));
}

const sourceNotes = [
 ['Motivation', 'Quantic Foundry (2025): 1,799 respondents; 85.4% negative, including 62.7% very negative. This motivated the focus on production support. It does not establish acceptance of validation or optimization.'],
 ['AssetChecker', 'V-02: two expected mismatches, zero reported. Four of the ten reviewed saved definitions exhibited false success. This is not a failure rate for all generation attempts.'],
 ['LOD · Humanoid', 'Same 25% triangle target. Standard QEM: 21.85 s, silhouette IoU 0.991, overall error 0.110. Semantic QEM: 20.65 s, IoU 0.992, overall error 0.104. Maya polyReduce: 0.20 s, overall error 0.065, silhouette IoU not reported.'],
 ['LOD · Sphere', 'Separate LOD2 test with a manually selected important region. Standard QEM: 37.1% of its vertices retained; Semantic QEM: 82.8%. This does not show that the LLM can identify the region.'],
 ['MayaAgent', 'Read-only investigation, a single approved operation and Undo were observed in the evaluated scope. The multi-tool scenario stopped for missing LOD conditions. The 179 automated tests are not production runs.'],
 ['Limitations', 'No direct player-acceptance study for these tasks, no artist productivity test, and no demonstrated complete multi-tool workflow.']
];
