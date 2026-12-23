/* Optional spoken hand-offs. The original rehearsal script remains unchanged. */
const bridges=[
 'To see why that question matters, I started with how players react to AI in games.',
 'That made me separate creating the content from helping people make it.',
 'So the question became: what does each part do, and how do we check it?',
 'I tested that idea first with a simple task: checking an asset.',
 'But a rule that runs can still check the wrong thing.',
 'Checking assets exposed one hidden failure. Mesh optimization raised a different question: what detail should we keep?',
 'Once the important region is defined, what does the reducer actually preserve?',
 'A useful engine result is not proof that the language model understood the request. That distinction shaped the design.',
 'With those responsibilities separated, could one tool connect them in Maya?',
 'Choosing the right tool is only the first step. The artist still needs control over what happens next.',
 'I tested those controls in three scenarios, from read-only work to a task involving multiple tools.',
 'The scenarios showed both what worked and where the system had to stop.',
 'That stop clarified what I now care about more than flexibility: being able to verify the result.',
 'That brings me back to the opening question: what should we actually let AI do?',
 ''
];
const story=['Question','Question','Scope','Method','Validation','Validation','Optimization','Optimization','Design','Design','Control','Evaluation','Evaluation','Reflection','Takeaway'];
const trail={
  4:'A rule ran. Did it check the right thing?',
  5:'Next: what should a mesh preserve?',
  7:'Engine quality ≠ understanding intent.',
  8:'How would that work inside Maya?',
  10:'Can these controls hold up in practice?',
  12:'What changed in the design?'
};
const ink={
 '#c9e1f9':'#203449','#e5f2ff':'#203449','#d4e8ff':'#203449','#b4cfe7':'#aec9fe','#598bb5':'#4568a8','#daeac3':'#e3ecff','#17232b':'#2247a1','#99cfff':'#3e65d9','#c9e5ff':'#4871e8','#abded4':'#208876','#95b7e7':'#a7bdf4','#243956':'#e9f0ff','#102030':'#f6f9ff','#7b9ab8':'#9aaccc','#96bbd9':'#8ca9d0','#193549':'#f3f6fa','#6e8da6':'#a7b6c4','#f1f6fc':'#23394c','#f99584':'#cc544d','#ff9b8b':'#bc3c36','#ffad9f':'#9f332d','#7fa6c8':'#738ca8','#193345':'#f5f7fb','#b7d9f6':'#315cb5','#cce8ac':'#126e60','#ff9e8f':'#a83734','#5e7c92':'#8b9eaf','#1a364e':'#f0f5fa','#aacdea':'#8aa7cb','#26496a':'#edf2ff','#9ed1ff':'#7797e5','#20413f':'#ecf7f4','#afdecd':'#6fa698','#d6f3e8':'#285c50','#668baa':'#859cb6','#1b3548':'#eff3fc','#afcce8':'#526d9d','#163d48':'#e5f6f1','#b9e5db':'#268475','#83a9c6':'#526e9b','#99bad3':'#526e9b','#a1dfd5':'#20836f','#a4dfd3':'#238475','#b5ece3':'#176756','#abc8e3':'#385678','#a9ccec':'#305aa3','#b4e2d4':'#176f60','#d3e3ad':'#706020','#183346':'#eef5f9','#728b9e':'#96aabf','#bbd4e7':'#425c74'
};
function visualInk(markup){return markup.replace(/#(?:[a-f\d]{6})(?![a-f\d])/gi,c=>ink[c.toLowerCase()]||c);}
