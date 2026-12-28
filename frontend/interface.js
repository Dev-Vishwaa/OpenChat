// Local appearance, chat navigation, draft restoration and reply actions.
const Interface = (()=>{
    const byId=id=>document.getElementById(id);
    const defaults={fontSize:'14',chatWidth:'740',railWidth:'250',density:'normal',accent:'blue'};
    const draftKey='openchat.tab.drafts', prefsKey='openchat.appearance';
    function readAppearance(){
        try{return JSON.parse(localStorage.getItem(prefsKey))||{};}catch{return {};}
    }
    // Runs in the head so a saved theme is in place before the first paint.
    function applyTheme(name){
        document.documentElement.dataset.theme=['blue-pink','blue-turquoise','orange-amber'].includes(name)
            ? name : 'gray';
    }
    applyTheme(readAppearance().theme);
    const positions=new Map();
    let follow=true;
    function appearance(prefs) {
        const style=document.documentElement.style;
        for(const [key,fallback] of Object.entries(defaults)){
            const control=byId(key);
            control.value=typeof prefs[key]==='string'?prefs[key]:fallback;
            if(!control.value) control.value=fallback;
        }
        applyTheme(prefs.theme);
        const theme=document.documentElement.dataset.theme;
        byId('theme').querySelector('input[value="'+theme+'"]').checked=true;
        byId('accent').closest('label').hidden=theme!=='gray';
        style.setProperty('--chat-size',byId('fontSize').value+'px');
        style.setProperty('--measure',byId('chatWidth').value+'px');
        style.setProperty('--rail', 'min('+byId('railWidth').value+'px, 90vw)');
        document.body.dataset.density=byId('density').value;
        document.body.dataset.accent=byId('accent').value;
        autoResizeTextarea();
        window.dispatchEvent(new Event('openchat:appearance-changed'));
    }
    function saveAppearance(reset=false){
        const settings=reset?defaults:{
            ...Object.fromEntries(Object.keys(defaults).map(k=>[k,byId(k).value])),
            theme:byId('theme').querySelector('input:checked').value,
        };
        appearance(settings);
        try{localStorage.setItem(prefsKey,JSON.stringify(settings));}catch{toast('Appearance applies to this tab only.');}
    }
    function restore() {
        let saved={};
        try {saved=JSON.parse(sessionStorage.getItem(draftKey))||{};}catch{}
        for(const [key,text] of Object.entries(saved.drafts||{})){
            if(typeof text==='string'&&(key==='new'||Object.hasOwn(state.conversations,key)))state.drafts.set(key,text);
        }
        if(Array.isArray(saved.formatted))for(const key of saved.formatted)if(state.drafts.has(key))state.formattedDrafts.add(key);
        for(const [id,position] of Object.entries(saved.positions||{}))if(Number.isFinite(position))positions.set(id,position);
        return saved.last;
    }
    function remember() {
        const id=state.conversationId;
        const stage=els.messagesContainer;
        if(id && els.messagesList.childElementCount){
            if(stage.scrollHeight-stage.scrollTop-stage.clientHeight>100)positions.set(id,stage.scrollTop);
            else positions.delete(id);
        }
    }
    let draftTimer;
    function scheduleSave(){
        clearTimeout(draftTimer);
        draftTimer=setTimeout(persist,300);
    }
    function persist(){
        clearTimeout(draftTimer);
        if (!state.conversationId) return;
        remember();
        const key=els.messagesList.childElementCount?state.conversationId:'new';
        for(const id of positions.keys()) if(id!==key && !Object.hasOwn(state.conversations,id))positions.delete(id);
        const drafts=new Map(state.drafts), formatted=new Set(state.formattedDrafts);
        if(els.messageInput.value)drafts.set(key,els.messageInput.value);
        else drafts.delete(key);
        if(FormattedText.active)formatted.add(key);else formatted.delete(key);
        try{
            sessionStorage.setItem(draftKey,JSON.stringify({last:key,drafts:Object.fromEntries(drafts),
                formatted:[...formatted],positions:Object.fromEntries(positions)}));
        }catch{}
    }
    function position(id) {
        const stage=els.messagesContainer;
        const saved=positions.get(id);
        follow=saved===undefined;
        stage.scrollTop=follow?stage.scrollHeight:saved;
    }
    function scroll(force) {
        if(force)follow=true;
        if(follow)els.messagesContainer.scrollTop=els.messagesContainer.scrollHeight;
    }
    function actions(el,msg) {
        const row=el.querySelector('.ai-actions');
        if(msg.id && !msg.interrupted){
            const branch=document.createElement('button');
            branch.className='act branch-reply';
            branch.title='Branch into new chat';
            branch.setAttribute('aria-label',branch.title);
            branch.innerHTML='<svg class="icon" viewBox="0 0 24 24" stroke="currentColor" fill="none"><circle cx="6" cy="5" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="6" cy="19" r="2.5"/><path d="M6 7v9m12-7.5C18 15 6 9 6 16"/></svg>';
            branch.onclick=async()=>{
                if(state.isStreaming) return toast('Finish the current turn first.');
                const id=state.conversationId;
                branch.disabled=true;
                try {
                    const response=await fetch('/api/conversations/'+encodeURIComponent(id)+'/branch',{
                        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message_id:msg.id})});
                    if (!response.ok) throw new Error();
                    const data=await response.json();
                    await fetchConversations();
                    if(state.conversationId===id)await loadConversation(data.id);
                    toast('New branch saved. The original chat is unchanged.');
                } catch {toast('Could not create a branch.');}
                finally {branch.disabled=false;}
            };
            row.append(branch);
        }
        if(msg.checks?.notes?.length){
            const box=document.createElement('details');
            box.className='answer-checks';
            const header=document.createElement('summary');
            header.textContent='Check before relying on this answer';
            box.append(header);
            for(const note of msg.checks.notes){
                const line=document.createElement('p');
                line.textContent=note;
                box.append(line);
            }
            row.before(box);
        }
        const m=msg.metrics;
        if(!Number.isFinite(m?.elapsed))return;
        const details=document.createElement('details');
        details.className='response-metrics';
        const summary=document.createElement('summary');
        summary.textContent=m.elapsed.toFixed(1)+'s';
        summary.title='Response time and usage';
        const lines=[summary.textContent+' total',m.tools+' tools'];
        if(m.model_requests)lines.push(m.model_requests+' model requests · '+(m.reused||0)+' results reused');
        if(Number.isFinite(m.input_tokens))lines.push('Final request · '+m.input_tokens+' input / '+m.output_tokens+' output tokens',m.context_limit+' context limit');
        if(Number.isFinite(m.tokens_per_second))lines.push(m.tokens_per_second+' output tokens/s including wait');
        const body=document.createElement('span');
        body.textContent=lines.join('\n');
        details.append(summary,body);
        row.append(details);
    }
    function commands(){
        const search=byId('findChats'), list=byId('commands');
        let index=-1;
        function hide(){list.hidden=true;index=-1;}
        function display(){
            const q=search.value.trim().toLowerCase().replace(/^\//,'');
            const options=[['New chat',()=>els.newChatBtn.click()],['Settings',()=>byId('settingsButton').click()],
                ['Projects and memory',()=>Projects.open()],['Attach file',()=>els.fileInput.click()],
                ...SLASH_COMMANDS.map(c=>[c.name.replaceAll('_',' '),()=>prefixDraft('/'+c.name+' '),c.desc]),
                ...[...document.querySelectorAll('.file-card')].map(card=>['File · '+(card.querySelector('.file-name')?.textContent||''),()=>card.click()])];
            list.replaceChildren();
            index=-1;
            for(const [name,run,other] of options.filter(([n,_,d])=>(n+' '+(d||'')).toLowerCase().includes(q))){
                const b=document.createElement('button');
                b.textContent=name[0].toUpperCase()+name.slice(1);
                b.type='button';
                b.onclick=()=>{hide();search.value='';renderConversationsList();closeSidebar();run();};
                list.append(b);
            }
            list.hidden=!list.childElementCount;
        }
        search.addEventListener('input',display);
        search.addEventListener('focus',display);
        search.addEventListener('keydown',e=>{
            const items=[...list.children];
            if(e.key==='Escape'){hide();search.value='';renderConversationsList();els.messageInput.focus();return;}
            if(e.key==='Enter'){
                const action=index>=0?items[index]:search.value.trim()&&document.querySelector('.conversation-item');
                if(action){e.preventDefault();hide();action.click();}
            }else if(['ArrowDown','ArrowUp'].includes(e.key)&&items.length){
                e.preventDefault();
                index=e.key==='ArrowDown'?(index+1)%items.length:(index<=0?items.length-1:index-1);
                items.forEach((item,i)=>item.classList.toggle('selected',i===index));
                items[index].scrollIntoView({block:'nearest'});
            }
        });
        document.addEventListener('focusin',e=>{if(!list.contains(e.target)&&e.target!==search)hide();});
        document.addEventListener('pointerdown',e=>{if(!list.contains(e.target)&&e.target!==search)hide();});
    }
    function selections(){
        const bar=byId('selectionTools');
        let value='';
        function hide(){bar.hidden=true;}
        document.addEventListener('selectionchange',()=>{
            const s=getSelection();
            if(!s.rangeCount||s.isCollapsed||!s.toString().trim())return hide();
            const target=s.getRangeAt(0).commonAncestorContainer;
            if(!(target.nodeType===1?target:target.parentElement)?.closest('#thread .bubble,#thread .md-content'))return hide();
            value=s.toString().trim();
            const rect=s.getRangeAt(0).getBoundingClientRect();
            bar.hidden=false;
            bar.style.left=Math.max(6,Math.min(innerWidth-bar.offsetWidth-6,rect.left))+'px';
            bar.style.top=(rect.top>bar.offsetHeight+10?rect.top-bar.offsetHeight-6:Math.min(innerHeight-bar.offsetHeight,rect.bottom+6))+'px';
        });
        bar.onpointerdown=e=>e.preventDefault();
        bar.onclick=e=>{
            const prompt=e.target.dataset.prompt;
            if (!prompt||!value) return;
            if(Dictation.active)return toast('Finish dictation first.');
            const entry=els.messageInput;
            FormattedText.plain();
            const old=entry.value.trim();
            entry.value=prompt+'\n\n'+value+(old?'\n\n'+old:'');
            entry.dispatchEvent(new Event('input',{bubbles:true}));
            getSelection().removeAllRanges();
            hide();
            entry.focus();
        };
        els.messagesContainer.addEventListener('scroll',hide);
        document.addEventListener('keydown',e=>{if(e.key==='Escape') hide();});
    }
    function init(){
        appearance(readAppearance());
        window.addEventListener('storage',event=>{
            if(event.key===prefsKey || event.key===null) appearance(readAppearance());
        });
        for(const key of [...Object.keys(defaults),'theme'])byId(key).onchange=()=>saveAppearance();
        byId('resetSettings').addEventListener('click',()=>saveAppearance(true));
        els.messageInput.addEventListener('input',scheduleSave);
        byId('formattedInput').addEventListener('input',scheduleSave);
        window.addEventListener('pagehide',persist);
        const stage=els.messagesContainer;
        stage.addEventListener('scroll',()=>{follow=stage.scrollHeight-stage.scrollTop-stage.clientHeight<90;},{passive:true});
        commands();
        selections();
    }
    return {init,restore,persist,remember,position,scroll,actions};
})();
