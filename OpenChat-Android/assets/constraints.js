'use strict';
// Build the layout contract from the user's own words before adding context or drafts.
const numberPattern='(?:\\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)';
function exactCount(text,item){
 const m=new RegExp('\\b('+numberPattern+')[\\s-]+(?:'+item+')\\b','i').exec(text);
 if(!m||/(?:\b(?:at least|about|around|up to|no more than|maximum|minimum|approximately|under|more than)|\d\s*(?:or|to|-))\s*$/i.test(text.slice(0,m.index)))return 0;
 return Number(m[1])||'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split(' ').indexOf(m[1].toLowerCase())
}
function layoutRules(out,brief,material=brief){
 const sheet=['xlsx','csv'].includes(out),slides=out==='pptx';
 let count=slides?exactCount(brief,'(?:content |body )?slides?'):exactCount(brief,'sections?');
 if(slides&&count>1&&!/content slides?|body slides?|(?:plus|in addition to|excluding|\+) (?:a |the )?(?:cover|title)/i.test(brief))count--;
 const cols=sheet?exactCount(brief,'columns?'):0,rows=sheet?exactCount(brief,'(?:data )?rows?'):0;
 const launch=slides&&/\b(launch|campaign|promo|caption)\b/i.test(brief);
 const calendar=/\b(?:(?:\d{1,2}\s+)?(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,4}|\d{4}-\d\d-\d\d|\d{1,2}\/\d{1,2})\b/i;
 const palette=slides?exactCount(brief,'hex (?:color )?codes?'):0;
 const relative=/\b(relative (?:dates|to)|dates relative|no calendar dates)\b/i.test(brief)&&!/\b\d{4}-\d\d-\d\d\b/.test(brief);
 const title=/\b(?:titled|(?:deck|report|presentation|file|document|pdf|workbook) (?:called|named))\s+["“]?([^"\n”]{1,90}?)(?:["”]|\s+for\s|\s+with\s|[.!?]\s|$)/i.exec(brief)?.[1]?.replace(/[.,]$/,'').trim();
 const structured=out==='pdf'||out==='docx';
 const budgetMatch=structured&&/\b(budget|allocation|allocat(?:e|ing))\b/i.test(brief)&&brief.match(/(?:\b(USD|EUR|INR|GBP)|([$€₹£]))\s*([\d,]+(?:\.\d+)?)\b|\b([\d,]+(?:\.\d+)?)\s*(USD|EUR|INR|GBP)\b/i);
 const amount=budgetMatch?Number((budgetMatch[3]||budgetMatch[4]).replaceAll(',','')):0;
 const unit=amount?(budgetMatch[1]||budgetMatch[5]||({'$':'USD','€':'EUR','₹':'INR','£':'GBP'})[budgetMatch[2]]).toUpperCase():'';
 const lines=amount?exactCount(brief,'budget (?:lines?|items?|categories)'):0;
 const riskCount=structured&&/\bmitigat\w*/i.test(brief)?exactCount(brief,'risks?'):0;
 let fields=[];
 let prompt=['Produce one valid JSON object. Escape line breaks inside JSON strings with \\n. Never repeat the same key.'];
 if(lines){
   fields.push('"budget":[{"label":"Expense category","amount":0}]');
   prompt.push('Include top-level budget with exactly '+lines+' labeled numeric amounts in '+unit+' totaling '+amount+'. The renderer will add the lines and total in the budget section. In the section body give the allocation rationale only. Do not repeat amounts in words or digits.');
 }
 if(riskCount){
   fields.push('"risks":[{"risk":"Risk description","mitigation":"Concrete prevention or response"}]');
   prompt.push('Include top-level risks with exactly '+riskCount+' distinct risks and mitigations. The renderer inserts them in the risk section. In the section body give a brief monitoring plan without repeating the list.');
 }
 if(lines||riskCount)prompt.push('Allocate a separate section to each requested topic, not a section per week. Use a short paragraph for the budget and risk sections. Consolidate all weekly milestones and role assignments in one section.');
 if(structured&&/\b(?:accountable|responsible|lead) (?:coordinator|owner|manager)\b/i.test(brief)){
   prompt.push('Identify the accountable owner by specific job title in the first paragraph. If no name is supplied, do not invent one.');
 }
 if(title)prompt.push('Exact title: '+JSON.stringify(title)+'.');
 if(!sheet){
  if(slides)prompt.push('The renderer adds a title slide automatically. Only put the remaining content slides in sections. Do not put any slides in other properties.');
  if(count>0)prompt.push('MANDATORY: one sections array with EXACTLY '+count+' distinct objects. Consolidate related details and omit extra introduction or closing sections.');
  if(slides&&!/\b(?:\d{4}|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b/i.test(brief))prompt.push('Do not invent events, launch dates, or claims. Use evergreen copy unless a specific date was provided.');
  if(launch)prompt.push('No invented launch dates, promotional offers, websites, or other contact details. Provide a clear action using only supplied information.');
  if(palette>0)prompt.push('Include '+palette+' distinct #RRGGBB color codes.');
  if(relative)prompt.push('Use relative deadlines only, such as D-28, D-7 and opening day. No invented calendar dates.');
  if(/\b(plan|proposal|roadmap|schedule)\b/i.test(brief))prompt.push('Write as an actionable proposal in future or imperative tense, with the accountable roles explicitly named. Never describe work as already completed. Use a role title instead of inventing a person.');
 }else{
  if(cols>0)prompt.push('Exactly '+cols+' columns.');
  if(rows>0)prompt.push('Exactly '+rows+' data rows, excluding the header.');
  prompt.push('Use raw numbers in cells. Verify calculations and ordering. Base next steps ONLY on the supplied fields. Do not introduce a business sector, contact or report that the user did not supply.');
 }
 return {fields,prompt:prompt.join(' '),check:d=>{
  if(!d||typeof d!=='object')throw Error('Provide a JSON object.');
  if(title&&d.title!==title)throw Error('Use the exact title '+JSON.stringify(title)+'.');
  if(!sheet&&count>0&&d.sections?.length!==count)throw Error('Return exactly '+count+' objects in a single sections array. There were '+(d.sections?.length||0)+'.');
  if(cols&&d.columns?.length!==cols)throw Error('Expected '+cols+' columns.');
  if(rows&&d.rows?.length!==rows)throw Error('Expected '+rows+' data rows.');
  if(sheet)orderTable(d,brief);
  if(lines){
   const items=d.budget;
   if(!Array.isArray(items)||items.length!==lines||items.some(x=>!x.label||!Number.isFinite(+x.amount)||+x.amount<=0)||items.reduce((a,x)=>a+Math.round(x.amount*100),0)!==Math.round(amount*100))throw Error('The budget array must have '+lines+' amounts summing to exactly '+amount+' '+unit+'.');
   const slot=d.sections.find(s=>/\b(budget|financial|funding|cost|allocation)\b/i.test(s.heading))||d.sections.at(1)||d.sections[0];
   const money=x=>unit+' '+Number(x).toLocaleString('en-US',{maximumFractionDigits:2});
   slot.body+='\nProposed budget\n'+items.map(x=>x.label+' — '+money(x.amount)).join('\n')+'\nTotal — '+money(amount);
   delete d.budget
  }
  if(riskCount){
   if(!Array.isArray(d.risks)||d.risks.length!==riskCount||d.risks.some(x=>!x.risk||!x.mitigation))throw Error('The risks array must include '+riskCount+' risks, each with a mitigation.');
   const slot=d.sections.find(s=>/risk|mitigat|contingen/i.test(s.heading))||d.sections.at(-1);
   slot.body+='\nRisks and mitigations\n'+d.risks.map(x=>x.risk+' — '+x.mitigation).join('\n');delete d.risks
  }
  if(relative&&structured){
    // A numbered week plan can be labelled from the final milestone without inventing dates.
    const weeks=exactCount(brief,'weeks?');
    const reference=/relative to (?:the )?([a-z ]{2,42}?)(?:[,.]|$)/i.exec(brief)?.[1]?.trim();
    if(reference&&weeks>0&&d.sections?.length===weeks&&d.sections.every((s,i)=>new RegExp('^week\\s+0?'+(i+1)+'\\b','i').test(s.heading))){
       if(!d.sections.some(s=>/\b(?:D|T)\s*[-+]\s*\d+|\d+ days? (?:before|after)/i.test(s.heading+s.body))){
        d.subtitle=(d.subtitle||'Timeline')+' · D = '+reference;
        d.sections.forEach((s,i)=>{const start=(weeks-i)*7,end=start-7;s.heading+=' (D-'+start+' to '+(end?'D-'+end:'D')+')'})
       }
    }
  }
  const content=JSON.stringify(d);
  if(launch){
    if(!calendar.test(material)&&!/\b(?:invent|propose|suggest|choose)\b.*\bdate\b/i.test(brief)&&calendar.test(content))throw Error('Remove the invented calendar date from launch copy.');
    const hosts=content.match(/\b[\w-]+(?:\.[\w-]+)*\.(?:com|shop|store|org|net|co|io)\b/gi)||[];
    if(hosts.some(h=>!material.toLowerCase().includes(h.toLowerCase()))&&!/\b(?:suggest|invent|propose)\b.*\bdomain/i.test(brief))throw Error('Remove unsupplied website addresses. Use a plain call to action.');
  }
  if(palette&&new Set((content.toUpperCase().match(/#[A-F0-9]{6}\b/g)||[])).size<palette)throw Error('Include '+palette+' distinct hex color codes in the slide body.');
  if(relative&&structured&&/\bdates relative to/i.test(brief)&&!/\b(?:d|t)\s*[-+]\s*\d+|\b(?:days?|weeks?)\s*[+-]\s*\d+|\b(?:days?|weeks?)\s+(?:prior|before|after|ahead)/i.test(content))throw Error('Supply explicit relative offsets for the milestones, for example D-14, D-7 and D-day.');
  if(relative&&/\b(?:(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}|\d{4}-\d\d-\d\d)\b/i.test(content))throw Error('Use relative deadlines only. Replace calendar dates with offsets from the target event.');
  return d
 }}
}
function patentQueries(suggestions){
 const skip=new Set(('a an the and or not for in of to use on patent patents publication published number records record year date citations search issued claim claims abstract abstracts technology invention inventions design method process report research comparison compare formulation system systems using techniques technical patenting').split(' '));
 const groups=suggestions.map(q=>[...new Set((q.toLowerCase().match(/[\p{L}\d-]+/gu)||[]).filter(x=>x.length>=2&&!skip.has(x)).map(x=>x.replace(/ies$/,'y')))]);
 let frequency=new Map();
 for(let list of groups)for(let word of list)frequency.set(word,(frequency.get(word)||0)+1);
 let core=[...frequency.keys()].sort((a,b)=>frequency.get(b)-frequency.get(a));
 let variants=[core.slice(0,3),...groups.map(words=>words.slice(0,3)),core.slice(0,2)];
 let unique=new Map();
 for(let v of variants){
   let k=[...v].sort().join(' ');
   if(k&&!unique.has(k))unique.set(k,v.join(' '))
 }
 return [...unique.values()].slice(0,5)
}
function verifyReferences(d,sources,brief=""){
 let records=sources.filter(s=>s.record);if(!records.length)return d;
 const text=JSON.stringify(d),available=new Set(records.map(s=>s.record));
 const ids=text.match(/\b[A-Z]{2}\d{6,}[A-Z]?\d?\b/g)||[];
 if(ids.some(id=>!available.has(id))||!ids.length)throw Error('Use only exact record identifiers as printed in the evidence, without adding extra suffixes. Available IDs: '+[...available].join(', '));
 const used=[...new Set(ids)];
 if(/\b(compare|comparison|differences|contrast)\b/i.test(brief)&&records.length>1&&used.length<2)throw Error('A comparison requires at least two distinct source IDs.');
 const indexed=records.filter(s=>used.includes(s.record));
 for(let s of indexed){
   const years=text.matchAll(new RegExp('\\b'+s.record+'\\b\\s*(?:\\(|,\\s*)(\\d{4})\\b','gi'));
   for(const [,year] of years){
     if(s.year&&String(s.year)!==year)throw Error('For '+s.record+' the indexed year is '+s.year+'. Check every year against the original records.');
   }
   const n=sources.indexOf(s)+1;
   for(const [,label,year] of text.matchAll(new RegExp('\\b'+s.record+'\\s*\\[(\\d+)\\](?:\\s*\\(?(\\d{4})\\b)?','g'))){
     if(+label!==n)throw Error('Cite '+s.record+' using ['+n+'] exactly.');
     if(year&&s.year&&String(s.year)!==year)throw Error('Check the publication year for '+s.record+'. Use '+s.year+'.');
   }
   for(let match of text.matchAll(new RegExp('\\[(\\d+)\\]\\s*\\(?'+s.record+'\\b','g'))){
    if(+match[1]!==n)throw Error('Cite '+s.record+' using ['+n+'] exactly.');
   }
 }
 for(let section of d.sections||[]){
   if(typeof section.body!=='string')continue;
   // Publication metadata alone cannot date a filing or establish priority.
   section.body=section.body.replace(/\b(?:the )?(?:indexed )?publication (?:years?|dates?)(?:\s*\([^)]{1,30}\))?\s+(?:indicate|establish|determine|show|confirm|prove|reflect)s?\s+(?:the )?(?:filing priority|priority (?:years?|dates?)|filing dates?)\b[^.!?\n]*[.!?]?/gi,
      'The indexed publication years alone cannot establish priority or filing dates.');
   // Restrict model-added year ranges to the records in this section.
   if(typeof section.heading==='string'&&!/\b(?:19|20)\d{2}\b/.test(brief)){
     const cited=indexed.filter(s=>new RegExp('\\b'+s.record+'\\b').test(section.body));
     const years=cited.map(s=>+s.year).filter(y=>y>0);
     if(years.length&&years.length===cited.length){
       // A scope label covering only one year can also misdescribe a comparison.
       if(new Set(years).size>1)section.heading=section.heading.replace(/\s+(?:in|from)\s+(?:19|20)\d\d\s+(?:publications|records|patents)\s*$/i,'');
       section.heading=section.heading.replace(/\s*\((\d{4})\s*[-–—]\s*(\d{4})\)\s*$/, (range,start,end)=>{
         const from=Math.min(...years),to=Math.max(...years);
         if(+start<=from&&+end>=to)return range;
         return from===to?' ('+from+')':' ('+from+'–'+to+')';
       })
     }
   }
   // Replace only introductory rollups with counts computed from the cited identifiers.
   section.body=section.body.replace(/^(?:this|the following) (?:analysis|report|comparison) (?:compares|examines|reviews|covers)[^.\n]*\b(?:patent|record|publication)s?\b[^.\n]*\.\s*/i,()=>
      'This report references '+indexed.length+' patent records from Europe PMC. ');
 }
 const indices=[...text.matchAll(/\[(\d+)\]/g)].map(m=>Number(m[1]));
 if(!indices.length||indices.some(n=>!sources[n-1]))throw Error('Cite the corresponding evidence number in brackets next to every record.');
 return d
}

// Model responses sometimes put a runnable file between introductory prose
// and implementation notes. Save exactly the single HTML document we inspect.
function standaloneHTML(answer){
 const matches=[...answer.matchAll(/(?:<!doctype\s+html\s*>\s*)?<html(?:\s[^>]*)?>[\s\S]*?<\/html\s*>/gi)];
 if(matches.length!==1)throw Error('Return one complete HTML document with exactly one opening and closing html tag.');
 const source=matches[0][0].trim();
 return /^<!doctype/i.test(source)?source:'<!doctype html>\n'+source
}

// Apply an explicit numeric ordering to rows as a unit, including their notes.
function orderTable(doc,brief){
 if(!Array.isArray(doc.rows)||!Array.isArray(doc.columns))return doc;
 const money=v=>typeof v==='number'?v:/^\s*[$€₹£]?\s*\d+(?:,\d{3})*(?:\.\d+)?\s*$/.test(String(v))?Number(String(v).replace(/[$€₹£,\s]/g,'')):NaN;
 const names=doc.columns.map(v=>String(v).trim().toLowerCase());
 const rate=names.findIndex(v=>/\bhourly\b|(?:per|\/)\s*(?:hour|hr)\b/.test(v));
 const fee=names.findIndex(v=>/\b(?:fee|fees|payout|earnings|pay)\b/.test(v)&&!/(?:hour|rate)/.test(v));
 const hours=names.findIndex(v=>/^(?:(?:work|total|estimated|billable)\s+)?(?:hours|hrs)$/.test(v));
 if(rate>=0&&fee>=0&&hours>=0&&/\bhourly\b|(?:per|\/)\s*(hour|hr)\b/i.test(brief)){
   for(let row of doc.rows){
     if(!Array.isArray(row))continue;
     let a=money(row[fee]),b=money(row[hours]);
     if(!Number.isFinite(a)||!Number.isFinite(b)||b<=0)continue;
     row[fee]=a;row[hours]=b;
     row[rate]=Math.round((a/b+Number.EPSILON)*100)/100
   }
 }
 const order=/\b(highest|largest|lowest|smallest|descending|ascending)\b/i.exec(brief);
 if(!order)return doc;
 let context=brief.slice(Math.max(0,order.index-40),order.index+65).toLowerCase();
 const candidates=names.map((name,i)=>({i,score:context.includes(name)?name.length:0})).filter(a=>a.score).sort((a,b)=>b.score-a.score);
 let key=rate>=0&&/\bhourly\b|(?:per|\/)\s*(hour|hr)\b/.test(context)?rate:candidates[0]?.i;
 if(key==null||!doc.rows.every(r=>Array.isArray(r)&&Number.isFinite(money(r[key]))))return doc;
 let ascending=/lowest|smallest|ascending/i.test(order[1]);
 doc.rows.sort((a,b)=>(ascending?1:-1)*(money(a[key])-money(b[key])));
 const rank=names.findIndex(v=>/^(rank|ranking|#)$/.test(v));
 if(rank!==-1&&rank!==key)doc.rows.forEach((r,i)=>r[rank]=i+1);
 return doc
}

function repairGameStartup(html,message){
 if(message.includes('Reset label is wider than the button content box.')&&!html.includes('data-fit-reset')){
   const style='<style data-fit-reset>button:is([class*="reset" i],[id*="reset" i],[class*="restart" i],[id*="restart" i],[class*="replay" i],[id*="replay" i]){min-width:max-content!important}</style>';
   return html.replace(/<\/head\s*>/i,()=>style+'</head>')
 }
 if(message.includes('Initial board is out of sync with Reset.')&&!html.includes('data-reset-on-load')){
  // Only apply when a real second run proved Reset produces the correct first move.
  const init=`<script data-reset-on-load>window.addEventListener('load',()=>{
    const reset=Array.from(document.querySelectorAll('button,[role=button]')).find(b=>b.getClientRects().length&&!b.disabled&&/\\b(reset|restart)\\b/i.test([b.id,b.textContent,b.getAttribute('aria-label')].join(' ')));
    if(reset)reset.click()
  },{once:true})</script>`;
  return html.replace(/<\/body\s*>/i,()=>init+'</body>')
 }
 // Repair a DOM attribute call only after WebView identifies the failing receiver.
 // Match literal attributes, without touching Map.set or unrelated code.
 const wrongSetter=/\b([A-Za-z_]\w*)\.set is not a function\b/.exec(message);
 if(wrongSetter){
   const receiver=wrongSetter[1];
   const domAttribute=new RegExp('\\b'+receiver+'\\.set\\s*\\((?=\\s*["\\x27](?:aria-[\\w-]+|data-[\\w-]+|role|title|type|tabindex|id|class)["\\x27]\\s*,)','g');
   return html.replace(/(<script\b[^>]*>)([\s\S]*?)(<\/script>)/gi,(_,head,code,end)=>{
     if(/type=['"]application\/json/.test(head))return head+code+end;
     if(!new RegExp('\\b'+receiver+'\\s*=\\s*document\\.(?:createElement|querySelector|getElementById)\\s*\\(').test(code))return head+code+end;
     return head+code.replace(domAttribute,receiver+'.setAttribute(')+end
   })
 }
 const match=/\b([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*\.children)\.forEach is not a function/.exec(message);
 if(!match)return html;
 return html.replace(/(<script\b[^>]*>)([\s\S]*?)(<\/script>)/gi,(_,head,code,end)=>{
  if(/type=['"]application\/json/.test(head))return head+code+end;
  return head+code.split(match[1]+'.forEach(').join('Array.from('+match[1]+').forEach(')+end
 })
}
