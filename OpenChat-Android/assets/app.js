'use strict';
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const esc=v=>String(v??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
const icon=i=>`<i data-lucide="${i}"></i>`;
const btn=(act,i,text='',id='',cls='')=>`<button class="${cls}" data-act="${act}" data-id="${esc(id)}" aria-label="${esc(text||act)}">${i?icon(i):''}${esc(text)}</button>`;
const icons=()=>lucide.createIcons();
const avatar=bot=>`<span class="oc-mascot" data-mascot="${esc(state.custom?.[bot]?.avatar||'lead')}"></span>`;
const names={};
const tools={search:'Web search',deep:'Deep search',patents:'Deep search · Patent abstracts',page:'Read page',pdf:'PDF',docx:'Word',pptx:'Presentation',xlsx:'Spreadsheet',csv:'CSV',html:'App or game',image:'Image',md:'Markdown',python:'Python',js:'JavaScript'};
const modeList=['Fast','Balanced','Precise'];
let seq=0, pending=new Map();
function call(op,args={},stream){
 return new Promise((resolve,reject)=>{
  let id=String(++seq);pending.set(id,{resolve,reject,stream,op});
  try{Mobile.request(id,op,JSON.stringify(args))}catch(e){pending.delete(id);reject(e)}
 });
}
window.receive=(id,event,data)=>{
 let p=pending.get(id);if(!p)return;
 if(event==='token'){p.stream?.(data);return}
 pending.delete(id);if(event==='err')p.reject(Error(data));else p.resolve(data)
};
const read=async key=>JSON.parse(await call('get',{key})||'null');
const put=(key,value)=>call('put',{key,value:JSON.stringify(value)});
const stamp=()=>Date.now().toString(36)+Math.random().toString(36).slice(2,8);
const today=()=>{let d=new Date();return new Date(+d-d.getTimezoneOffset()*60000).toISOString().slice(0,10)};
const clock=t=>new Date(t).toLocaleTimeString([],{hour:'numeric',minute:'2-digit'});
const day=t=>today()===new Date(t-new Date(t).getTimezoneOffset()*60000).toISOString().slice(0,10)?clock(t):new Date(t).toLocaleDateString([],{day:'numeric',month:'short'});
let state={images:'Pollinations',provider:'nvidia',nvidia:'nvidia/nemotron-3.5-lightning-30b-a3b',gemini:'gemini-3.5-flash',mode:'Balanced',size:15,appearance:'Dark',memory:'',instructions:'',projects:[],threads:[],configs:{},custom:{},theme:'Auto',usage:{},temperature:0.45};
let savedFiles=[],chat,activeProject='',task=null,files=[],tool='',mention='',keys=[],timer,preview,autoScroll=true,saveTimer,loading=false;
const meta=()=>put('home',state);
function blank(bot=''){return {id:bot||stamp(),bot,title:names[bot]||'New chat',project:bot?'':activeProject,turns:[]}}
function notify(message){if(message==='Cancelled')return;$('#toast').textContent=message;$('#toast').hidden=false;clearTimeout(timer);timer=setTimeout(()=>$('#toast').hidden=true,3900)}
const warn=e=>notify(e.message||String(e));
function refresh(){
 Appearance.apply();
 document.body.style.setProperty('--size',state.size+'px');
 const fresh=!chat.bot&&!chat.turns.length&&chat.title==='New chat';
 $('#title').innerHTML=(chat.bot?avatar(chat.bot):fresh?'<span class="mobile-brand"><span class="theme-mark" aria-hidden="true"></span>OpenChat</span>':'')+
  `<span class="cut">${esc(chat.title)}</span>`;
 $('#prompt').placeholder=chat.bot?'Message '+names[chat.bot]:'Ask anything';
 $('#mode').innerHTML=state.mode+icon('chevron-down');
 let list=state.threads.slice().sort((a,b)=>Number(!!b.pin)-Number(!!a.pin)||b.t-a.t);
 $('#bots').hidden=!!state.fold;
 const botIds=Object.keys(names);
 $('#bots').innerHTML=botIds.length?botIds.map(id=>{
 let a=list.find(t=>t.id===id);
 const preview=a?.last?.replace(/(\*\*|__)(.+?)\1/g,'$2').replace(/^#+\s*/,'');
 return `<button data-act="open" data-id="${id}" class="${id===chat.id?'active':''}">${avatar(id)}<div class="grow"><div class="row"><b class="cut">${esc(names[id])}</b><time>${a?day(a.t):''}</time></div><small class="cut">${esc(task?.chat===id?'Working…':preview||roles[id].hint)}</small></div></button>`
 }).join(''):btn('newBot','plus','Create your first bot');
 $('#filter').innerHTML=`<span class="cut">${esc(activeProject||'All chats')}</span>`+icon('chevron-down');
 $('#history').innerHTML=list.filter(a=>!a.bot&&(!activeProject||a.project===activeProject)).map(a=>`<button data-act="open" data-id="${a.id}" class="${chat.id===a.id?'active':''}">${a.pin?icon('pin'):''}<span class="cut">${esc(a.title)}</span></button>`).join('');
 let u=state.usage[today()]||{};
 $('#usage').innerHTML=`<b>Daily usage</b> <small> · ${u.requests||0} requests · ${u.tools||0} tools</small>`;
 $('#send').innerHTML=icon(task?'square':'arrow-up');$('#send').setAttribute('aria-label',task?'Stop':'Send');
 tags();icons()
}
function tags(){
 $('#tags').innerHTML=(mention?btn('untag','x',names[mention],'mention'):'')+(tool?btn('untag','x',tools[tool],'tool'):'')+files.map((f,i)=>btn('saveDraftFile','paperclip',f.name,i)).join('');
}
async function save(){
 let a=chat;
 const last=a.turns.at(-1);
 if(!last)return;
 let item={id:a.id,title:a.title,bot:a.bot,t:a.t||Date.now(),last:(last.text||last.files?.[0]?.name||last.error||'').slice(0,100),pin:a.pin,project:a.project};
 state.threads=[item,...state.threads.filter(t=>t.id!==a.id)];
 await put('chat.'+a.id,a);await meta()
}
function draft(){if(!chat)return Promise.resolve();clearTimeout(saveTimer);return put('draft.'+chat.id,{text:$('#prompt').value,tool,mention,files})}
function resize(){let a=$('#prompt');a.style.height='auto';a.style.height=a.scrollHeight+'px'}
async function openChat(id='',index=-1){
 if(task)throw Error('Wait for this response or tap Stop first.');
 if(loading)return;
 loading=true;
 try{
 if(chat)await draft();
 chat=id&&(await read('chat.'+id))||blank(names[id]?id:'');
 if(id&&!names[id]&&!chat.turns.length)chat.id=id;
 if(await ActivityLog.recover(chat)){await save();await ActivityLog.clear({chat:chat.id})}
 let d=await read('draft.'+chat.id)||{};
 files=d.files||[];mention=names[d.mention]?d.mention:'';tool=d.tool||'';$('#prompt').value=d.text||'';
 state.last=chat.id;await meta();hide();closePreview();document.body.classList.remove('drawer');refresh();render();resize();
 if(index>=0)jump(index);else end()
 }finally{loading=false}
}
function end(){autoScroll=true;$('article').scrollTop=$('article').scrollHeight;$('#end').hidden=true}
function jump(index){$('#t'+index)?.scrollIntoView({block:'start'});autoScroll=false}
function safeLink(url){try{let u=new URL(url);return u.protocol==='https:'&&!u.username&&!u.password?u.href:''}catch{return ''}}
function fileCard(f,i,k){return `<div class="file row"><i data-lucide="file-text"></i><button class="grow" data-act="view" data-id="${i}.${k}"><span class="cut">${esc(f.name)}<small>${(f.size/1024).toFixed(1)} KB · On this device</small></span></button>${['html','py','md','js','txt','json','css','csv'].includes(ext(f))?btn('editFile','pencil','',i+'.'+k):''}${btn('attachSaved','paperclip','',i+'.'+k)}${btn('download','download','',i+'.'+k)}</div>`}
function markdown(el,text,sources=[]){
 el.innerHTML=DOMPurify.sanitize(marked.parse(text,{breaks:true}),{ALLOWED_TAGS:'h1 h2 h3 h4 h5 h6 ol ul li del strong b em i a p br pre code span table tr td th thead tbody sup sub hr blockquote s'.split(' '),ALLOWED_ATTR:['href','start'],ALLOW_DATA_ATTR:false});
 el.querySelectorAll('a').forEach(a=>{
 let url=safeLink(a.getAttribute('href'));if(!url){a.replaceWith(a.textContent);return}
 a.dataset.act='link';a.dataset.id=url;a.removeAttribute('href');a.tabIndex=0;a.className='cite';a.textContent=a.textContent.startsWith('http')?new URL(url).hostname:a.textContent;
 });
 if(sources.length){
 let walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT),nodes=[];
 while(walker.nextNode())if(!walker.currentNode.parentElement.closest('a,code,pre'))nodes.push(walker.currentNode);
 nodes.forEach(n=>{
 const parts=n.textContent.split(/(\[\d{1,3}\])/g);if(parts.length<2)return;
 n.replaceWith(...parts.map((part,k)=>{
 const num=Number(part.slice(1,-1)),s=sources[num-1];
 if(k%2===0||!s)return part;
 let a=document.createElement('a');a.className='cite';a.dataset.act='link';a.dataset.id=s.url;a.textContent=num+' · '+new URL(s.url).hostname.replace(/^www\./,'');return a
 }))
 })
 }
 el.querySelectorAll('pre').forEach(pre=>{
 let code=pre.querySelector('code');if(!code)return;
 let lang=/^\s*<!doctype html|^\s*<html/i.test(code.textContent)?'html':'';
 if(code.textContent.length<35000)hljs.highlightElement(code);
 pre.insertAdjacentHTML('afterbegin',`<div class="row codebar"><span class="grow">${lang||esc(code.result?.language||'code')}</span>${lang?btn('codeview','play','Preview'):''}${btn('copycode','copy')}</div>`)
 });
 el.querySelectorAll('table').forEach(t=>{let div=document.createElement('div');div.className='table';t.replaceWith(div);div.append(t)});
 if(window.renderMathInElement)renderMathInElement(el,{throwOnError:false,trust:false,maxExpand:250})
}
function render(){
 let area=$('#messages');
 document.body.classList.toggle('empty',!chat.turns.length);
 $('.welcome').hidden=$('#quickStart').hidden=!!chat.turns.length;
 if(!chat.turns.length){
 area.replaceChildren();
 $('.welcome').innerHTML=`${chat.bot?avatar(chat.bot):''}<h1>${esc(names[chat.bot]||'What can I help with?')}</h1>
 <p>${esc(chat.bot?roles[chat.bot]?.hint:activeProject||'')}</p>`;
 $('#quickStart').innerHTML=`<div class="chips">${btn('pick','globe','Web search','search')}${btn('pick','telescope','Deep search','deep')}${btn('pick','file-plus-2','Create a PDF','pdf')}${btn('pick','code-xml','Build an app','html')}</div>
 ${!keys.includes(state.provider)?btn('settings','key-round','Set up provider','', 'bordered setup'):''}`;
 }else{
 area.innerHTML=chat.turns.map((t,i)=>{
 let isUser=t.role==='user';
 return `<section id="t${i}" class="turn ${isUser?'user':'answer'}">${isUser?`<div class="bubble">${esc(t.text)}</div>`:`${t.bot?`<div class="row muted">${avatar(t.bot)} ${esc(names[t.bot])}</div>`:''}${logHtml(t)}<div class="md"></div>${t.error?`<p class="bad">${esc(t.error)}</p>`:''}`}
 ${(t.files||[]).map((f,k)=>fileCard(f,i,k)).join('')}
 ${t.sources?.length?`<details><summary>Sources · ${t.sources.length}</summary><div>${t.sources.map((s,k)=>btn('link','globe',(k+1)+'. '+s.title,s.url)).join('')}</div></details>`:''}
 ${t.working?'':`<div class="actions">${btn('copy','copy','',i)}${isUser?btn('edit','pencil','',i):btn('retry','rotate-cw','',i)+btn('say','volume-2','',i)+btn('branch','git-branch','',i)+btn('remember','bookmark','',i)}${t.error?.includes('key')?btn('settings','settings','Settings'):''}</div>`}</section>`
 }).join('');
 chat.turns.forEach((t,i)=>{if(t.role!=='user')markdown($('#t'+i+' .md'),t.text||'',t.sources)})
 }
 $('#jumps').innerHTML=chat.turns.map((t,i)=>t.role==='user'?`<button data-act="jump" data-id="${i}" aria-label="Jump to question"><span></span></button>`:'').join('');
 icons()
}
function hide(){$('#sheet').hidden=true;$('#sheet section').replaceChildren()}
function sheet(title,html){
 $('#sheet section').innerHTML=`<header><b class="grow cut">${esc(title)}</b>${btn('close','x')}</header>`+html;
 $('#sheet').hidden=false;$('#sheet section').scrollTop=0;icons()
}
function closePreview(){preview=null;$('aside').hidden=true;$('aside').replaceChildren()}
window.attachLink=url=>{
 if(!safeLink(url))return;tool='page';let p=$('#prompt');
 p.value=url+' '+p.value;tags();icons();resize();p.focus();draft().catch(warn)
};
window.back=()=>{if(!$('#sheet').hidden)hide();else if(preview)closePreview();else if(document.body.classList.contains('drawer'))document.body.classList.remove('drawer');else call('exit')};

const input=(id,label,value='',type='text',extra='')=>`<label>${esc(label)}<input id="${id}" type="${type}" value="${esc(value)}" autocomplete="off" ${extra}></label>`;
const select=(id,label,list,value)=>`<label>${esc(label)}<select id="${id}">${list.map(v=>`<option ${v===value?'selected':''}>${esc(v)}</option>`).join('')}</select></label>`;
const area=(id,label,text='',rows=4)=>`<label>${esc(label)}<textarea rows="${rows}" id="${id}">${esc(text)}</textarea></label>`;
const val=id=>$('#'+id).value.trim();
const keyInputs=(bot='')=>['nvidia','gemini'].map(p=>{
 let name=p+(bot?'.'+bot:''),saved=keys.includes(name);
 return input(p+'Key',({nvidia:'NVIDIA',gemini:'Gemini'})[p]+' key'+(saved?' · saved':''),'','password','placeholder="'+(saved?'Leave blank to keep':'Paste key')+'"')+(saved?`<label><input type="checkbox" id="remove${p}">Remove saved key</label>`:'')
}).join('');
async function storeKeys(bot=''){
 for(let p of ['nvidia','gemini']){
 if(!$('#'+p+'Key'))continue;
 let value=val(p+'Key');if(value||$('#remove'+p)?.checked)await call('key',{name:p+(bot?'.'+bot:''),value})
 }
 keys=await call('keys')
}
function settings(){
 sheet('Settings',`<p class="muted">Keys stay encrypted on this device. The selected service receives your request, recent chat context and attached content.</p>
 <details><summary>How search and image generation use your data</summary><p>Web search and Deep search use Google and DuckDuckGo without a search key. If neither returns links, the app tries Brave’s public results page and Bing’s public RSS feed. Factual questions can also use Wikipedia. Deep search can also send relevant queries to scholarly and patent indexes. Patent abstract searches send technical keywords to Europe PMC, a partial index. Pollinations is built in and needs no key. Its servers receive the visual description in a URL, so avoid sensitive details. It may add a small watermark or require a wait between pictures. Cloudflare and NVIDIA are optional.</p></details>`+
 select('provider','Chat provider',['nvidia','gemini'],state.provider)+keyInputs()+
 input('nv','NVIDIA model',state.nvidia)+input('gm','Gemini model',state.gemini)+
 select('images','Image service',['Pollinations','Cloudflare','NVIDIA'],state.images)+
 '<small>Pollinations works without an image API key.</small><details><summary>Optional Cloudflare Workers AI</summary>'+
 input('account','Account ID','','password','placeholder="'+(keys.includes('account')?'Saved':'Optional')+'"')+
 input('cloudflare','Image token','','password','placeholder="'+(keys.includes('cloudflare')?'Saved':'Optional')+'"')+
 (keys.includes('cloudflare')?'<label><input id="clearArt" type="checkbox">Remove Cloudflare credentials</label>':'')+'</details>'+
 select('theme','Document design',['Auto',...Object.keys(THEMES)],state.theme)+
 input('font','Text size in pixels',state.size,'number','min="12" max="22"')+input('temp','Temperature',state.temperature,'number','step=".05" min="0" max="1"')+
 area('inst','Custom instructions',state.instructions)+area('mem','Memory shared with your bots',state.memory)+
 btn('saveSettings','check','Save settings','','primary')+btn('testLink','radio','Test saved provider')+btn('team','bot','Manage bots')+btn('stats','chart-no-axes-column','Usage')+btn('kill','power','Stop all activity'))
 Appearance.mount();
}
function listBots(action){
 const entries=Object.entries(names);
 if(!entries.length)return '<p class="muted">No bots yet. Create your own bot to get started.</p>';
 return entries.map(([id,n])=>`<button data-act="${action}" data-id="${id}">${avatar(id)}<div class="grow"><b>${esc(n)}</b><br><small>${esc(roles[id].hint)}</small></div>${icon('chevron-right')}</button>`).join('')
}
function registerBots(){
 for(let [id,bot] of Object.entries(state.custom)){
 if(!/^custom_[a-z0-9]+$/.test(id))continue;
 names[id]=bot.name;roles[id]={hint:bot.job.split('\n')[0].slice(0,90),job:bot.job};if(!roleNames.includes(id))roleNames.push(id)
 }
}
function botSettings(id){
 let cfg=state.configs[id]||{};
 sheet(names[id],select('routing','Chat provider',['Use default','nvidia','gemini'],cfg.provider||'Use default')+input('customModel','Model override',cfg.model)+
 area('job','Instructions',cfg.job||roles[id].job,6)+`<p class="muted">Optional separate keys for this bot. Missing keys use your main provider settings.</p>`+keyInputs(id)+btn('saveBot','check','Save bot',id,'primary')+btn('resetBot','rotate-ccw','Restore default instructions',id)+(state.custom[id]?btn('removeBot','trash-2','Remove bot',id,'bad'):''))
}
function toolsMenu(){
 sheet('Tools',btn('attach','paperclip','Add file or photo')+btn('workspace','notebook-pen','New editable file')+btn('runner','terminal','Code runner')+
 Object.keys(tools).map((t,k)=>btn('pick',['globe','telescope','scroll-text','book-open','file-text','file-text','presentation','sheet','table','code-xml','image','file-text','terminal','braces'][k],tools[t],t)).join(''))
}
function threadMenu(){
 if(chat.bot)return botSettings(chat.bot);
 sheet('Conversation',input('rename','Name',chat.title)+select('move','Project',['No project',...state.projects],chat.project||'No project')+
 btn('rename','check','Save','','primary')+btn('pin','pin',chat.pin?'Unpin':'Pin')+btn('export','download','Export transcript')+btn('delete','trash-2','Delete chat','','bad'))
}
async function searchAll(){
 let q=val('needle').toLowerCase(),out=[];
 for(let a of state.threads){
 if(!$('#needle')||val('needle').toLowerCase()!==q)return;
 let where=-1;
 if(!a.title.toLowerCase().includes(q)){
 let thread=await read('chat.'+a.id);where=thread?.turns.findIndex(t=>t.text?.toLowerCase().includes(q))??-1;if(where===-1)continue
 }
 out.push(btn('found','message-square',a.title,a.id+':'+where));if(out.length===40)break
 }
 if($('#results')&&val('needle').toLowerCase()===q){$('#results').innerHTML=out.join('')||'<p>No matches</p>';icons()}
}
async function stop(){
 if(task){task.stopped=true;task.cancelWait?.();ActivityLog.stop(task)}
 for(let [id,p] of pending)if(['chat','review','image','page','search','patents'].includes(p.op)){pending.delete(id);p.reject(Error('Stopped'))}
 cancelRun();await call('stop')
}
async function act(a,id='',el){
 const t=chat.turns[+id];
 switch(a){
 case 'drawer':document.body.classList.toggle(matchMedia('(max-width:840px)').matches?'drawer':'hide-nav');break;
 case 'new':return openChat();
 case 'open':return openChat(id);
 case 'found':{let [v,i]=id.split(':');return openChat(v,+i)}
 case 'bots':state.fold=!state.fold;await meta();refresh();break;
 case 'team':sheet('Manage bots',listBots('config')+btn('newBot','plus','Create bot'));break;
 case 'newBot':
 sheet('New bot',input('botName','Name')+select('mascot','Mascot',['lead','scout','coder','researcher','artist'],'scout')+area('mission','What should this bot do?','',6)+btn('createBot','plus','Create bot','','primary'));break;
 case 'createBot':{
 let name=val('botName').slice(0,44),job=val('mission');
 if(!name||!job)throw Error('Give your bot a name and instructions.');
 if(Object.values(names).some(n=>n.toLowerCase()===name.toLowerCase()))throw Error('Choose a different bot name.');
 let id='custom_'+stamp();
 state.custom[id]={name,job,avatar:val('mascot')};
 registerBots();state.fold=false;await meta();refresh();botSettings(id);break
 }
 case 'config':botSettings(id);break;
 case 'removeBot':if(state.custom[id])sheet('Remove '+names[id]+'?', '<p>Saved conversations will remain in All chats.</p>'+btn('confirmBot','trash-2','Remove bot and its keys',id,'bad')+btn('close','x','Cancel'));break;
 case 'confirmBot':{
 if(task||!state.custom[id])throw Error('Finish your current response first.');
 for(let provider of ['nvidia','gemini'])await call('key',{name:provider+'.'+id,value:''});
 let old=await read('chat.'+id);
 if(old){
 old.bot='';await put('chat.'+id,old);
 let entry=state.threads.find(t=>t.id===id);if(entry)entry.bot=''
 }
 if(chat.bot===id)chat.bot='';
 delete state.custom[id];delete state.configs[id];delete roles[id];delete names[id];roleNames.splice(roleNames.indexOf(id),1);
 if(mention===id)mention='';keys=await call('keys');await meta();hide();refresh();render();break
 }
 case 'resetBot':$('#job').value=roles[id].job;break;
 case 'saveBot':await storeKeys(id);state.configs[id]={provider:val('routing'),model:val('customModel'),job:val('job')};await meta();hide();refresh();notify('Bot saved');break;
 case 'settings':settings();break;
 case 'testLink':{
 if(task)throw Error('Wait for the current task to finish.');
 if(!keys.includes(state.provider))throw Error('Save your key in Settings first.');
 el.disabled=true;el.textContent='Testing '+state.provider+'…';
 try{
   meter('requests');
   let res=await call('chat',{...options(''),temperature:0,max:120,think:false,messages:[{role:'user',content:'Reply with OK.'}]});
   if(!res.text)throw Error('Empty provider response.');
   el.textContent=state.provider+' · connected';meter('tokens',res.tokens||3)
 }catch(e){el.textContent='Retry saved provider';throw e}
 finally{el.disabled=false;await meta();refresh()}
 break
 }
 case 'saveSettings':
 if(!val('nv')||!val('gm'))throw Error('Enter a model ID for each provider.');
 if(val('account')&&!/^[a-f0-9]{32}$/i.test(val('account')))throw Error('Use the 32-character Cloudflare account ID.');
 const clearArt=$('#clearArt')?.checked;
 if(val('images')==='Cloudflare'&&(clearArt||['account','cloudflare'].some(k=>!val(k)&&!keys.includes(k))))throw Error('Add Cloudflare credentials or use Pollinations without a key.');
 for(const k of ['account','cloudflare'])if(clearArt||val(k))await call('key',{name:k,value:clearArt?'':val(k)});
 const next={images:val('images'),provider:val('provider'),nvidia:val('nv'),gemini:val('gm'),theme:val('theme'),size:Math.max(12,Math.min(22,+val('font')||15)),temperature:Math.max(0,Math.min(1,+val('temp'))),memory:val('mem'),instructions:val('inst')};
 await storeKeys();Object.assign(state,next);
 await meta();hide();refresh();render();notify('Settings saved');break;
 case 'search':sheet('Search conversations',input('needle','Search titles and messages')+'<div id="results"></div>');$('#needle').focus();$('#needle').oninput=()=>searchAll().catch(warn);return searchAll();
 case 'stats':sheet('On-device usage',Object.entries(state.usage).reverse().slice(0,30).map(([date,u])=>`<p><b>${date}</b><br>${u.requests||0} requests · ${u.tools||0} tools · ${u.tokens||0} tokens</p>`).join('')+'<p class="muted">Tokens are estimated when a provider omits counts. Provider quotas still apply.</p>');break;
 case 'project':sheet('New project',input('folder','Project name')+btn('createProject','plus','Create project','','primary'));break;
 case 'createProject':if(!val('folder'))return;activeProject=val('folder');state.projects=[...new Set([...state.projects,activeProject])];await meta();return openChat();
 case 'library':{
 const all=new Map();
 for(let entry of state.threads){
  if(activeProject&&entry.project!==activeProject)continue;
  let thread=entry.id===chat.id?chat:await read('chat.'+entry.id);
  for(let t of thread?.turns||[])for(let f of t.files||[])all.set(f.id,{f,title:thread.title})
 }
 for(let f of files)all.set(f.id,{f,title:'Current draft'});
 savedFiles=[...all.values()];
 sheet(activeProject||'Files',btn('workspace','file-plus','New editable file')+(savedFiles.length?savedFiles.map(({f,title},i)=>'<div class="row"><button class="grow" data-act="libraryView" data-id="'+i+'"><span class="cut">'+esc(f.name)+'<small class="cut">'+esc(title)+'</small></span></button>'+btn('libraryAttach','paperclip','',i)+btn('librarySave','download','',i)+'</div>').join(''):'<p class="muted">Files from your chats will appear here.</p>'));break
 }
 case 'libraryView':hide();document.body.classList.remove('drawer');return viewFile(savedFiles[id].f);
 case 'libraryAttach':hide();document.body.classList.remove('drawer');files.push(savedFiles[id].f);break;
 case 'librarySave':return download(savedFiles[id].f);
 case 'projects':sheet('Projects',btn('filter','list','All chats')+state.projects.map(p=>btn('filter','folder',p,p)).join('')+btn('project','folder-plus','New project'));break;
 case 'filter':activeProject=id;hide();refresh();break;
 case 'thread':if(chat.bot)sheet(chat.title,btn('config','sliders-horizontal','Bot settings',chat.bot)+btn('export','download','Export transcript')+btn('clearBot','archive','Archive and start fresh'));else threadMenu();break;
 case 'clearBot':{
 if(task)throw Error('Stop the active task first.');
 let bot=chat.bot;
 if(chat.turns.length){chat.id=stamp();chat.bot='';chat.title=names[bot]+' · '+today();await save()}
 state.threads=state.threads.filter(q=>q.id!==bot);await call('remove',{key:'chat.'+bot});await call('remove',{key:'draft.'+bot});await ActivityLog.clear({chat:bot});return openChat(bot)
 }
 case 'rename':chat.title=val('rename')||chat.title;chat.project=val('move')==='No project'?'':val('move');await save();refresh();hide();break;
 case 'pin':chat.pin=!chat.pin;await save();refresh();hide();break;
 case 'export':return download(await saveText('OpenChat.md',chat.turns.map(t=>'## '+(t.role==='user'?'You':names[t.bot]||'OpenChat')+'\n\n'+t.text).join('\n\n')));
 case 'delete':sheet('Delete this chat?',btn('confirm','trash-2','Delete this conversation','','bad')+btn('close','x','Cancel'));break;
 case 'confirm':if(task)return;state.threads=state.threads.filter(q=>q.id!==chat.id);await call('remove',{key:'chat.'+chat.id});await call('remove',{key:'draft.'+chat.id});await ActivityLog.clear({chat:chat.id});chat=null;return openChat();
 case 'close':hide();break;
 case 'mode':sheet('Response mode',modeList.map(m=>btn('setmode',m===state.mode?'check':'circle',m,m)).join(''));break;
 case 'setmode':state.mode=id;await meta();hide();refresh();break;
 case 'tools':toolsMenu();break;
 case 'mention':sheet('Ask a bot',listBots('ask')+(Object.keys(names).length?'':btn('newBot','plus','Create bot','','primary')));break;
 case 'ask':mention=id;hide();$('#prompt').focus();break;
 case 'pick':tool=id;hide();$('#prompt').focus();break;
 case 'untag':if(id==='mention')mention='';else if(id==='tool')tool='';else files.splice(+id,1);break;
 case 'attach':hide();files.push(await call('select'));break;
 case 'voice':$('#prompt').value+=($('#prompt').value?' ':'')+await call('listen');resize();break;
 case 'say':await call('speak',{text:t.text});break;
 case 'kill':hide();await stop();notify('Stopped');break;
 case 'send':if(task)return stop();return send();
 case 'edit':$('#prompt').value=t.text;files=[...(t.files||[])];mention=names[t.bot]?t.bot:'';tool=t.tool||'';resize();$('#prompt').focus();break;
 case 'retry':if(task)return;{let u=chat.turns[+id-1];return send(u,+id===chat.turns.length-1)}
 case 'remember':state.memory+=(state.memory?'\n':'')+t.text;await meta();notify('Added to memory');break;
 case 'branch':if(task)return;chat={...blank(),title:chat.title+' · Branch',turns:chat.turns.slice(0,+id+1),t:Date.now()};await save();return openChat(chat.id);
 case 'jump':jump(+id);break;
 case 'end':end();break;
 case 'copy':case 'copycode':await call('copy',{text:a==='copy'?t.text:el.closest('pre').querySelector('code').textContent});notify('Copied');break;
 case 'codeview':return call('preview',{html:el.closest('pre').querySelector('code').textContent});
 case 'browse':sheet('Browser',input('url','Website address','','url','placeholder="https://"')+btn('go','globe','Open website','','primary')+btn('readPage','book-open','Ask about this page')+btn('outside','external-link','Open in Brave'));break;
 case 'readPage':case 'outside':case 'link':case 'go':{
 let url=safeLink(id||val('url').replace(/^(?!https?:\/\/)/i,'https://'));if(!url)throw Error('Enter an HTTPS website address.');hide();
 if(a==='readPage'){tool='page';$('#prompt').value=url+' '+$('#prompt').value;resize();break}
 return call(a==='outside'?'external':'browse',{url})
 }
 default:return fileAction(a,id)
 }
 tags();icons();await draft()
}
document.addEventListener('click',e=>{
 if(e.target===$('#sheet')){hide();return}
 let el=e.target.closest('[data-act]');if(el&&chat)act(el.dataset.act,el.dataset.id||'',el).catch(warn)
});
$('article').onscroll=()=>{let a=$('article');autoScroll=a.scrollHeight-a.scrollTop-a.clientHeight<64;$('#end').hidden=autoScroll};
$('#prompt').oninput=()=>{resize();clearTimeout(saveTimer);saveTimer=setTimeout(()=>draft().catch(warn),350)};
$('#prompt').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&(e.ctrlKey||matchMedia('(pointer:fine)').matches)){e.preventDefault();if(!task)send().catch(warn)}};
$('#prompt').addEventListener('paste',e=>{
 const html=e.clipboardData?.getData('text/html');if(!html)return;
 const frag=DOMPurify.sanitize(html,{RETURN_DOM_FRAGMENT:true,ALLOWED_TAGS:['b','strong','i','em','p','br','li','h1','h2','h3','code','pre','td','tr','a'],ALLOWED_ATTR:['href']});
 const formats={strong:'**',b:'**',i:'*',em:'*',code:'`',pre:'```\n'};
 for(let n of [...frag.querySelectorAll('*')].reverse()){
 let tag=n.localName,m=formats[tag]||'',text=n.textContent;
 n.replaceWith(tag==='a'&&safeLink(n.href)?'['+text+']('+n.href+')':m+({li:'- ',h1:'# ',h2:'## ',h3:'### '}[tag]||'')+text+m.trim()+(['p','li','br','tr','pre','h1','h2','h3'].includes(tag)?'\n':tag==='td'?'\t':''))
 }
 if(frag.textContent.trim()){e.preventDefault();let p=$('#prompt');p.setRangeText(frag.textContent.trim(),p.selectionStart,p.selectionEnd,'end');p.oninput()}
});
$('#retryStartup').onclick=()=>location.reload();
(async()=>{
 Object.assign(state,await read('home')||{});
 registerBots();keys=await call('keys');await openChat(state.last||'');
 document.body.classList.remove('starting');
 $('#startup').remove()
})().catch(()=>{
 $('#startupText').textContent='Could not open local data. Check the space available on this device.';
 $('#retryStartup').hidden=false
});

