const sentencePlan = [
  [
    [
      0,
      "Good afternoon"
    ],
    [
      0,
      "Sota Suzuki"
    ],
    [
      0,
      "AI × 3D production"
    ],
    [
      1,
      "Where can AI help?"
    ],
    [
      1,
      "Two case studies"
    ],
    [
      2,
      "What should we let AI do?"
    ]
  ],
  [
    [
      0,
      "Generative AI in games"
    ],
    [
      0,
      "1,799 players surveyed"
    ],
    [
      0,
      "85.4% negative"
    ],
    [
      0,
      "62.7% very negative"
    ],
    [
      0,
      "Artwork and music"
    ],
    [
      1,
      "A different question"
    ],
    [
      1,
      "Support the artist"
    ],
    [
      1,
      "Motivation"
    ],
    [
      1,
      "Acceptance was not measured"
    ]
  ],
  [
    [
      0,
      "Create content vs. support production"
    ],
    [
      0,
      "Character art vs. mesh validation"
    ],
    [
      0,
      "Focus: production support"
    ],
    [
      0,
      "Keep creative choices with artists"
    ],
    [
      1,
      "Support can go wrong"
    ],
    [
      1,
      "A check can miss an error"
    ],
    [
      1,
      "Optimization can lose detail"
    ],
    [
      2,
      "When can we trust the result?"
    ]
  ],
  [
    [
      0,
      "Three research questions"
    ],
    [
      1,
      "Player acceptance"
    ],
    [
      2,
      "What belongs to the LLM?"
    ],
    [
      2,
      "What belongs to the engine?"
    ],
    [
      3,
      "Can the artist stay in control?"
    ],
    [
      4,
      "Two technical tasks"
    ],
    [
      4,
      "Accurate asset checks"
    ],
    [
      4,
      "Mesh settings that fit the use"
    ],
    [
      4,
      "Requests become technical conditions"
    ]
  ],
  [
    [
      0,
      "Case A · AssetChecker"
    ],
    [
      0,
      "Production requirements"
    ],
    [
      0,
      "Triangle budget"
    ],
    [
      1,
      "Request → validation rule"
    ],
    [
      2,
      "LLM drafts; engine checks"
    ],
    [
      1,
      "No need to write every rule by hand"
    ],
    [
      2,
      "Did it test what was asked?"
    ]
  ],
  [
    [
      0,
      "False success"
    ],
    [
      0,
      "Ask it to catch a problem"
    ],
    [
      0,
      "No execution error"
    ],
    [
      0,
      "PASS"
    ],
    [
      1,
      "The mismatch remains"
    ],
    [
      1,
      "A visible error warns the artist"
    ],
    [
      1,
      "False success gives no warning"
    ],
    [
      2,
      "4 of 10 saved definitions"
    ],
    [
      2,
      "Examples: V-02 and V-09"
    ],
    [
      2,
      "Saved definitions, not attempts"
    ],
    [
      1,
      "Flexibility was the starting point"
    ],
    [
      1,
      "Running is not enough"
    ],
    [
      1,
      "Verify against the original request"
    ]
  ],
  [
    [
      0,
      "Case B · Level of detail"
    ],
    [
      2,
      "Fewer polygons"
    ],
    [
      0,
      "Which details should stay?"
    ],
    [
      0,
      "It depends on the shot"
    ],
    [
      1,
      "Close-up → preserve the face"
    ],
    [
      1,
      "Two separate steps"
    ],
    [
      1,
      "LLM → region settings"
    ],
    [
      2,
      "Engine → geometric reduction"
    ],
    [
      2,
      "Does the important region survive?"
    ]
  ],
  [
    [
      0,
      "Two separate experiments"
    ],
    [
      0,
      "Three reducers, same triangle target"
    ],
    [
      0,
      "Standard vs. Semantic QEM"
    ],
    [
      0,
      "polyReduce: 0.20 seconds"
    ],
    [
      2,
      "Sphere region selected by hand"
    ],
    [
      1,
      "Standard QEM · 37.1%"
    ],
    [
      1,
      "Semantic QEM · 82.8%"
    ],
    [
      1,
      "Settings changed what survived"
    ],
    [
      2,
      "Manual region selection"
    ],
    [
      2,
      "Not proof of LLM understanding"
    ],
    [
      2,
      "That changed the design"
    ],
    [
      0,
      "Use existing algorithms"
    ],
    [
      2,
      "Evaluate language and geometry separately"
    ]
  ],
  [
    [
      0,
      "Two studies, one design change"
    ],
    [
      0,
      "Separate language from execution"
    ],
    [
      1,
      "From flexibility…"
    ],
    [
      0,
      "A pass can be wrong"
    ],
    [
      2,
      "Good geometry ≠ understood intent"
    ],
    [
      0,
      "Clarify the roles"
    ],
    [
      0,
      "Artist decides"
    ],
    [
      1,
      "LLM interprets and routes"
    ],
    [
      2,
      "Engine executes"
    ],
    [
      2,
      "Verify against the request"
    ],
    [
      0,
      "Define AI's responsibility"
    ]
  ],
  [
    [
      0,
      "MayaAgent inside Maya"
    ],
    [
      0,
      "Describe the task"
    ],
    [
      1,
      "Select an existing function"
    ],
    [
      2,
      "Asset check or optimization"
    ],
    [
      1,
      "Reuse, not regenerate"
    ],
    [
      2,
      "One interface, specialized tools"
    ]
  ],
  [
    [
      0,
      "Clear roles are not enough"
    ],
    [
      0,
      "Correct engine, wrong settings"
    ],
    [
      0,
      "Read-only vs. editing"
    ],
    [
      1,
      "Approve before execution"
    ],
    [
      2,
      "Verify the result"
    ],
    [
      2,
      "Undo when supported"
    ],
    [
      3,
      "Stop if a condition is missing"
    ],
    [
      3,
      "Don't automate everything"
    ],
    [
      1,
      "Keep key decisions with the artist"
    ]
  ],
  [
    [
      0,
      "Three evaluation scenarios"
    ],
    [
      0,
      "Read-only investigation"
    ],
    [
      1,
      "One approved operation"
    ],
    [
      2,
      "Multiple tools"
    ],
    [
      2,
      "Approval, verification, stopping and Undo"
    ],
    [
      2,
      "No productivity or timing comparison"
    ]
  ],
  [
    [
      0,
      "Read-only and one approved operation"
    ],
    [
      0,
      "Undo recorded"
    ],
    [
      1,
      "Multi-tool task did not finish"
    ],
    [
      1,
      "Approved plan, missing LOD condition"
    ],
    [
      1,
      "Stopped without guessing"
    ],
    [
      1,
      "Intended stop, not a completed run"
    ],
    [
      2,
      "179 automated tests"
    ],
    [
      2,
      "Not 179 production tasks"
    ],
    [
      2,
      "Limited demonstrated scope"
    ]
  ],
  [
    [
      0,
      "Return to the three questions"
    ],
    [
      0,
      "Survey motivated the scope"
    ],
    [
      0,
      "Acceptance not tested"
    ],
    [
      1,
      "Divide the work and verify it"
    ],
    [
      1,
      "MayaAgent: limited scope"
    ],
    [
      0,
      "The starting point: flexibility"
    ],
    [
      1,
      "The result: verifiability and control"
    ]
  ],
  [
    [
      1,
      "Next: acceptance, artist benefit, end-to-end tests"
    ],
    [
      0,
      "The takeaway"
    ],
    [
      0,
      "Connect intent to reliable tools"
    ],
    [
      0,
      "Keep decisions with the artist"
    ],
    [
      2,
      "Thank you"
    ]
  ]
];
/* Small diagrams that describe the current sentence, not a separate page. */
function microsymbol(shape){
 const paths={
  game:'<path d="M27 54h46c16 0 23 22 27 39l8 40c3 13-14 22-22 11l-19-21H35l-17 22c-10 11-25 2-22-12l8-39c4-17 9-40 23-40z" transform="translate(7 0)"/><path d="M34 83v27m-13-13h26m28-11h1m12 19h1" stroke-linecap="round"/>',
  art:'<path d="M24 114c-10-62 45-90 79-61 8 8 17 19 7 27-10 9-23-5-33 5-16 15 12 37-4 53-11 11-42 4-49-24z"/><path d="M46 71h1m19-8h1m20 9h1m-60 30h1" stroke-linecap="round"/>',
  sound:'<path d="M16 91h14m13-22v45m19-65v85m19-72v57m18-43v30m15-16h6" stroke-linecap="round"/>',
  mesh:'<path d="M67 40 110 64v51l-43 25-44-25V64l44-24zm0 50v50m0-50 43-26m-43 26L23 64m0 51 87-51m-43-24 43 75"/>',
  check:'<path d="M22 46h88v90H22zM37 93l18 16 39-42" stroke-linejoin="round"/>',
  search:'<circle cx="56" cy="85" r="34"/><path d="m81 112 29 30" stroke-linecap="round"/>',
  stop:'<path d="M40 42h53l25 26v49l-25 26H40l-26-26V68z"/><path d="M51 72v38m29-38v38" stroke-linecap="round"/>',
  request:'<path d="M19 51h94v67H64l-25 22v-22H19z" stroke-linejoin="round"/><path d="M40 73h52M40 94h34" stroke-linecap="round"/>',
  engine:'<path d="M26 67 64 44l39 23v44l-39 23-38-23zM64 44v45m0 0 39 22M64 89l-38 22"/>',
  hand:'<path d="M38 103V68c0-9 13-10 13 0v23-42c0-9 13-9 13 0v42-50c0-9 13-8 13 1v49-34c0-9 13-8 13 1v35-20c0-9 13-9 13 1v27c0 23-16 42-34 42-20 0-40-17-55-41-4-8 5-14 12-7l12 10z" stroke-linejoin="round"/>'
 };
 return '<svg viewBox="0 0 132 174" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="5">'+(paths[shape]||paths.mesh)+'</svg>';
}
function icons(items){return '<div class="sentenceIcons">'+items.map(([shape,label])=>'<div><span>'+microsymbol(shape)+'</span><b>'+esc(label)+'</b></div>').join('')+'</div>';}
function plainMetric(n,label,desc=''){return '<div class="microMetric"><strong>'+esc(n)+'</strong><div>'+esc(label)+'</div>'+(desc?'<p>'+esc(desc)+'</p>':'')+'</div>';}
function figureKind(p,k){
 if(p===1)return k<=4?'Player survey':'Research motivation';
 if(p===5)return k>=7&&k<=9?'Review of saved rules':'Schematic · false success';
 if(p===6)return k===6?'Proposed design':'Schematic · mesh detail';
 if(p===7)return k<=3?'Humanoid test':k<=9?'Separate sphere test':'Interpretation';
 if(p===12)return k>=6?'Automated tests / limits':'Observed behavior';
 return ['Research question','','Scope','Research design','Validation setup','','','','Design takeaway','System design','Control rules','Evaluation method','','Study limits','Takeaway'][p];
}
function sphereRegion(){
 let grid='';
 for(const rx of [45,105,158])grid+='<ellipse cx="360" cy="235" rx="'+rx+'" ry="166"/>';
 for (const [dy,rx] of [[-116,119],[-63,153],[0,167],[63,153],[116,119]])grid+='<ellipse cx="360" cy="'+(235+dy)+'" rx="'+rx+'" ry="25"/>';
 return svg('<defs><clipPath id="sphere-clip"><circle cx="360" cy="235" r="166"/></clipPath></defs>'+
 '<circle cx="360" cy="235" r="166" fill="#f0f5ff" stroke="#7893ba" stroke-width="5"/>'+
 '<g clip-path="url(#sphere-clip)"><path d="M348 104q80-13 140 56l-36 105-123-35z" fill="#d6f0e8" stroke="#4e9c87" stroke-width="4"/><g fill="none" stroke="#7e96b4" stroke-width="2" opacity=".82">'+grid+'</g></g>'+
 '<path d="M481 152h88l43-32" stroke="#388c79" stroke-width="3" fill="none"/>'+
 lab(500,110,'Selected',24,'#235f53')+lab(500,139,'by hand',24,'#235f53')+
 lab(154,465,'UV sphere · schematic',27,'#375575')+lab(154,500,'Not the experimental mesh',20,'#536b87'),
 'An illustrative UV sphere with a region explicitly marked as selected by hand.');
}
function haltedRun(k){
 const y=234,rows=[['Approved',137,'#e7f3ed','#397760'],['Missing LOD condition',358,'#fbf0dd','#9a6529'],['Stopped',583,'#fae9e8','#a43d38']];
 return svg('<path d="M146 '+y+'H360H583" stroke="#a0b6ca" stroke-width="5" fill="none" stroke-linecap="round"/>'+
 rows.map(([name,x,fill,stroke],i)=>'<g opacity="'+(i===2&&k<4?.55:1)+'"><circle cx="'+x+'" cy="'+y+'" r="44" fill="'+fill+'" stroke="'+stroke+'" stroke-width="'+(i===2&&k>=4?5:2)+'"/>'+
 '<text x="'+x+'" y="'+(y+11)+'" font-size="32" font-weight="750" text-anchor="middle" fill="'+stroke+'">'+['✓','?','Ⅱ'][i]+'</text>'+
 '<text x="'+x+'" y="'+(y+80)+'" font-size="23" font-weight="700" text-anchor="middle" fill="#344d68">'+esc(name)+'</text></g>').join('')+
 '<path d="M622 234h51" stroke="#a9b8c5" stroke-width="3" stroke-dasharray="6 7"/><path d="M660 216l23 37m0-37-23 37" stroke="#b65350" stroke-width="4" stroke-linecap="round"/>',
 'The approved run encounters a missing LOD requirement and stops, instead of continuing.');
}
function sentenceArtwork(s,p,k,m){
 let custom=null;
 if(p===1){
  if(k===0)custom=icons([['game','Games'],['request','Generative AI']]);
  if(k===1)custom=plainMetric('1,799','Players surveyed','Quantic Foundry · 2025');
  if(k===4)custom=icons([['art','Artwork'],['sound','Music']]);
  if(k===7||k===8)custom=icons([['search','Survey motivation'],['check','Acceptance not measured']]);
 }
 if(p===2&&k<=3)custom=icons([['art','Create artwork'],['check','Check a mesh']]);
 if(p===2&&(k===5||k===6))custom=icons(k===5?[['check','Check executed'],['search','An error can be missed']]:[['mesh','Mesh reduction'],['search','Important detail can be lost']]);
 if(p===3&&k===2)custom=icons([['request','Language input'],['check','Interpretation']]);
 if(p===3&&k===3)custom=icons([['engine','Specialized engine'],['check','Technical execution']]);
 if(p===3&&k===8)custom=icons([['request','Natural language'],['check','Technical conditions']]);
 if(p===3&&k===6)custom=icons([['mesh','Asset'],['check','Validation']]);
 if(p===3&&k===7)custom=icons([['mesh','Mesh'],['engine','Optimization']]);
 if(p===4&&k===2)custom=plainMetric('≤','Triangles within the budget','Example of a validation condition');
 if(p===5&&k===8)custom=plainMetric('V-02  /  V-09','Examples of false success');
 if(p===6&&k===3)custom=icons([['mesh','Close-up'],['search','Distant shot']]);
 if(p===7&&(k===4||k===8))custom='<div class="vectorStage">'+sphereRegion()+'</div>';
 if(p===7&&(k===10||k===11))custom=icons([['request','Better instructions'],['engine','Existing reducer']]);
 if(p===7&&k===12)custom=icons([['request','Language interpretation'],['engine','Geometry processing']]);
 if(p===8&&k===3)custom=icons([['check','Reported PASS'],['search','Missed condition']]);
 if(p===8&&k===4)custom=icons([['mesh','Good geometry'],['search','Intent not established']]);
 if(p===8&&k===9)custom=icons([['request','Original requirement'],['check','Verified output']]);
 if(p===9&&k===4)custom=icons([['request','New request'],['engine','Existing tool']]);
 if(p===10&&k===1)custom=icons([['request','Wrong settings'],['engine','Engine still runs']]);
 if(p===10&&k===5)custom=icons([['engine','Supported action'],['check','Undo']]);
 if(p===11&&k===5)custom=icons([['search','Behavior tested'],['stop','Productivity not measured']]);
 if(p===12&&k>=2&&k<=5)custom='<div class="vectorStage">'+haltedRun(k)+'</div>';
 if(p===12&&k===7)custom=icons([['check','Implementation tests'],['stop','Not production runs']]);
 if(p===12&&k===8)custom=icons([['check','Parts demonstrated'],['search','Production still unverified']]);
 if(p===13&&k===1)custom=icons([['search','Survey informed scope'],['check','Study focused on support']]);
 if(p===13&&k===2)custom=icons([['search','No direct test of acceptance']]);
 return custom?custom+'<div class="sceneFoot"></div>':stageArt(s,p,m);
}
/* Short chapter titles keep the pinned canvas anchored between neighboring pages. */
const pageHeadlines=[
 'Where can AI help?', 'Why players are concerned', 'Creating vs. supporting',
 'Three research questions', 'Checking an asset', 'When a check looks right',
 'What should a mesh preserve?', 'What the LOD tests showed', 'Who does what?',
 'One interface, existing tools', 'The artist stays in control', 'Three ways to test it',
 'What worked, what stopped', 'How the question changed', 'Connect intent to reliable tools'
];
