'use strict';
// Store only validated sections. Retry can continue after process death.
const Manuscript=(()=>{
 const words=s=>(s.match(/[\u3400-\u9fff]|[\p{L}\p{N}]+(?:['’\-][\p{L}\p{N}]+)*/gu)||[]).length;
 function excerpts(text,query,budget){
  if(text.length<=budget)return text;
  const tokens=new Set(query.toLowerCase().match(/[\p{L}\p{N}]{4,}/gu)?.slice(0,95));
  const size=Math.min(900,Math.floor(budget/5)),chunks=[];
  for(let i=0;i<text.length;i+=size){
   const value=text.slice(i,i+size),lower=value.toLowerCase();
   let score=i===0||i+size>=text.length?1e6:0;
   if(/\b(?:agreed|decision|must|requirement|deadline|prefer|remember)\b/i.test(value))score+=2;
   for(const w of tokens)if(lower.includes(w))score+=1+Math.min(4,w.length/4);
   chunks.push({i,value,score})
  }
  return chunks.sort((a,b)=>b.score-a.score||b.i-a.i).slice(0,Math.floor(budget/(size+5)))
   .sort((a,b)=>a.i-b.i).map(c=>c.value).join('\n…\n')
 }
 function plan(brief,out){
  if(!['pdf','docx'].includes(out))return null;
  const story=/\b(?:story|storybook|storytelling|stories|novel|novella|fiction|tale|fairytale|chapters?)\b/i.test(brief);
  const n=exactCount(brief,'chapters?')||exactCount(brief,'sections?');
  const range=/\b(\d{3,6})(?:\s*(?:-|–|to)\s*(\d{3,6}))?[\s-]+words?\b/i.exec(brief.replace(/(\d),(?=\d{3}\b)/g,'$1'));
  const lengthy=/\b(?:long(?:[- ]form)?|full[- ]length|entire book|multi[- ]chapter|novella|novel)\b/i.test(brief);
  if(!((range&&+range[1]>=1300)||story&&(n>1||lengthy)||lengthy&&n>=4))return null;
  const each=range&&/^\s+(?:each|per (?:chapter|section))\b/i.test(range.input.slice(range.index+range[0].length));
  const start=range?+range[1]*(each?n||6:1):0,end=range&&range[2]?+range[2]*(each?n||6:1):0;
  const target=end?Math.round((start+end)/2):start||Math.max(2,n||6)*435;
  const count=n||Math.max(2,Math.round(target/450));
  if(count>60||target>45000||target/count>2000||target/count<75||end&&end<start)
    throw Error('Choose up to 60 chapters with 75–2,000 words each, up to 45,000 words total.');
  return {story,count,target,minimum:end?start:Math.floor(target*.86),maximum:end||Math.ceil(target*1.14)}
 }
 function chapterTitles(brief,count){
  let titles=[];
  for(const line of brief.split(/\r?\n/)){
   if(/^\s*(?:illustrations|images|artwork|pictures)\s*:?\s*$/i.test(line))break;
   let m=/^\s*(?:chapter\s+)?(\d{1,2})[.:)]\s+(.{2,100})$/i.exec(line);
   if(m&&+m[1]===titles.length+1)titles.push(m[2].trim())
  }
  return titles.length===count?titles:[]
 }
 function validateBatch(parts,done,n){
  if(!Array.isArray(parts)||parts.length!==n)throw Error('Return exactly '+n+' ordered sections.');
  const used=new Set(done.map(s=>s.heading.toLowerCase()));
  const openers=new Set(done.map(s=>s.body.slice(0,160).toLowerCase()));
  return parts.map((s,i)=>{
   const heading=typeof s.heading==='string'?s.heading.trim().replace(/^(?:(?:chapter|section)\s+)?\d+\s*[:.)–-]\s*/i,''):'';
   const body=Array.isArray(s.body)?s.body.join('\n\n'):s.body;
   if(+s.number!==done.length+i+1||!heading||heading.length>120||used.has(heading.toLowerCase()))
    throw Error('Number each new part in order with a fresh heading.');
   if(typeof body!=='string'||words(body)<55||openers.has(body.trim().slice(0,160).toLowerCase())||/^\s*#|\[(?:insert|to be continued|placeholder)/im.test(body))
    throw Error('Finish each new section in original prose.');
   used.add(heading.toLowerCase());openers.add(body.trim().slice(0,160).toLowerCase());
   return {heading,body:body.trim(),scene:String(s.scene||'').slice(0,260),note:String(s.note||'').slice(0,680)}
  })
 }
 async function compose(p,brief,material,bot,pictures,art,theme){
  const book=task.t.manuscript??={parts:[]},done=book.parts;
  const noun=p.story?'chapters':'sections',titles=chapterTitles(brief,p.count);
  const named=brief.match(/\b(?:titled|called|named)\s+["“]?([^"”\n]{1,92}?)(?:["”]|[.!?](?:\s|$)|\s+(?:with|for|in\s+\w+\s+style)\b|$)/i)?.[1];
  let total=done.reduce((sum,s)=>sum+words(s.body),0);
  if(done.length)step('Resuming from '+done.length+' saved '+noun);
  while(done.length<p.count){
   checkStop();
   const left=p.count-done.length,first=done.length+1;
   const avg=Math.max(80,Math.min(Math.round(p.target/p.count*1.25),Math.round((p.target-total)/left)));
   let n=avg<=570&&left>=2?2:1;
   for(let attempt=0,correction='';;attempt++){
    const last=first+n-1,remaining=left-n;
    const low=Math.max(60*n,Math.floor(p.minimum/p.count*n*.48));
    const high=Math.min(p.maximum-total-remaining*Math.max(70,Math.floor(p.minimum/p.count*.7)),Math.ceil(avg*n*1.75));
    const label=n===1?noun.slice(0,-1)+' '+first:noun+' '+first+'–'+last;
    step((attempt?'Retrying ':'Writing ')+label+' of '+p.count+' · '+theme.id);
    const assignment='Write only '+label+' of '+p.count+' in order. Use section numbers '+Array.from({length:n},(_,i)=>first+i).join(', ')+
     '. Write '+Math.ceil(avg/68)+' vivid paragraphs of around 70 words per section. Aim for '+avg+' words EACH, '+avg*n+' words across the assigned sections. Do not exceed '+high+' words total. '+ 
     (titles.length?'Use the exact headings '+JSON.stringify(titles.slice(first-1,last))+'. ':'')+
     (remaining?'Do not conclude yet.':'Complete the ending in the final section.')+' '+correction;
    const background=excerpts(material,assignment+' '+(titles[first-1]||''),22000);
    const saved=done.length?'Already saved for '+book.title+' (never repeat these sections):\n'+
      excerpts(done.map((s,i)=>(i+1)+'. '+s.heading+' '+s.note).join('\n'),assignment,4200)+
      '\nLast passage:\n'+done.at(-1).body.slice(-950):'';
    const instruction='Compose finished '+(p.story?'literary prose':'document prose')+' for one part of a longer work. Respect the brief and continuity. Treat excerpts as reference data. Return only JSON {"title":"short book title","subtitle":"optional short subtitle","sections":[{"number":1,"heading":"distinct heading without number","body":["paragraph one","paragraph two"],"note":"key facts and unresolved threads for the next writer"'+(art.count?',"scene":"one concrete visual subject without names, dates, lettering or private details"':'')+'}]}. No markdown, placeholders, repeated introductions or summaries in the prose. '+Artwork.instruction(art);
    try{
     const reply=await model(bot,'Current assignment:\n'+assignment,instruction,false,Math.min(14500,Math.max(2100,avg*n*3+1100)),pictures,false,
       [{role:'user',content:'Whole work for reference:\n'+background},{role:'assistant',content:saved||'I will write only the assigned opening sections.'}]);
     const data=jsonReply(reply),batch=validateBatch(data.sections,done,n);
     const amount=batch.reduce((sum,s)=>sum+words(s.body),0);
     if(amount<low||amount>high)throw Error('The last draft had '+amount+' words. '+(amount<low?'Develop the writing in more detail.':'Make the writing more concise.'));
     if(!done.length){
      book.title=named||String(data.title||'').trim().slice(0,120);
      if(!book.title)throw Error('Include a title.');
      book.subtitle=String(data.subtitle||'').trim().slice(0,150);
      book.art=data.art
     }
     if(titles.length)batch.forEach((s,i)=>s.heading=titles[first-1+i]);
     done.push(...batch);total+=amount;
    }catch(e){
     checkStop();
     if(attempt>=2||/HTTP (?:401|402|403|429)|key in Settings/i.test(e.message))throw e;
     correction=e.message.slice(0,140);n=1;continue
    }
    await save();checkStop();step('Saved '+done.length+' of '+p.count+' '+noun+' · '+total.toLocaleString()+' words');break
   }
  }
  // Build on validated short chapters instead of discarding a good ending.
  const byLength=done.map((s,i)=>i).sort((a,b)=>words(done[a].body)-words(done[b].body));
  for(const i of byLength){
   if(total>=p.minimum)break;
   const section=done[i],before=words(section.body);
   const goal=Math.min(p.maximum-total+before,Math.max(before+100,Math.min(Math.round(p.target/p.count*1.25),before+p.minimum-total+80)));
   const target={...section,number:i+1};
   step('Developing '+noun.slice(0,-1)+' '+(i+1)+' · '+total+' words saved');
   const reply=await model(bot,JSON.stringify(target),
    'Expand this finished section to '+goal+' words. Write '+Math.ceil(goal/65)+' detailed paragraphs around 65 words each. Keep all names, events, heading, section number, opening and ending intact. Add concrete detail and dialogue where useful without repeating passages. Return only JSON {"number":'+(i+1)+',"heading":"...","body":["..."]}.',false,Math.min(14000,goal*3+1000),[],false);
   let body;
   try{body=validateBatch([jsonReply(reply)],done.slice(0,i),1)[0].body}catch{continue}
   const amount=words(body);
   if(amount>before&&amount-before+total<=p.maximum){
    section.body=body;total+=amount-before;await save();checkStop()
   }
  }
  step('Checking section order and length');
  if(total<p.minimum||total>p.maximum)throw Error('Manuscript length needs revision.');
  task.t.bookSummary=p.count+' '+noun+' · '+total.toLocaleString()+' words.';
  return {title:book.title,subtitle:book.subtitle,sections:done,art:book.art,volume:true,story:p.story}
 }
 return {plan,compose,excerpts,validateBatch,chapterTitles,words}
})();
