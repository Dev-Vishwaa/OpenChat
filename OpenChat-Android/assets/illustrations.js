'use strict';
const Artwork=(()=>{
 const secret=/(?:\b(?:nvapi|sk|cfut|cfat|ghp)[_-]|AIza|AQ\.|bearer\s+)[\w.-]{10,}|\b(?:password|api[_ -]?key|access[_ -]?token|secret)\s*[:=]\s*\S+|[\w.+-]+@[\w.-]+\.\w+/i;
 const sensitive=/\b(?:private|confidential|internal only|local only|offline|no (?:internet|external|ai)|(?:my own|attached|real|actual|supplied|uploaded|existing) (?:images?|pictures?|photos?))\b/i;
 const omitted=/\b(?:text[- ]only|unillustrated|(?:do not|don['’]?t|no|avoid|without|skip|never|omit|exclude)\s+(?:(?:any|the|new|a|an|generated|generate|create|include|use|add|embed|ai[- ]generated|decorative|ai|external|stock|cover|more|extra|of)\s+){0,6}(?:images?|pictures?|photos?|artwork|illustrations?|visuals?|drawings?|art))\b/i;
 const request=/\b(?:illustrated|illustrate|cover art|(?:include|with|embed|generate|use|add|insert|create|draw|show|featuring|contains?)\s+(?:[\w-]+\s+){0,4}(?:images?|pictures?|photos?|illustrations?|artwork|drawings?|visuals?))\b(?! (?:processing|analysis|compression|generation|quality|recognition|direction))/i;
 function provider(q){
  if(/\b(?:use|via|using|with)\s+pollinations\b/i.test(q)&&!/\b(?:no|avoid|do not use|don't use|without) pollinations\b/i.test(q))return 'Pollinations';
  if(/\b(?:use|via|using|with) cloudflare\b/i.test(q))return 'Cloudflare';
  return state.images||'Pollinations'
 }
 function clean(s){
  return typeof s==='string'&&s.trim().length>=3&&s.length<=280&&!secret.test(s)&&!sensitive.test(s)&&
    !/https?:|www\.|[@<>{}\[\]\\]|\d{5,}|(?:password|secret|api key|logo|passport|phone number|QR code|email|screenshot|data:)/i.test(s)?s.trim().replace(/\s+/g,' '):''
 }
 function plan(brief,blocked=false){
  if(omitted.test(brief))return {count:0};
  const lines=brief.split(/^[ \t]*(?:(?:requested|required|original|generate|priority) )?(?:illustrations|images|artwork|pictures|scenes to illustrate)[ \t]*:?[ \t]*$/im)[1]||'';
  let list=[];
  for(const line of lines.split(/\r?\n/)){
   if(!line.trim())continue;
   let m=line.trim().match(/^(?:[-*•]|\d+[.):])\s*(.*)/);
   if(!m)break;
   list.push(clean(m[1]))
  }
  const n=exactCount(brief,'(?:(?:original|generated|relevant|ai|different|distinct|full[- ]page|color) )*(?:images?|pictures?|photos?|illustrations?|drawings?)');
  const explicit=!!(n||list.length||brief.split(/[.!?\n]/).some(x=>request.test(x)&&!/\b(?:if|where|when)(?: \w+){0,3} (needed|helpful|useful|appropriate|relevant|necessary)\b/i.test(x)));
  if(blocked||sensitive.test(brief)||secret.test(brief))return {count:0,blocked:explicit};
  const optional=!explicit&&/\b(?:field guide|anatomy|illustrative|wildlife|identification guide|cookbook|travel guide|picture book|story ?book|bedtime story|how .{1,65} works)\b/i.test(brief)&&!/\b(?:patent|research|budget|medical|contract|invoice|audit)\b/i.test(brief);
  const count=explicit?Math.max(1,list.length,n,/\b(?:images|pictures|illustrations|photos)\b/i.test(brief)&&!list.length&&!n?2:1):optional?1:0;
  return {count,list,optional,provider:provider(brief)}
 }
 function instruction(p){
  if(!p?.count)return '';
  return ' Add an optional top-level "art" object with "cover" (one short concrete visual description), "scenes" (one short description per section in order), "purpose" (what the reader can identify or understand visually). '+
   (p.optional?'Omit it unless the visual teaches something specific.':'Include visual descriptions for the requested illustrations.')+
   ' No names, personal details, URLs, labels, text or figures. Do not put placeholders or image instructions in the prose.'
 }
 function scenes(plan,doc){
  const proposed=doc.art||{};
  if(!plan.count||plan.optional&&(!clean(proposed.cover)||!/(?:identify|locate|recognize|distinguish|shape|structure|see how|position|spatial)/i.test(String(proposed.purpose||''))))return [];
  const list=plan.list,chosen=[];
  const subject=clean(list[0]??proposed.cover)||(!list.length&&clean(doc.title));
  if(subject)chosen.push({slot:0,subject});
  const terms=s=>new Set(String(s).toLowerCase().match(/[\p{L}]{4,}/gu)||[]);
  const used=new Set();
  for(let j=1;j<Math.min(plan.count,9)&&used.size<doc.sections.length;j++){
   let ideal=Math.round((j-1)*(doc.sections.length-1)/Math.max(1,plan.count-2));
   let text=clean(list[j]);
   const keys=terms(text);
   let best=-Infinity,slot=0;
   doc.sections.forEach((s,i)=>{
    if(used.has(i))return;
    const overlap=str=>[...terms(str)].filter(k=>keys.has(k)).length;
    const score=overlap(s.heading)*4+overlap(s.body)*.3-.14*Math.abs(i-ideal);
    if(score>best){best=score;slot=i}
   });
   used.add(slot);
   if(!text&&list[j]==null)text=clean(doc.sections[slot].scene)||clean(proposed.scenes?.[slot])||clean(doc.title+' · '+doc.sections[slot].heading);
   if(text&&!chosen.some(s=>s.subject.toLowerCase()===text.toLowerCase()))chosen.push({slot:slot+1,subject:text})
  }
  return chosen
 }
 function cloudModel(prompt){
  if(/\b(?:poster|flyer|typography|advertisement|lucid origin|billboard)\b/i.test(prompt))return 'lucid';
  if(/photoreal|photo.real|lifelike|flux.?2.?dev/i.test(prompt))return 'dev';
  return /klein.?9b|high quality|intricate|highly detailed|fine detail/i.test(prompt)?'klein-9b':'klein-4b'
 }
 function delay(ms){
  checkStop();
  const run=task;
  return new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>{delete run.cancelWait;resolve()},ms);
   run.cancelWait=()=>{clearTimeout(timer);delete run.cancelWait;reject(Error('Stopped'))}
  })
 }
 let nextPublic=0;
 async function draw(description,provider,label,bot){
  if(provider==='Cloudflare'&&!(keys.includes('account')&&keys.includes('cloudflare')))throw Error('Cloudflare is not configured. Select Pollinations for keyless images.');
  if(!description||description.length>3500||secret.test(description)||/\b(?:private|confidential|offline|no internet|local only)\b/i.test(description))throw Error('Use a short visual description without private details or credentials.');
  const now=()=>window.Mobile?.elapsedMs?.()??performance.now();
  for(let i=0;i<3;i++){
   checkStop();
   if(provider==='Pollinations'){
    const wait=Math.ceil((nextPublic-now())/1000);
    if(wait>0){step('Waiting '+wait+'s for Pollinations before '+label);await delay(wait*1000);checkStop()}
    nextPublic=now()+46000
   }
   step((i?'Retrying ':'Creating ')+label+' · '+provider);
   meter('requests');
   const r=await call('image',{provider,bot,prompt:description,model:cloudModel(description)});
   checkStop();
   if(r.data&&r.width>=128&&r.height>=128)return r.data;
   if(!r.retry||provider!=='Pollinations'||i===2)throw Object.assign(Error(r.error||'No valid image was returned.'),{halt:!!r.limited||!r.retry});
   if(r.wait)nextPublic=Math.max(nextPublic,now()+(r.wait+1)*1000)
  }
 }
 async function direct(q,bot){
  const data=await draw(q,provider(q),'image',bot);
  step('Saving verified image');return call('saveFile',{name:'OpenChat-'+Date.now()+'.jpg',data})
 }
 async function illustrate(doc,theme,plan,bot){
  if(plan.blocked){task.t.artNotice='Illustrations were skipped to keep source material private.';return {}}
  const list=scenes(plan,doc),art={};
  const style=theme.id==='atelier'?'Antique copperplate engraving, restrained watercolor washes on warm ivory, fine crosshatching':theme.art||'Editorial illustration with natural light, a clear central subject and cohesive colors';
  let reason='';
  for(const [i,{slot,subject}] of list.entries()){
   try{
    const prompt=subject+'. '+style+'. Square composition, no lettering, labels, logos or borders.';
    art[slot]=await draw(prompt,plan.provider,'illustration '+(i+1)+' of '+plan.count,bot);
   }catch(e){checkStop();reason=e.message;if(e.halt||e.halt===undefined)break}
  }
  const count=Object.keys(art).length;
  if(count)step('Embedding '+count+' of '+plan.count+' illustrations');
  if(!plan.optional && count<plan.count){
   task.t.artNotice=count+' of '+plan.count+' requested illustrations were available.'+(reason?' '+reason:'');
   step(count?'Keeping available illustrations':'Applying native print design without pictures')
  }else if(count)task.t.artNotice=count+(count===1?' illustration':' illustrations')+' embedded.';
  return art
 }
 return {plan,instruction,scenes,illustrate,direct,cloudModel}
})();
