// Edits never mutate the attachment in the chat. Reopening its editor lists every saved copy.
const Workspace = (() => {
    const edit = document.getElementById('editArtifact');
    const ask = document.getElementById('askArtifact');
    const chip = document.getElementById('artifactChip');
    let snapshot;
    const pane = document.getElementById('workspace');
    const view = document.getElementById('previewModalBody');
    const drafts = new Map();
    const supported = /\.(?:html?|txt|md|css|js|ts|json|csv|py|xml|ya?ml|sql|java|cpp|c|rs|go|jsx|tsx|docx|pptx|xlsx)$/i;
    let current;
    const endpoint = name => '/api/workspace/' + encodeURIComponent(name);
    function el(tag, text, cls) {
        const item = document.createElement(tag);
        if (text != null) item.textContent = text;
        if (cls) item.className = cls;
        return item;
    }
    async function read(name, signal, payload) {
        const res = await fetch(endpoint(name), {signal,cache:'no-store', ...(payload ? {
            method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)
        } : {})});
        const result = await res.json();
        if (!res.ok) throw new Error(result.detail || 'Could not open this version.');
        return result;
    }
    function detach() {
        snapshot = null;
        chip.hidden = true;
        document.getElementById('artifactLabel').textContent = '';
    }
    document.getElementById('removeArtifact').onclick = detach;
    function badge(message, file) {
        if (!file?.name) return;
        const tag = el('div', null, 'artifact-source');
        tag.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-file"/></svg>';
        tag.append(el('span', file.name));
        message.querySelector('.uwrap').before(tag);
    }
    function capture(name, model, draft) {
        const values = model.fields.map((field,i) => {
            const value = draft?.changes?.[i] ?? field.text;
            return field.group === 'Source' ? value : field.group + ' · ' + field.label + '\n' + value;
        });
        const text = values.join('\n\n');
        if (!text.trim()) throw new Error('This file has no readable text.');
        let end = Math.min(330000, text.length);
        const encoder = new TextEncoder();
        while (encoder.encode(JSON.stringify(text.slice(0,end))).length > 400000) end = Math.floor(end * .85);
        return {name,text:text.slice(0,end).toWellFormed(),partial:end<text.length};
    }
    function hide() {
        if (current) clearTimeout(current.timer);
        current = null;
        pane.replaceChildren();
        pane.hidden = true;
        view.hidden = false;
        edit.hidden = true;
        edit.onclick = null;
        ask.hidden = true;
        ask.onclick = null;
    }
    function attach(name, raw, signal) {
        hide();
        if (raw == null && !supported.test(name)) return;
        const inline = raw != null;
        ask.hidden = false;
        ask.disabled = false;
        ask.title = inline ? 'Ask about this code' : 'Ask about this file';
        ask.onclick = async () => {
            ask.disabled = true;
            try {
                const key = inline ? raw : name;
                const model = current?.model || (inline ? {fields:[{group:'Source',text:raw}],revision:raw} : await read(name, signal));
                if (signal.aborted || LinkPanel.active) return;
                const saved = drafts.get(key);
                snapshot = capture(name,model,current || (saved?.revision === model.revision ? saved : null));
                document.getElementById('artifactLabel').textContent = name;
                chip.hidden = false;
                chip.title = 'This file snapshot will accompany your questions until detached.';
                if (innerWidth < 800) closeFilePreview();
                document.getElementById(FormattedText.active ? 'formattedInput' : 'input').focus();
            } catch (e) {
                if (!signal.aborted) toast(e.message);
            } finally { if (!signal.aborted) ask.disabled = false; }
        };
        edit.hidden = false;
        edit.textContent = 'Edit';
        edit.onclick = async () => {
            if (current) {
                hide();
                attach(name,raw,signal);
                return;
            }
            edit.disabled = true;
            try {
                const model = inline ? {fields:[{group:'Source',label:'Code',text:raw}],versions:[name],revision:raw} :
                    await read(name, signal);
                if (signal.aborted) return;
                const key = inline ? raw : name;
                const prior = drafts.get(key);
                const changes = prior?.revision === model.revision ? prior.changes : {};
                const order = prior?.revision===model.revision && prior.order ? prior.order.slice() : model.slides?.slice() || [];
                const state = current = {key,name,inline,model,changes,order,undo:[],redo:[],signal};
                edit.textContent = 'Preview';
                pane.hidden = false;
                view.hidden = true;
                render(state);
            } catch (e) {
                if (!signal.aborted) toast(e.message);
            } finally { edit.disabled = false; }
        };
    }

    function render(s) {
        const {model, name, inline, changes} = s;
        const {fields,versions} = model;
        const sheet = /\.xlsx$/i.test(name);
        const source = !sheet && fields.length === 1 && fields[0].group === 'Source';
        const html = /\.html?$/i.test(name);
        const bar = el('div',null,'ws-bar');
        const content = el('div',null,'ws-content');
        const status = el('span',null,'ws-status');
        status.setAttribute('role','status');
        const body = el('div',null,'ws-fields');
        const second = el('div',null,'ws-compare');
        const inputs = [];
        let group = fields[0].group;
        let mode = '';
        const edited = i => changes[i] ?? fields[i].text;
        function button(label, action) {
            const item = el('button',label);
            item.type = 'button';
            item.onclick = action;
            bar.append(item);
            return item;
        }
        if (!inline) {
            const versionsMenu = el('select');
            versionsMenu.setAttribute('aria-label','File version');
            versions.forEach((v,index) => versionsMenu.add(new Option(index ? 'Version '+(index+1) : 'Original',v,false,v===name)));
            versionsMenu.onchange = () => openFilePreview(null,null,versionsMenu.value);
            bar.append(versionsMenu);
        }
        const groups = s.order.length ? s.order : [...new Set(fields.map(f=>f.group))];
        group = groups[0];
        const reordered = () => s.order.some((g,i)=>g!==model.slides[i]);
        const refreshOrder = () => {
            s.select.replaceChildren(...groups.map((g,i)=>new Option((i+1)+' · '+g,g)));
            s.select.value=group;
        };
        if (groups.length > 1) {
            const select = el('select');
            select.setAttribute('aria-label','Section to edit');
            groups.forEach(g=>select.add(new Option(g,g)));
            select.onchange = () => { group=select.value; populate(); };
            bar.append(select);
            s.select = select;
        }
        function commit(op) {
            s.undo.push(op);
            if(s.undo.length>60)s.undo.shift();
            s.redo.length=0;
        }
        function shift(delta) {
            const i=groups.indexOf(group), j=i+delta;
            if(j<0||j>=groups.length)return toast('Already at the end of the deck.');
            const before=groups.slice();
            [groups[i],groups[j]]=[groups[j],groups[i]];
            commit({order:true,before,after:groups.slice()});
            refreshOrder(); update();
        }
        if(s.order.length>1){
            button('Move earlier',()=>shift(-1));
            button('Move later',()=>shift(1));
        }
        function batch(entries) {
            if(!entries.length)return toast('No matching text to change.');
            commit({batch:entries});
            for(const op of entries)change(op.i,op.after,true);
            update();
        }
        if(!source && !sheet){
            button('Replace text',()=>{
                const find=prompt('Text to find in this file');
                if(!find)return;
                const replacement=prompt('Replace all occurrences with');
                if(replacement==null || replacement===find)return;
                const edits=[];
                let total=0;
                for(const [i,f] of fields.entries()){
                    const before=edited(i);
                    if(f.locked || !before.includes(find))continue;
                    const parts=before.split(find);
                    total+=before.length+(parts.length-1)*(replacement.length-find.length);
                    if(total>1000000)return toast('Too much text to save.');
                    edits.push({i,before,after:parts.join(replacement)});
                }
                batch(edits);
            });
        }
        if(sheet){
            button('Go to cell',()=>{
                const ref=prompt('Cell address, e.g. B3')?.trim().toUpperCase();
                if(!ref)return;
                const i=fields.findIndex(f=>f.group===group && f.label===ref);
                if(!inputs[i])return toast('That cell is outside this sheet.');
                inputs[i].focus();inputs[i].select();
            });
        }
        const instruction = el('input');
        instruction.className='ws-instruction';
        instruction.setAttribute('aria-label','Describe an edit');
        instruction.maxLength=1500;
        instruction.placeholder=sheet ? 'Set B2 to 42 or increase B2 by 10%' :
            model.slides?.length ? 'On slide 3 replace “April” with “May”' : 'Replace “April” with “May”';
        function applyInstruction(){
            const text=instruction.value.trim().replace(/[“”]/g,'"').replace(/^please\s+/i,'');
            if(!text)return;
            const position=text.match(/^move slide (\d+) (?:to|before) (?:position |slide )?(\d+)$/i);
            if(position && groups.length>1 && s.order.length){
                const from=Number(position[1])-1;
                let to=Number(position[2])-1;
                if(!groups[from] || !groups[to])return toast('Choose two existing slide numbers.');
                if(/ before /i.test(text) && from<to)to--;
                group=groups[from]; shift(to-from); populate(); mode='compare'; update();
                instruction.value=''; return;
            }
            const edits=[];
            if(sheet){
                const match=text.match(/^(set|change|update|increase|decrease)\s+(?:cell\s+)?([a-z]+\d+)\s+(to|by)\s+(.+)$/i);
                if(!match)return toast(instruction.placeholder);
                const i=fields.findIndex(f=>f.group===group && f.label===match[2].toUpperCase());
                if(i<0 || fields[i].locked)return toast('Choose an editable cell in this sheet.');
                let value=match[4];
                const before=edited(i);
                if(/^(increase|decrease)$/i.test(match[1])){
                    if(match[3].toLowerCase()!=='by'|| !/^\d+(?:\.\d+)?%?$/.test(value) || !before.trim() ||
                        !Number.isFinite(Number(before)))return toast('Use a number or percentage with a numeric cell.');
                    let delta=Number(value.replace('%',''));
                    if(value.endsWith('%'))delta*=Number(before)/100;
                    const next=Number(before)+(/^increase$/i.test(match[1])?delta:-delta);
                    if(!Number.isFinite(next))return toast('Result is outside the numeric range.');
                    value=String(Number(next.toPrecision(15)));
                }else if(match[3].toLowerCase()!=='to')return toast(instruction.placeholder);
                if(value!==before)edits.push({i,before,after:value});
            }else{
                const match=text.match(/^(?:on slide (\d+)[,:]?\s+)?(?:replace|change|rename)\s+"([^"]+)"\s+(?:with|to)\s+"([^"]*)"(?:\s+on slide (\d+))?\.?$/i);
                if(!match || (match[1] && match[4]))return toast(instruction.placeholder);
                const n=match[1] || match[4];
                if(n && (!s.order.length || !groups[Number(n)-1]))return toast('Choose an existing slide number.');
                const target=n ? groups[Number(n)-1] : null;
                let total=0;
                for(const [i,f] of fields.entries()){
                    if(f.locked || (target && f.group!==target))continue;
                    const before=edited(i), parts=before.split(match[2]);
                    if(parts.length===1 || match[2]===match[3])continue;
                    total+=before.length+(parts.length-1)*(match[3].length-match[2].length);
                    if(total>1000000)return toast('Too much text to save.');
                    edits.push({i,before,after:parts.join(match[3])});
                }
                if(target && s.select){group=s.select.value=target;populate();}
            }
            if(!edits.length)return toast('No matching text to change.');
            mode='compare'; batch(edits); instruction.value='';
        }
        if(!source){
            bar.append(instruction);
            button('Apply edit',applyInstruction);
            instruction.onkeydown=e=>{
                if(e.key==='Enter' && !e.isComposing){e.preventDefault();applyInstruction();}
                e.stopPropagation();
            };
        }
        function change(i,value,silent=false) {
            if (value === fields[i].text) delete changes[i];
            else changes[i] = value;
            if (inputs[i] && inputs[i].value !== value) inputs[i].value = value;
            if(!silent) update();
        }
        function move(from,to,attr) {
            if (!from.length) return;
            const op = from.pop();
            to.push(op);
            if(op.order){
                groups.splice(0,groups.length,...op[attr]);
                refreshOrder(); update(); return;
            }
            if(op.batch){
                for(const item of op.batch)change(item.i,item[attr],true);
                update(); return;
            }
            if (fields[op.i].group !== group) {
                group = s.select.value = fields[op.i].group;
                populate();
            }
            change(op.i,op[attr]);
            inputs[op.i]?.focus();
        }
        const undo = button('Undo',()=>move(s.undo,s.redo,'before'));
        const redo = button('Redo',()=>move(s.redo,s.undo,'after'));
        const compare = button('Compare',async () => {
            if (mode === 'compare') mode = '';
            else {
                if (versions[0] !== name && !s.base) {
                    try { s.base = (await read(versions[0],s.signal)).fields; }
                    catch(e) { if (!s.signal.aborted) toast(e.message); return; }
                }
                mode = 'compare';
            }
            update();
        });
        const live = html ? button('Live HTML',()=>{mode=mode==='live'?'':'live';update();}) : null;
        const save = button(inline ? 'Download edit' : 'Save copy', async () => {
            if (inline) return download(name,edited(0),'text/plain');
            save.disabled = true;
            pane.inert = true;
            status.textContent = 'Saving…';
            try {
                const result = await read(name,undefined,{revision:model.revision,latest:versions.at(-1),changes,
                    slide_order:reordered()?groups.map(g=>model.slides.indexOf(g)):undefined});
                drafts.delete(s.key);
                if (current !== s) return;
                toast('Saved version '+result.version);
                openFilePreview(null,null,result.file);
            } catch(e) {
                if (current === s) { toast(e.message); update(); }
            } finally { pane.inert=false; }
        });
        save.className = 'ws-save';
        function update() {
            const count = Object.keys(changes).length + Number(reordered());
            undo.disabled = !s.undo.length;
            redo.disabled = !s.redo.length;
            save.disabled = !count && !inline;
            status.textContent = count ? 'Unsaved changes · '+count : (inline?'Local draft':'Original file preserved');
            if (count) drafts.set(s.key,{changes,order:s.order.slice(),revision:model.revision});
            else drafts.delete(s.key);
            compare.setAttribute('aria-pressed',mode==='compare');
            live?.setAttribute('aria-pressed',mode==='live');
            second.hidden = !mode;
            clearTimeout(s.timer);
            second.replaceChildren();
            if (mode==='live') {
                s.timer = setTimeout(()=>second.replaceChildren(isolatedHtml(edited(0),'Edited HTML preview')),320);
            } else if (mode==='compare') {
                const before = s.base || fields;
                second.append(el('strong',s.base?'Original → current':'Saved → draft'));
                let any = reordered();
                if(any)second.append(el('p',groups.join(' → ')));
                fields.forEach((f,i)=>{
                    if (before[i]?.text === edited(i)) return;
                    any = true;
                    second.append(el('small',f.group+' · '+f.label),el('pre',before[i]?.text || '(empty)','old'),el('pre',edited(i) || '(empty)','new'));
                });
                if (!any) second.append(el('p','No differences.'));
            }
        }
        function populate() {
            inputs.length=0;
            body.replaceChildren();
            body.classList.toggle('source-editor',source);
            body.classList.toggle('sheet-editor',sheet);
            const cells = new Map();
            fields.forEach((field,i)=>{
                if (field.group !== group) return;
                const label = el('label');
                if (sheet) {
                    const [,column,row] = /^([A-Z]+)([0-9]+)$/.exec(field.label);
                    label.style.gridRow = row;
                    label.style.gridColumn = [...column].reduce((n,c)=>26*n+c.charCodeAt(0)-64,0);
                    cells.set(row+','+label.style.gridColumn,i);
                }
                if (!source) label.append(el('small',field.label+(field.locked?' · Read only':'')));
                const input = inputs[i] = el('textarea');
                input.setAttribute('aria-label',field.group+' '+field.label);
                input.spellcheck = !source;
                input.rows = Math.min(10,Math.max(1,Math.ceil(edited(i).length/55)));
                input.value = edited(i);
                input.readOnly = !!field.locked;
                if(sheet)input.onpaste=event=>{
                    const data=event.clipboardData.getData('text/plain').replace(/\r\n?/g,'\n').replace(/\n$/,'');
                    if(!/[\t\n]/.test(data))return;
                    event.preventDefault();
                    const edits=[];
                    for(const [r,line] of data.split('\n').entries()){
                        for(const [c,value] of line.split('\t').entries()){
                            const k=cells.get((Number(label.style.gridRow)+r)+','+(Number(label.style.gridColumn)+c));
                            if(k===undefined||fields[k].locked)return toast('Paste needs an editable range inside this sheet.');
                            if(value!==edited(k))edits.push({i:k,before:edited(k),after:value});
                        }
                    }
                    if(edits.length)batch(edits);
                };
                input.oninput = () => {
                    s.undo.push({i,before:edited(i),after:input.value});
                    while (s.undo.length > (source ? 24 : 120)) s.undo.shift();
                    s.redo.length = 0;
                    change(i,input.value);
                };
                label.append(input);
                body.append(label);
            });
        }
        pane.onkeydown = event => {
            if (!(event.ctrlKey || event.metaKey)) return;
            const key = event.key.toLowerCase();
            if (['z','y','s'].includes(key)) {
                event.preventDefault();
                (key==='s'?save:key==='y'||event.shiftKey?redo:undo).click();
            }
        };
        populate();
        bar.append(status);
        content.append(body,second);
        pane.replaceChildren(bar,content);
        update();
    }
    return {hide,attach,detach,badge,get snapshot(){return snapshot;}};
})();
