window.qaReport=[];
(async()=>{
 const test=async(name,fn)=>{
  try{let ok=await fn();if(!ok)throw Error('false');qaReport.push('PASS '+name)}
  catch(e){qaReport.push('FAIL '+name+' '+e.message)}
 };
 const native=call;
 await test('Home, team, assets',()=>$$('#bots button').length===6&&!!$('nav .theme-mark'));
 await test('Theme selection, sidebar logos, bot inheritance, saved appearance',async()=>{
  const design=state.theme;
  for(const [key,image] of [['blue-pink','Blue-Pink'],['blue-turquoise','Blue-Turquoise'],['orange-amber','Orange']]){
   settings();$('#appearance input[value="'+key+'"]').click();hide();
   await openChat('lead');
   if((await read('home')).appearance!==key||state.theme!==design||document.body.dataset.theme!==key)return false;
   if(!getComputedStyle($('nav .theme-mark')).backgroundImage.includes(image))return false;
   if(!getComputedStyle($('#compose')).backgroundImage.includes('linear-gradient'))return false;
  }
  settings();$('#ambient').click();
  if(document.body.classList.contains('ambient'))return false;
  $('#ambient').click();$('#appearance input[value="Light"]').click();
  if(!document.body.classList.contains('light'))return false;
  $('#appearance input[value="Dark"]').click();hide();await openChat();
  return document.body.dataset.theme==='gray'&&document.body.classList.contains('ambient')
 });
 await test('Interrupted task uses checkpoint and stays stopped after reopen',async()=>{
  await openChat();let id=chat.id;
  chat.turns=[{role:'user',text:'Sample'}, {role:'assistant',working:true,start:1000,text:'',log:[{name:'Started',start:1000}]}];
  await save();
  await put('activity.'+id,{start:1000,at:63500,log:[{name:'Started',start:1000,done:2000},{name:'Thinking',start:2000}]});
  await openChat(id);await openChat(id);
  const last=chat.turns.at(-1);
  return !last.working&&last.interrupted&&last.end===63500&&last.log.at(-1).done===63500&&
   !$('.log .working')&&$('.elapsed').textContent==='1m 02s'&&!await read('activity.'+id)
 });
 await test('Step and total timers advance without replacing a folded log',async()=>{
  await openChat();const original=call;
  let resolveReply;
  call=(op,a,stream)=>op==='chat'?new Promise(resolve=>{resolveReply=resolve}):original(op,a,stream);
  try{
   $('#prompt').value='Timer check';const p=send();
   for(let i=0;i<100&&!resolveReply;i++)await new Promise(ok=>setTimeout(ok,30));
   const log=$('.log');log.open=false;
   const before=$('.elapsed').textContent;
   ActivityLog.pause();
   const record=await read('activity.'+chat.id);
   if(!record||record.start!==task.t.start)throw Error('No pause checkpoint');
   const fakeJump=Date.now;
   try{
    Date.now=()=>fakeJump()+86_400_000;
    ActivityLog.resume();
    if($('.elapsed').textContent.includes('h'))throw Error('Clock change advanced timer')
   }finally{Date.now=fakeJump}
   await new Promise(ok=>setTimeout(ok,540));
   const elapsed=$('.elapsed').textContent,stepTime=$('.step.working small')?.textContent;
   const ok=before!==elapsed&&parseFloat(stepTime)>0&&!log.open&&log===$('.log');
   resolveReply({text:'Done'});await p;
   const ended=$('.elapsed').textContent;
   await new Promise(ok=>setTimeout(ok,260));
   return ok&&ended===$('.elapsed').textContent&&!$('.log .working')&&!task&&!await read('activity.'+chat.id)
  }finally{resolveReply?.({text:'Done'});call=original}
 });
 await test('Subsecond, minute and hour timer formatting',()=>{
  return ActivityLog.duration(30)==='<0.1s'&&ActivityLog.duration(59998)==='59.9s'&&
    ActivityLog.duration(60100)==='1m 00s'&&ActivityLog.duration(3602000)==='1h 0m 02s'
 });
 await test('Legacy task interruption without a stored end time',async()=>{
  await openChat();
  chat.turns=[{role:'user',text:'Legacy sample'},{role:'assistant',working:true,start:1000,
     text:'',log:[{name:'Started',start:1000,done:4120},{name:'Read page',start:4120}]}];
  await save();await openChat(chat.id);
  return $('.elapsed').textContent==='3.1s'&&!$('.log .working')&&$('.log .step.bad')?.textContent.includes('Read page')
 });
 await test('SQLite',async()=>{await put('qa',{symbol:'Delta • Δ'});return (await read('qa')).symbol==='Delta • Δ'});
 await test('Long SQLite history',async()=>{
  let s='Français 你好 😊'.repeat(125000);await put('long',s);let match=(await read('long'))===s;await call('remove',{key:'long'});return match
 });
 await test('Keystore',async()=>{
  await call('key',{name:'gemini.qa',value:'sample-test-token-no-provider'});
  let present=(await call('keys')).includes('gemini.qa');
  await call('key',{name:'gemini.qa',value:''});return present&&!(await call('keys')).includes('gemini.qa')
 });
 await test('Provider setup required',async()=>{
  if((await call('keys')).length)throw Error('Unexpected provider keys in emulator.');
  $('#prompt').value='Local setup check';await send();return chat.turns.at(-1).error?.includes('key')
 });
 const d={title:'Sample review',subtitle:'OpenChat',sections:[{heading:'Summary',body:'Check instrument output, data and changes.'},{heading:'Outlook',body:'Continue testing and reporting findings.'}]};
 const book={title:'Budget',columns:['Name','Count'],rows:[['Summary',28],['Balance',35]]};
 for(let format of ['xlsx','docx','pptx','pdf','csv']){
 await test(format+' create, save, read and preview',async()=>{
  let file=await packageDoc(['xlsx','csv'].includes(format)?book:d,format,design('budget'));
  let text=await extract(file);await viewFile(file);let seen=!!$('.paper canvas')||$('.paper').textContent.includes('Summary');
  closePreview();return seen&&text.includes('Summary')
 })
 }
 await test('Multilingual PDF',async()=>{
 let f=await packageDoc({...d,title:'हिन्दी · தமிழ் · Example'},'pdf',design('paper'));
 await viewFile(f);let ready=!!$('.paper canvas');closePreview();return ready&&f.size>1200
 });
 await test('Quoted CSV math',async()=>{
 let summary=summarizeTable(parseTable('City,Total\n"San Diego, CA",7\nGraz,13'));
 return summary.rows===2&&summary.numeric[0].sum===20
 });
 await test('JS worker',async()=>String(await runCode('js','console.log(7*9)')).trim()==='63');
 await test('Python worker',async()=>String(await runCode('python','print(6*7)')).trim()==='42');
 const app='<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><button id="plus" onclick="document.getElementById(\'answer\').textContent=2">Add</button><output id="answer">1</output><script type="application/json" id="openchat-checks">[{"click":"plus"},{"expect":"answer","text":"2"}]</script></body></html>';
 let tried=0,calls=[],writes=0,queries=[];
 call=async(op,a,stream)=>{
  if(op==='chat'){
   calls.push(a.bot);let isApp=a.messages[0].content.includes('openchat-checks');
   let text=isApp?(++tried===1?app.replace('textContent=2','textContent=3'):app):a.messages[0].content.includes('queries')?'{"queries":["brave 2024","example 2025","primary"]}':'**Response** [1]';
   stream?.(text);return {text}
  }
  if(op==='search'){queries.push(a.query);return Array.from({length:a.limit},(_,i)=>({url:'https://example.org/result-'+i,title:'Research',provider:a.engine}))}
  if(op==='page')return {url:a.url,title:'Research',text:'Verified source dates and material for research. '.repeat(12)};
  if(op==='saveFile')writes++;
  return native(op,a,stream)
 };
 for(let id of roleNames){
  await test('Mocked turn · '+id,async()=>{
   await openChat(id);$('#prompt').value='Hello';calls=[];await send();
   return chat.turns.at(-1).text.includes('Response')&&$('.md strong')&&calls.includes(id)&&(id!=='group'||calls.length===6)
  })
 }
 await test('No search credential prompt',async()=>{
   settings();const ok=!$('#braveKey')&&!!$('#nvidiaKey')&&!!$('#geminiKey');hide();return ok
 });
 await test('Research and citations',async()=>{
  await openChat();$('#prompt').value='Research test';tool='deep';await send();
  return queries.length===3&&!queries.some(q=>q.includes('2024')||q.includes('2025'))&&$('.cite')&&chat.turns.at(-1).sources.length
 });
 await test('Feed keywords, current queries and research indexes',async()=>{
   return topicWords('When and where did the explorer land?').join(' ')==='explorer land'&&
     !referenceSearchAllowed('current prices')&&!referenceSearchAllowed('jobs in India')&&
     researchIndexes('academic papers').includes('Crossref')&&researchIndexes('patent jobs').length===0&&
     sourceKey('https://example.com/test?utm_source=ref&x=2#t')==='https://example.com/test?x=2'
 });
 await test('Prefer named topics to loosely related articles',async()=>{
   const sample=['Aurora (probe)','Orion (probe)','Space probe'].map(title=>({title,snippet:'A space probe in orbit'}));
   const pages=selectReferencePages(sample,['aurora','space','probe']);
   return pages.length===2&&pages.some(p=>p.title==='Aurora (probe)')&&!pages.some(p=>p.title==='Orion (probe)')
 });
 await test('Public fallback after provider outage',async()=>{
   await openChat();let original=call,attempts=[];
   call=async(op,data,stream)=>{
     if(op!=='search')return original(op,data,stream);
     attempts.push(data.engine);
     if(data.engine==='Google')return [];
     if(data.engine==='DuckDuckGo')throw Error('HTTP 202');
     return [{url:'https://example.org/article',title:'Working result',provider:data.engine}]
   };
   try{
     $('#prompt').value='test query';tool='search';await send();
     const t=chat.turns.at(-1);
     return !t.error&&t.sources?.[0].read&&attempts.join('|')==='Google|DuckDuckGo|Brave web'
   }finally{call=original}
 });
 await test('Failed searches do not produce made-up sources',async()=>{
   await openChat();let original=call,asked=false;
   call=async(op,data,stream)=>{
     if(op==='search')return [];
     if(op==='chat')asked=true;
     return original(op,data,stream)
   };
   try{
     $('#prompt').value='test query';tool='search';await send();
     return !asked&&chat.turns.at(-1).error?.includes('No public search results')
   }finally{call=original}
 });
 await test('Vibe Coder review, repair, 2 widths, 1 file',async()=>{
  await openChat('coder');$('#prompt').value='Build a game';await send();let t=chat.turns.at(-1);
  if(t.error)throw Error(t.error);
  let passed=t.log.filter(a=>a.name.startsWith('Passed'));qaReport.push(passed.map(a=>a.name));
  return passed.length===2&&tried===2&&writes===1&&t.files.length===1
 });
 await test('Invisible clicks rejected',async()=>{
 let broken=app.replace('<button id="plus"', '<button style="pointer-events:none" id="plus"');
 let result=await native('review',{html:broken,width:390});return result.faults.some(v=>v.includes('pointer input'))
 });
 await test('Missing markup held back',async()=>{
 let result=await native('review',{html:'<html><body>No controls</body></html>',width:400});return result.faults.length>0&&!result.actions
 });
 await test('Follow-up file request',async()=>{
 let prev=chat.turns.at(-1).files[0];$('#prompt').value='Give me the file';await send();let msg=chat.turns.at(-1);return msg.files[0].id===prev.id&&writes===1
 });
 await test('Stop an in-progress turn',async()=>{
 let original=call;
 call=async(op,data,stream)=>op==='chat'?new Promise(resolve=>setTimeout(()=>resolve({text:'Late result'}),350)):original(op,data,stream);
 try{await openChat();$('#prompt').value='wait';let p=send();await new Promise(ok=>setTimeout(ok,80));await stop();await p;
 const t=chat.turns.at(-1);return t.error==='Stopped'&&!task&&t.end===t.log.at(-1).done&&!$('.log .working')&&$('.log summary').textContent.includes('Stopped')}
 finally{call=original}
 });
 await test('Research retry reuses saved evidence',async()=>{
 await openChat();let original=call,failed=false;
 call=async(op,data,stream)=>{if(op==='chat'&&!failed){failed=true;throw Error('Test interruption')}return original(op,data,stream)};
 try{
 $('#prompt').value='Research sample';tool='search';await send();let n=queries.length;
 if(!chat.turns.at(-1).error)return false;
 await send(chat.turns.at(-2),true);return chat.turns.at(-1).text.includes('Response')&&queries.length===n
 }finally{call=original}
 });
 call=native;
 await test('Create, configure and remove a bot',async()=>{
 await act('newBot');$('#botName').value='Example '+Date.now();$('#mission').value='Draft notes';await act('createBot');
 let id=Object.keys(state.custom).at(-1);$('#routing').value='gemini';await act('saveBot',id);
 let ok=options(id).provider==='gemini'&&Object.keys(names).length>=7;await act('confirmBot',id);
 return ok&&!names[id]
 });
 await test('Local file library',async()=>{
 await act('library');let found=savedFiles.some(item=>item.f.name==='index.html');hide();return found
 });
 await test('Editable file copy and reattach',async()=>{
 await act('workspace');$('#filename').value='Test.md';await act('make');$('#editing').value='# Draft';await fileAction('saveEdit','');
 let file=files.at(-1);if(!file)return false;let content=await extract(file);files.pop();return content==='# Draft'
 });
 await test('Resume a checkpointed book with one attachment',async()=>{
  await openChat();let original=call,outputs=0;
  const text=i=>('Heading '+i+' scene '+i+' walk through the blue woods. ').repeat(33);
  const first={heading:'Early Light',body:text(1),note:'In the woods'};
  chat.turns=[{role:'user',text:'Create a 600 word PDF story in two chapters titled River.',files:[],bot:'',tool:'pdf'},
    {role:'assistant',working:true,start:Date.now(),log:[],text:'',manuscript:{title:'River',parts:[first]}}];
  await save();await openChat(chat.id);
  if(!chat.turns.at(-1).interrupted)return false;
  call=async(op,args,stream)=>{
    if(op==='chat'){
     if(!args.messages.at(-1).content.includes('chapter 2'))throw Error('Lost checkpoint');
     stream('Draft');
     return {text:JSON.stringify({sections:[{number:2,heading:'The End',body:text(2)}]})}
    }
    if(op==='saveFile')outputs++;
    return original(op,args,stream)
  };
  try{
   await send(chat.turns[0],true);const t=chat.turns.at(-1);
   if(t.error)throw Error(t.error);
   return outputs===1&&t.files.length===1&&!t.manuscript&&t.log.some(row=>row.name.startsWith('Resuming from 1'))&&t.log.some(row=>row.detail?.includes('characters'))
  }finally{call=original}
 });
 await test('Cancel image cooldown safely',async()=>{
  await openChat();let original=call,count=0;
  call=async(op,args,stream)=>op==='image'?(count++,{error:'Please wait',retry:true,wait:38}):original(op,args,stream);
  try{
   tool='image';$('#prompt').value='A small fishing boat';const sent=send();
   for(let i=0;i<100&&!task?.cancelWait;i++)await new Promise(ok=>setTimeout(ok,30));
   if(!task?.cancelWait)throw Error('No wait recorded.');
   await stop();await sent;const t=chat.turns.at(-1);
   return count===1&&!t.files&&t.error==='Stopped'&&t.end===t.log.at(-1).done
  }finally{call=original}
 });
 await test('Persisted chat',async()=>{await openChat('scout');return chat.turns.at(-1).text.includes('Response')});
})().catch(e=>qaReport.push('FAIL '+e.message)).finally(()=>window.qaDone='complete');
