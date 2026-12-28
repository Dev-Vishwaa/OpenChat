// One tick per prompt, regardless of how many activity, source or file rows follow it.
(() => {
    const byId = id => document.getElementById(id);
    const stage = byId('stage'), thread = byId('thread');
    const map = byId('turnMap'), ticks = byId('turnTicks'), peek = byId('turnPeek');
    const mark = byId('markTurn');
    const livePreview = new MutationObserver(() => {
        if (preview) byId('turnAnswer').textContent = snippet(preview);
    });
    let turns = [], active, preview, hideTimer, frame, selected;
    let key, marks = new Set();
    const compact = text => text.trim().replace(/\s+/g, ' ');

    function hide() {
        clearTimeout(hideTimer);
        livePreview.disconnect();
        preview?.button.classList.remove('peeking');
        preview = null;
        peek.hidden = true;
    }
    function save() {
        try {
            if (marks.size) localStorage.setItem(key, JSON.stringify([...marks]));
            else localStorage.removeItem(key);
        } catch { toast('Bookmarks are available in this tab only.'); }
    }
    function readMarks() {
        try { marks = new Set(JSON.parse(localStorage.getItem(key) || '[]')); }
        catch { marks = new Set(); }
        for (const turn of turns) turn.button.classList.toggle('marked', marks.has(turn.id));
        if (preview) updateMark();
    }
    function updateMark() {
        const saved = marks.has(preview.id);
        mark.setAttribute('aria-pressed', String(saved));
        mark.title = saved ? 'Remove bookmark' : 'Bookmark turn';
    }
    mark.onclick = () => {
        if (!preview) return;
        if (!marks.delete(preview.id)) marks.add(preview.id);
        preview.button.classList.toggle('marked', marks.has(preview.id));
        updateMark();
        save();
    };
    window.addEventListener('storage', e => { if (e.key === key || !e.key) readMarks(); });

    function snippet(turn) {
        for (let node = turn.message.nextElementSibling; node && !node.matches('.msg-user'); node = node.nextElementSibling) {
            const text = node.querySelector('.md-content');
            if (text) {
                const lines = [...text.children].slice(0,4).map(el => compact(el.textContent)).filter(Boolean);
                const value = lines.join('\n') || compact(text.textContent);
                if (value) return value.slice(0, 380);
            }
            const file = node.querySelector('.file-name');
            if (file) return file.textContent;
        }
        return state.isStreaming && turn === turns.at(-1) ? 'Working…' : '';
    }

    function show(turn) {
        hide();
        preview = turn;
        turn.button.classList.add('peeking');
        byId('turnPrompt').textContent = turn.label;
        byId('turnAnswer').textContent = snippet(turn);
        if (turn === turns.at(-1)) livePreview.observe(thread, {childList:true, subtree:true, characterData:true});
        updateMark();
        peek.hidden = false;
        const point = turn.button.getBoundingClientRect().top - map.getBoundingClientRect().top;
        const pos = Math.min(map.clientHeight - peek.offsetHeight, point - peek.offsetHeight / 2 + 6);
        peek.style.top = Math.max(0, pos) + 'px';
    }

    function setActive(turn) {
        if (!turn) return;
        active?.button.removeAttribute('aria-current');
        active = turn;
        turn.button.setAttribute('aria-current','true');
        if (!map.contains(document.activeElement)) {
            const previous = ticks.querySelector('[tabindex="0"]');
            if (previous) previous.tabIndex = -1;
            turn.button.tabIndex = 0;
        }
        if (!map.matches(':hover, :focus-within')) reveal(turn);
    }
    function reveal(turn) {
        const y = turn.button.offsetTop;
        if (y < ticks.scrollTop || y + turn.button.offsetHeight > ticks.scrollTop + ticks.clientHeight)
            ticks.scrollTop = y - ticks.clientHeight / 2;
    }
    function jump(turn) {
        hide();
        const target = turn.message.getBoundingClientRect().top - stage.getBoundingClientRect().top;
        stage.scrollTop += target - 18;
        // Several short turns can share the same bottom scroll position.
        selected = stage.scrollTop;
        setActive(turn);
        turn.button.focus({preventScroll:true});
        hide();
        if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
            turn.message.querySelector('.bubble')?.animate(
                [{boxShadow:'0 0 0 2px var(--acc2)'}, {boxShadow:'0 0 0 2px transparent'}], 700);
        }
    }
    byId('jumpToTurn').onclick = () => { if (preview) jump(preview); };

    function follow() {
        frame = null;
        if (map.hidden || !stage.clientHeight) return;
        map.style.top = (stage.offsetTop + 12) + 'px';
        map.style.height = Math.max(0, stage.clientHeight - 24) + 'px';
        if (selected === stage.scrollTop) return;
        selected = null;
        const line = stage.getBoundingClientRect().top + 45;
        let low = 0, high = turns.length;
        if (stage.scrollTop > 0 && stage.scrollHeight - stage.scrollTop - stage.clientHeight < 3) {
            low = high - 1;
        } else {
            while (low + 1 < high) {
                const mid = (low + high) >> 1;
                if (turns[mid].message.getBoundingClientRect().top <= line) low = mid;
                else high = mid;
            }
        }
        if (turns[low] !== active) setActive(turns[low]);
    }
    function schedule() {
        if (!frame) frame = requestAnimationFrame(follow);
    }
    function build() {
        hide();
        selected = active = null;
        key = 'openchat.bookmarks.' + state.conversationId;
        const messages = [...thread.querySelectorAll(':scope > .msg-user')];
        turns = messages.map((message, index) => {
            const label = compact(message.querySelector('.bubble')?.textContent || '').slice(0,210) || 'Attachment';
            const button = document.createElement('button');
            button.className = 'turn-tick';
            button.type = 'button';
            button.tabIndex = -1;
            button.setAttribute('aria-label', (index+1) + '. ' + label);
            const turn = {message, label, button, index, id:message.dataset.turnId || 'turn-' + index};
            button.onpointerenter = e => { if (e.pointerType !== 'touch') show(turn); };
            button.onfocus = () => show(turn);
            button.onclick = e => {
                if (e.pointerType === 'touch') show(turn);
                else jump(turn);
            };
            return turn;
        });
        ticks.replaceChildren(...turns.map(turn => turn.button));
        readMarks();
        let migrated = false;
        for (const turn of turns) {
            if (turn.message.dataset.turnId && marks.delete('turn-' + turn.index)) {
                marks.add(turn.id);
                turn.button.classList.add('marked');
                migrated = true;
            }
        }
        if (migrated) save();
        map.hidden = turns.length < 2;
        schedule();
    }
    map.onpointerenter = () => clearTimeout(hideTimer);
    map.onpointerleave = e => {
        if (e.pointerType !== 'touch') hideTimer = setTimeout(hide, 135);
    };
    map.onfocusout = e => {
        if (map.contains(e.relatedTarget)) return;
        hide();
        if (active) setActive(active);
    };
    ticks.onscroll = () => {
        if (!preview) return;
        const y = preview.button.offsetTop - ticks.scrollTop;
        if (y < 0 || y >= ticks.clientHeight) hide();
        else show(preview);
    };
    map.onkeydown = e => {
        if (e.key === 'Escape' && preview) {
            e.stopPropagation();
            preview.button.focus({preventScroll:true});
            hide();
            return;
        }
        const index = (preview || active)?.index ?? 0;
        const next = {ArrowDown:index+1, ArrowUp:index-1, Home:0, End:turns.length-1};
        if (!Object.hasOwn(next, e.key)) return;
        e.preventDefault();
        const turn = turns[Math.max(0, Math.min(next[e.key], turns.length-1))];
        reveal(turn);
        turn.button.focus({preventScroll:true});
    };
    // Only rebuild for actual turn changes, never for token batches.
    new MutationObserver(records => {
        if (records.some(r => [...r.addedNodes, ...r.removedNodes].some(n => n.matches?.('.msg-user')))) build();
    }).observe(thread, {childList:true});
    const resize = new ResizeObserver(schedule);
    resize.observe(stage);
    resize.observe(thread);
    stage.addEventListener('scroll', schedule, {passive:true});
})();
