const Team = (() => {
    const mascots = new Map([
        ['opportunist','scout'], ['head of all','lead'], ['creative head','artist'],
        ['patent searcher','researcher'], ['vibe coder','coder']
    ]);
    function addMascot(label,name) {
        const role=mascots.get(name.replace(/ · Lead$/,'').trim().toLowerCase());
        if (!role) return;
        const avatar=document.createElement('span');
        avatar.className='oc-mascot';
        avatar.dataset.mascot=role;
        avatar.setAttribute('aria-hidden','true');
        label.prepend(avatar);
    }
    const input = document.getElementById('input');
    const pick = document.getElementById('teamPick');
    const menu = document.getElementById('teamMenu');
    const auto = document.getElementById('autoTeam');
    auto.checked = localStorage.getItem('openchat.autoTeam')!=='off';
    auto.onchange = ()=>localStorage.setItem('openchat.autoTeam',auto.checked?'on':'off');
    let loading, index, rows=[], start, end;
    const close = () => {
        menu.hidden = true;
        pick.setAttribute('aria-expanded','false');
        input.removeAttribute('aria-activedescendant');
        rows = [];
    };
    const select = i => {
        index = (i+rows.length)%rows.length;
        for (const [j,node] of [...menu.children].entries()) node.setAttribute('aria-selected',j===index);
        const item = menu.children[index];
        if (item) {
            item.scrollIntoView({block:'nearest'});
            input.setAttribute('aria-activedescendant',item.id);
        }
    };
    const insert = name => {
        const rest = input.value.slice(end).trimStart();
        const prefix = input.value.slice(0,start);
        const value = prefix+'@'+name+' ';
        input.value = value + rest;
        close();
        input.focus();
        input.setSelectionRange(value.length,value.length);
        input.dispatchEvent(new Event('input',{bubbles:true}));
    };
    function draw() {
        const before = input.value.slice(0,input.selectionStart);
        const match = before.match(/^((?:\/\w+\s+)?(?:@[^@\n]+?\s+)*)@([^@\n]*)$/);
        if (!match || input.hidden) return close();
        start = (match[1]||'').length;
        end = before.length;
        menu.hidden = false;
        pick.setAttribute('aria-expanded','true');
        if (!loading) {
            menu.textContent = 'Connecting to Bots…';
            loading = fetch('/api/bots/team',{method:'POST',signal:AbortSignal.timeout(9500)})
                .then(r=>r.ok ? r.json() : Promise.reject())
                .catch(()=>null);
        }
        const current = loading;
        current.then(list=>{
            if (menu.hidden || loading!==current || before!==input.value.slice(0,input.selectionStart)) return;
            rows = [];
            if (!list || !list.length) {
                menu.textContent = list ? 'No bots available' : 'Open Bots to check the connection';
                return;
            }
            rows = list.filter(r=>r.name.toLowerCase().startsWith(match[2].toLowerCase()) &&
                !(match[1]||'').toLowerCase().includes('@'+r.name.toLowerCase()+' '));
            if (!rows.length || list.some(r=>match[2].toLowerCase().startsWith(r.name.toLowerCase()+' '))) return close();
            menu.replaceChildren();
            rows.forEach(({name},i)=>{
                const item = document.createElement('button');
                item.type='button';
                item.setAttribute('role','option');
                item.id='teamChoice'+i;
                item.textContent = '@'+name;
                addMascot(item,name);
                item.onmousedown = e=>e.preventDefault();
                item.onclick = ()=>insert(name);
                menu.append(item);
            });
            select(0);
        });
    }
    pick.onclick = () => {
        if (!menu.hidden) return close();
        if (input.hidden) document.getElementById('editMarkdown').click();
        loading = null;
        let offset = input.value.match(/^\/\w+\s+/)?.[0].length || 0;
        if (/^(@[^@]+\s+)+$/.test(input.value.slice(offset))) offset=input.value.length;
        input.setRangeText(input.value[offset]==='@'?'@ ':'@',offset,offset,'end');
        input.focus();
        input.setSelectionRange(offset+1,offset+1);
        draw();
    };
    input.addEventListener('input',()=>{
        if (!input.value || !input.value.includes('@')) loading=null;
        draw();
    });
    input.addEventListener('keydown',e=>{
        if (menu.hidden || e.isComposing || e.shiftKey) return;
        if (e.key==='Escape') { close(); e.preventDefault(); return; }
        if (!rows?.length || !['Enter','Tab','ArrowDown','ArrowUp'].includes(e.key)) return;
        e.preventDefault();
        e.stopImmediatePropagation();
        if (e.key.startsWith('Arrow')) select(index+(e.key==='ArrowUp'?-1:1));
        else insert(rows[index].name);
    },true);
    document.addEventListener('pointerdown', e=>{
        if (!menu.contains(e.target) && e.target!==pick && e.target!==input) close();
    });
    let board;
    function makeBoard(anchor) {
        const panel = document.createElement('div');
        panel.className = 'team-board';
        panel.setAttribute('aria-label','Specialist activity');
        if (anchor) anchor.after(panel);
        else els.messagesList.append(panel);
        return panel;
    }
    function paint(panel,members,active) {
        members.forEach(({name,phase,status,seconds},i)=>{
            let row = panel.children[i];
            if (!row) {
                row=document.createElement('div');
                row.className='team-member';
                row.innerHTML='<span class="team-label"></span><span class="team-phase" role="status"></span>';
                row.firstChild.textContent='@'+name;
                addMascot(row.firstChild,name);
                panel.append(row);
            }
            row.dataset.status=status||'';
            const working = active && status==='working';
            row.children[1].textContent=(phase||'')+(!working && seconds!=null?' · '+seconds+'s':'');
            if (!working) row.querySelectorAll('button').forEach(b=>b.remove());
            if (working && !row.querySelector('button')) {
                const stop = document.createElement('button');
                stop.type='button';
                stop.textContent=i?'Stop':'Stop all';
                if (!i && members.length===1) stop.textContent='Stop';
                stop.title=stop.textContent+' · '+name;
                const id=state.runId;
                stop.onclick=()=>{
                    if (state.runId!==id || !state.isStreaming) return;
                    if (i) state.ws.send(JSON.stringify({type:'stop_member',name,run_id:id,conversation_id:state.conversationId}));
                    else stopGeneration();
                    stop.disabled=true;
                };
                row.append(stop);
                const redirect=document.createElement('button');
                redirect.textContent='Redirect';
                redirect.title='Stop and draft a new instruction for '+name;
                redirect.type='button';
                redirect.onclick=()=>{
                    if (input.value.trim()) return toast('Keep your draft by sending or clearing it first.');
                    stop.click();
                    input.value='@'+name.replace(/ · Lead$/,'')+' ';
                    input.dispatchEvent(new Event('input',{bubbles:true}));
                    input.focus();
                };
                row.append(redirect);
            }
            if (!i && working && members.length>1) {
                row.querySelector('button').textContent='Stop all';
                row.querySelector('button').title='Stop all specialists';
            }
        });
    }
    function live(members) {
        if (!board?.isConnected) board=makeBoard([...els.messagesList.querySelectorAll('.msg-user')].at(-1));
        paint(board,members,true);
    }
    function finish(status) {
        if (!board) return;
        for (const row of board.querySelectorAll('[data-status="working"]')) {
            row.dataset.status=status;
            row.children[1].textContent=status==='done'?'Completed':status==='failed'?'Failed':'Stopped';
            row.querySelectorAll('button').forEach(b=>b.remove());
        }
        board=null;
    }
    function restore(members,anchor) { paint(makeBoard(anchor),members,false); }
    return {close,live,restore,finish,addMascot,get auto(){ return auto.checked; }};
})();
