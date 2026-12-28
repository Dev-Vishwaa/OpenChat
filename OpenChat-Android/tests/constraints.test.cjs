const fs=require('fs');
const path=require('path');
const assert=require('node:assert/strict');
const code=fs.readFileSync(path.join(__dirname,'..','assets','constraints.js'),'utf8');
const {layoutRules,patentQueries,verifyReferences}=new Function(code+'\nreturn {layoutRules,patentQueries,verifyReferences}')();
const rule=layoutRules('pdf','Create a plan titled Launch for a store. Four sections and dates relative to opening.');
assert.match(rule.prompt,/relative deadlines/);
assert.throws(()=>rule.check({title:'Launch',sections:[{},{},{}]}));
assert.throws(()=>rule.check({title:'Launch',sections:[{text:'January 18'},{},{},{}]}));
rule.check({title:'Launch',sections:[{text:'D-14'},{},{},{}]});
const slideRules=layoutRules('pptx','Create four content slides plus a title slide with three hex codes.');
assert.throws(()=>slideRules.check({sections:[{},{},{},{}]}));
slideRules.check({sections:[{body:'#AABBCC #BBCCDD #CCDDEE'},{},{},{}]});
assert.match(layoutRules('pptx','7 slides').prompt,/EXACTLY 6 /);
assert.doesNotMatch(layoutRules('pptx','at least four slides').prompt,/EXACTLY/);
assert.doesNotMatch(layoutRules('docx','Three people named Kim, Lee and Chen.').prompt,/Exact title/);
assert.throws(()=>layoutRules('xlsx','Exactly three rows and two columns').check({rows:[[],[]],columns:['a','b']}));
assert.deepEqual(patentQueries(['lithium battery electrolyte composition patent publication','electrolyte design lithium battery rechargeable publication'])[0].split(' ').sort(),['battery','electrolyte','lithium']);
assert.throws(()=>verifyReferences({text:'US12345678 [1]'},[{record:'CN9999999'}]));
assert.throws(()=>verifyReferences({text:'CN9999999 [2]'},[{record:'CN9999999'}]));
verifyReferences({text:'CN9999999 [1]'},[{record:'CN9999999'}]);
console.log('PASS layout constraints, relative dates, hex codes, patent query limits and source IDs');

const budget=layoutRules('pdf','Allocate exactly 12000 USD to 3 budget lines and two risks with mitigations. Include four sections and dates relative to opening.');
assert.equal(budget.fields.length,2);
const obj={title:'Report',sections:['Plan','Budget','Risks','Review'].map(heading=>({heading,body:'Proposal details for D-28.'})),risks:[{risk:'One',mitigation:'First'},{risk:'Two',mitigation:'Second'}],budget:[{label:'Crew',amount:5000},{label:'Rent',amount:5000},{label:'Permits',amount:2000}]};
assert.throws(()=>budget.check({...obj,budget:[...obj.budget.slice(0,2),{label:'Permits',amount:1}]}));
budget.check(obj);
assert.match(obj.sections[1].body,/Total — USD 12,000/);
assert.match(obj.sections[2].body,/Two — Second/);
console.log('PASS budget arithmetic, line count and mitigation insertion');

const clean=new Function(code+'\nreturn standaloneHTML')();
const wrapped='Game\n```html\n<!doctype html>\n<html lang="en"><body>OK</body></html>\n```\nNotes';
assert.equal(clean(wrapped),'<!doctype html>\n<html lang="en"><body>OK</body></html>');
assert.throws(()=>clean(wrapped+wrapped));
assert.throws(()=>clean('<html><body>Incomplete'));
console.log('PASS single-file extraction and rejection of incomplete or ambiguous output');

const ordered=layoutRules('xlsx','Rank by highest hourly rate first.').check({title:'Proposals',columns:['Name','Fee USD','Hours','USD per hour','Note'],rows:[['A',400,20,1,'Later'],['B',300,5,0,'First']]});
assert.deepEqual(ordered.rows,[['B',300,5,60,'First'],['A',400,20,20,'Later']]);
console.log('PASS rate calculation, numeric sorting and row alignment');

const records=[{record:'AA1234567',year:'2008'},{record:'BB1234567',year:'2019'}];
const cited={sections:[{body:'The following report covers five patent records. [1] AA1234567 (2008) and [2] BB1234567 (2019).'}]};
assert.match(verifyReferences(cited,records,'compare').sections[0].body,/2 patent records/);
assert.throws(()=>verifyReferences({text:'[2] AA1234567 (2008)'},records));
assert.throws(()=>verifyReferences({text:'[1] AA1234567 (2024)'},records));
console.log('PASS source counts, year verification and citation matching');

const rollup={sections:[{heading:'Comparison (2015-2019)',body:'[1] (AA1234567, 2008) differs from [2] BB1234567 (2019).'}]};
assert.equal(verifyReferences(rollup,records,'compare').sections[0].heading,'Comparison (2008–2019)');
assert.throws(()=>verifyReferences({text:'[1] AA1234567 (2008) and [1] (AA1234567, 2009)'},records));
assert.throws(()=>verifyReferences({text:'[1] (BB1234567, 2019)'},records));
console.log('PASS patent date ranges, repeated years and parenthesized citations');

const mixed={sections:[{heading:'Examples in 2019 Publications',body:'AA1234567 [1] 2008 and BB1234567 [2] 2019. The indexed publication years (2016-2019) indicate filing priority but do not establish precedence.'}]};
verifyReferences(mixed,records,'compare');
assert.equal(mixed.sections[0].heading,'Examples');
assert.match(mixed.sections[0].body,/cannot establish priority/);
assert.throws(()=>verifyReferences({text:'BB1234567 [1] 2019'},records));
assert.throws(()=>verifyReferences({text:'BB1234567 [2] 2008'},records));
console.log('PASS publication dates, scope and trailing record citations');

const repair=new Function(code+'\nreturn repairGameStartup')();
const setter='<script>const btn=document.createElement("button");btn.set("aria-pressed","true");colors.set("class","blue");</script>';
const reason='Uncaught TypeError: btn.set is not a function';
assert.equal(repair(setter,reason),setter.replace('btn.set(', 'btn.setAttribute('));
const map=setter.replace('document.createElement("button")','new Map()');
assert.equal(repair(map,reason),map);
assert.equal(repair(setter,'Other failure'),setter);
console.log('PASS DOM attribute repair and unrelated Map writes');

const campaign=layoutRules('pptx','Write a promotional launch caption.');
assert.throws(()=>campaign.check({sections:[{body:'Launching 15 January 2026.'}]}));
assert.throws(()=>campaign.check({sections:[{body:'Buy now at unprovided.store'}]}));
layoutRules('pptx','Write a launch caption.','Source date January 15. Website mysite.store').check({sections:[{body:'January 15 at mysite.store'}]});
console.log('PASS launch dates and unsupplied websites');
