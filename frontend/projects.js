const Projects = (()=>{
    const byId=id=>document.getElementById(id);
    const dialog=byId('projectsDialog'), scope=byId('chatScope'), select=byId('projectChoice');
    let library={projects:{},chats:{}};
    const item=id=>library.chats[id]||{};
    const selected=()=>Object.hasOwn(library.projects,scope.value)?scope.value:'';
    const entries=()=>Object.entries(library.projects).map(([id,name])=>new Option(name,id));
    function refresh(data, preferred=scope.value) {
        if (!data) return;
        library=data;
        scope.replaceChildren(new Option('All chats',''),...entries(),new Option('Archived','archive'));
        scope.value=preferred;
        if (scope.selectedIndex<0) scope.value='';
        byId('newChatBtn').title=selected()?'New chat in '+library.projects[selected()]:'New chat';
    }
    scope.onchange=()=>{refresh(library);renderConversationsList();};
    function visible(id) {
        const meta=item(id);
        if (scope.value==='archive') return !!meta.archived;
        return !meta.archived && (!selected() || meta.project===selected());
    }
    async function open(chat,note) {
        const organizing=!!chat;
        const form=byId('projectForm');
        const group=byId('projectDetails');
        const memory=byId('memoryDetails');
        const remove=byId('removeProject');
        let data;
        try {
            const response=await fetch('/api/projects',{cache:'no-store'});
            if(!response.ok) throw new Error();
            data=await response.json();
        } catch {return toast('Could not open project settings.');}
        byId('projectTitle').textContent=note?'Review project note':organizing?'Organize chat':'Projects and memory';
        byId('organizeChat').hidden=!organizing;
        const options=Object.entries(data.projects).map(([id,p])=>new Option(p.name,id));
        if (organizing) {
            const meta=data.chats[chat]||{};
            select.replaceChildren(new Option('No project',''),...options);
            select.value=meta.project||'';
            byId('pinChat').checked=!!meta.pinned;
            byId('archiveChat').checked=!!meta.archived;
        } else {
            select.replaceChildren(new Option('New project',''),...options);
            if (!note) select.add(new Option('Personal memory','memory'));
            select.value=note ? (item(state.conversationId).project || '') : selected();
        }
        select.onchange=()=>{
            const personal=select.value==='memory';
            const record=personal?data.memory:data.projects[select.value]||{};
            group.hidden=organizing||personal;
            memory.hidden=organizing;
            remove.hidden=organizing||!select.value;
            remove.textContent=personal?'Clear memory':'Remove project';
            byId('projectName').required=!group.hidden;
            byId('projectName').value=record.name||'';
            byId('projectInstructions').value=record.instructions||'';
            byId('referenceNotes').value=record.notes||'';
            if (note) byId('referenceNotes').value=[record.notes,note].filter(Boolean).join('\n\n');
            byId('includeContext').checked=!!record.enabled;
            const share=byId('shareWithBots');
            share.checked=!!record.share_bots && !!record.enabled;
            share.disabled=!record.enabled;
            byId('includeContext').onchange=e=>{
                share.disabled=!e.target.checked;
                if (share.disabled) share.checked=false;
            };
            byId('notesLabel').textContent=personal?'Things to remember across chats':'Project notes';
            byId('projectError').textContent='';
        };
        select.onchange();
        async function submit(payload) {
            const submit=byId('saveProject');
            submit.disabled=true;
            try {
                const response=await fetch('/api/projects',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
                const saved=await response.json();
                if (!response.ok) throw new Error(typeof saved.detail==='string'?saved.detail:'Check the project fields.');
                refresh(saved,payload.action==='project'?saved.id:scope.value);
                renderConversationsList();
                dialog.close();
                toast(payload.action==='project'?'Project saved. New chats will use it.':'Changes saved');
            } catch(e) {byId('projectError').textContent=e.message;}
            finally {submit.disabled=false;}
        }
        remove.onclick=()=>{
            if(select.value==='memory') return submit({action:'memory',notes:'',enabled:false});
            if(confirm('Remove this project and its notes? All conversations will be kept.'))
                submit({action:'remove',id:select.value});
        };
        form.onsubmit=e=>{
            e.preventDefault();
            if (organizing) return submit({action:'chat',id:chat,project:select.value,pinned:byId('pinChat').checked,archived:byId('archiveChat').checked});
            const context={notes:byId('referenceNotes').value,enabled:byId('includeContext').checked,
                share_bots:byId('shareWithBots').checked};
            if(context.notes.length>8000) {
                byId('projectError').textContent='Shorten the notes to 8,000 characters to save.';
                return;
            }
            if (select.value==='memory') return submit({action:'memory',...context});
            submit({action:'project',id:select.value,name:byId('projectName').value,
                    instructions:byId('projectInstructions').value,...context});
        };
        dialog.onclose=()=>{form.reset();form.onsubmit=null;select.onchange=null;remove.onclick=null;};
        dialog.showModal();
    }
    byId('projectsButton').onclick=()=>open();
    byId('closeProjects').onclick=()=>dialog.close();
    return {open,selected,refresh,item,visible};
})();
