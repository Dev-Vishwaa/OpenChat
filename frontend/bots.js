// Keep the bot workspace and its drafts mounted while chat is visible.
(() => {
    const button = document.getElementById('botsButton');
    const dialog = document.getElementById('botWorkspace');
    const frame = document.getElementById('botsFrame');
    const status = document.getElementById('botsStatus');
    const retry = document.getElementById('retryBots');
    const list = document.getElementById('botList');
    const toggle = document.getElementById('toggleBotList');
    const main = document.querySelector('.app-layout');
    const sidebar = document.getElementById('sidebarContent');
    let selected = null, collapsed = false;
    try { collapsed = localStorage.getItem('openchat.botListCollapsed') === 'true'; } catch {}
    function showList() {
        const available = !!list.childElementCount && !button.hidden;
        toggle.hidden = !available;
        list.hidden = !available || collapsed;
        toggle.setAttribute('aria-expanded',String(!collapsed));
        toggle.title = (collapsed ? 'Expand' : 'Collapse') + ' bot list';
        toggle.setAttribute('aria-label',toggle.title);
    }
    toggle.onclick = () => {
        collapsed = !collapsed;
        try { localStorage.setItem('openchat.botListCollapsed', String(collapsed)); } catch {}
        showList();
        if (!collapsed) queueRoster();
    };
    function highlight(target) {
        selected = target;
        for (const row of list.querySelectorAll('button')) {
            if (row.dataset.thread === target?.key) row.setAttribute('aria-current','true');
            else row.removeAttribute('aria-current');
        }
    }
    function timeLabel(iso) {
        const date = new Date(iso), now = new Date();
        if (!iso || !Number.isFinite(date.getTime())) return '';
        const day = d => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
        const age = (day(now)-day(date))/86400000;
        if (!age) return date.toLocaleTimeString('en',{hour:'numeric',minute:'2-digit'});
        if (age === 1) return 'Yesterday';
        if (age > 1 && age < 7) return date.toLocaleDateString('en',{weekday:'short'});
        return date.toLocaleDateString('en',{month:'short',day:'numeric',
            ...(now.getFullYear() !== date.getFullYear() ? {year:'2-digit'} : {})});
    }
    function part(cls, text = '') {
        const el = document.createElement('span');
        el.className = cls;
        el.textContent = text;
        return el;
    }
    function face(person, mini = false) {
        const slot = part('bot-face');
        slot.setAttribute('aria-hidden','true');
        if (typeof person.avatar === 'string' && /^data:image\/(?:png|jpeg|webp|gif);base64,/.test(person.avatar)) {
            const img = document.createElement('img');
            img.alt = '';
            img.src = person.avatar;
            slot.append(img);
        } else Team.addMascot(slot,person.name);
        if (!slot.firstChild) {
            const initial = part('bot-initial',Array.from(person.name)[0]?.toUpperCase() || '•');
            if (/^#[a-f0-9]{6}$/i.test(person.color)) initial.style.color = person.color;
            slot.append(initial);
        }
        if (mini) slot.firstChild.dataset.still = 'true';
        return slot;
    }
    function avatar(chat) {
        if (chat.kind !== 'group' || !chat.members?.length) return face(chat);
        if (chat.memberCount === 1) return face(chat.members[0]);
        const group = part('bot-group');
        group.setAttribute('aria-hidden','true');
        group.dataset.pair = String(chat.memberCount === 2);
        for (const person of chat.members) group.append(face(person,true));
        if (chat.memberCount > 3) group.append(part('group-count','+'+(chat.memberCount-2)));
        return group;
    }
    const workLabels = new Map([['queued','Waiting in line…'],['leased','Starting…'],['running','Working…'],
        ['waiting_input','Needs an answer'],['waiting_takeover','Needs you']]);
    function renderRoster(chats) {
        const previous = new Map(Array.from(list.querySelectorAll('button'),r=>[r.dataset.thread,r]));
        let next = list.firstChild;
        function place(node) {
            if (node !== next) list.insertBefore(node,next);
            next = node.nextSibling;
        }
        for (const chat of chats) {
            const {id,name,kind='bot',spaceId} = chat;
            if (typeof id !== 'string' || !/^[a-zA-Z0-9_-]{1,128}$/.test(id) || !name) continue;
            if (chat.heading) {
                const heading = next?.classList.contains('bot-heading') ? next : part('bot-heading');
                heading.textContent = chat.heading;
                place(heading);
            }
            const key = [spaceId,kind,id].join('/');
            const target = {id,kind,spaceId,key};
            const row = previous.get(key) || document.createElement('button');
            if (!row.firstChild) {
                row.type = 'button';
                row.dataset.thread = key;
                row.dataset[kind === 'group' ? 'groupId' : 'botId'] = id;
                row.setAttribute('aria-controls','botWorkspace');
                row.onclick = () => openWorkspace(target);
                const line = part('bot-line'), text = part('bot-info');
                line.append(part('bot-name'),document.createElement('time'),part('bot-unread'));
                text.append(line,part('bot-preview'));
                row.append(text);
            }
            // Keep the existing animated element and focus when only the message changes.
            const identity = JSON.stringify([name,chat.avatar,chat.color,chat.members,chat.memberCount]);
            if (row.avatarKey !== identity) {
                row.avatarKey = identity;
                if (row.childElementCount > 1) row.firstChild.remove();
                row.prepend(avatar(chat));
            }
            const working = workLabels.get(chat.status);
            row.dataset.unread = String(!!chat.unread);
            row.dataset.busy = String(!!working);
            const mascot = row.querySelector(':scope > .bot-face .oc-mascot');
            if (mascot) mascot.dataset.working = String(!!working);
            row.title = name;
            row.querySelector('.bot-name').textContent = name;
            const stamp = row.querySelector('time');
            stamp.dateTime = chat.updatedAt || '';
            stamp.textContent = timeLabel(chat.updatedAt);
            row.querySelector('.bot-preview').textContent = working || chat.preview || 'No messages yet';
            row.querySelector('.bot-unread').setAttribute('aria-label','Unread');
            place(row);
        }
        while (next) { const extra = next; next = next.nextSibling; extra.remove(); }
        highlight(selected);
        showList();
    }
    let rosterTimer, loadingRoster = false;
    function queueRoster(delay = 350) {
        clearTimeout(rosterTimer);
        if (!document.hidden && !button.hidden) rosterTimer = setTimeout(loadRoster,delay);
    }
    document.addEventListener('visibilitychange', () => queueRoster());
    async function loadRoster() {
        if (loadingRoster) return queueRoster(1000);
        loadingRoster = true;
        clearTimeout(rosterTimer);
        try {
            const res = await fetch('/api/bots/team?view=sidebar',{
                method:'POST',cache:'no-store',signal:AbortSignal.timeout(15000)
            });
            if (!res.ok) return;
            const chats = await res.json();
            if (Array.isArray(chats)) renderRoster(chats);
        } catch { /* Retain the last successful list during a local service restart. */ }
        finally {
            loadingRoster = false;
            if (!collapsed && !document.hidden && !button.hidden && !dialog.matches(':modal')) {
                queueRoster(list.querySelector('[data-busy=true]') ? 6000 : 30000);
            }
        }
    }
    let timer, request = 0;
    const origin = 'http://127.0.0.1:5187';
    function syncThread() {
        if (!frame.src || !dialog.open) return;
        frame.contentWindow?.postMessage({type:'openchat:thread', id:selected?.id ?? null,
            kind:selected?.kind, spaceId:selected?.spaceId}, origin);
    }
    function syncAppearance() {
        if (!frame.src) return;
        const values = {
            theme:document.documentElement.dataset.theme,
            ambient:!document.body.classList.contains('plain-background')
        };
        for (const key of ['fontSize','chatWidth','railWidth','density','accent']) {
            values[key] = document.getElementById(key)?.value;
        }
        frame.contentWindow?.postMessage({type:'openchat:appearance',values},origin);
    }
    frame.addEventListener('load',syncAppearance);
    window.addEventListener('openchat:appearance-changed',syncAppearance);
    window.addEventListener('message', event => {
        if (event.source !== frame.contentWindow || event.origin !== origin) return;
        if (event.data?.type === 'openchat:return') dialog.close();
        if (event.data?.type === 'openchat:roster-changed' && !dialog.matches(':modal')) queueRoster();
        if (event.data?.type === 'openchat:mounted') {
            dialog.classList.add('bots-mounted');
            syncAppearance();
            syncThread();
        }
        if (event.data?.type === 'openchat:unmounted') dialog.classList.remove('bots-mounted');
    });
    async function refresh(restart = false, entering = false) {
        clearTimeout(timer);
        const turn = ++request;
        let failure = 'Cannot reach OpenChat. Check that the local server is running.';
        try {
            const res = await fetch('/api/bots' + (restart ? '/retry' : ''), {
                method:restart ? 'POST' : 'GET', cache:'no-store', signal:AbortSignal.timeout(5500)
            });
            if (restart && res.status === 409) return refresh(false, true);
            if (!res.ok) throw Error();
            const data = await res.json();
            if (turn !== request) return;
            button.hidden = data.state === 'off';
            showList();
            if (!dialog.open) {
                if (data.state === 'ready' && data.origin === origin) loadRoster();
                if (data.state === 'starting') timer = setTimeout(refresh,1800);
                return;
            }
            retry.hidden = data.state !== 'error';
            if (data.state === 'ready' && data.origin === origin) {
                if (entering || restart || !frame.src) {
                    failure = 'Could not connect your OpenChat session to Bots. Try again.';
                    const session = await fetch('/api/bots/session', {
                        method:'POST', cache:'no-store', signal:AbortSignal.timeout(10000)
                    });
                    if (turn !== request || !dialog.open) return;
                    if (session.status !== 204) throw Error();
                    if (!frame.src || session.headers.get('X-Workspace-Session') === 'new') {
                        dialog.classList.remove('bots-mounted');
                        const route = selected?.kind === 'group' ? '/app/g/' : '/app/';
                        frame.src = data.origin + (selected ? route + selected.id : '/app');
                    }
                }
                status.hidden = true;
                frame.hidden = false;
                if (entering) {
                    syncAppearance();
                    syncThread();
                }
                timer = setTimeout(refresh,15000);
                return;
            }
            status.textContent = data.detail || 'Bot workspace is offline.';
            status.hidden = false;
            frame.hidden = true;
            if (data.state === 'starting') timer = setTimeout(() => refresh(false, true), 1100);
        } catch {
            if (turn !== request || !dialog.open) return;
            status.textContent = failure;
            status.hidden = false;
            frame.hidden = true;
            retry.hidden = false;
        }
    }
    retry.onclick = () => {
        retry.hidden = true;
        status.textContent = 'Connecting…';
        frame.removeAttribute('src');
        refresh(true);
    };
    function openWorkspace(target = null) {
        if (window.innerWidth < 1040) closeSidebar();
        highlight(target);
        if (dialog.open && target && !frame.hidden && dialog.classList.contains('bots-mounted')) {
            syncThread();
            frame.focus();
            return;
        }
        if (dialog.open) dialog.close();
        dialog.classList.toggle('bot-thread', !!target);
        main.inert = !!target;
        frame.hidden = true;
        status.textContent = target ? 'Opening conversation…' : 'Opening bots…';
        status.hidden = false;
        retry.hidden = true;
        if (target) dialog.show();
        else dialog.showModal();
        refresh(false, true);
    }
    button.onclick = () => openWorkspace();
    sidebar.addEventListener('click', event => {
        if (selected && event.target.closest('#newChatBtn,.conversation-item,#commands button')) {
            main.inert = false;
            dialog.close();
        }
    },true);
    document.getElementById('backToChat').onclick = () => dialog.close();
    dialog.addEventListener('close', () => {
        if (dialog.open) return;
        const wasThread = !!selected;
        main.inert = false;
        dialog.classList.remove('bot-thread');
        highlight(null);
        request++;
        clearTimeout(timer);
        // Refresh the WS handshake with the workspace cookie between turns.
        if (!state.isStreaming && frame.src && state.ws?.readyState === WebSocket.OPEN) {
            state.ws.onclose = null;
            state.ws.close();
            connectWebSocket();
        }
        if (!wasThread) {
            button.focus();
            refresh();
        }
    });
    refresh();
})();
