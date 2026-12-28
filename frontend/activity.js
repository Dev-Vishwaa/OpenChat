// Both stored turns and live WebSocket snapshots use the same disclosure.
const ActivityLog = (() => {
    let current = null;
    let clock = null;
    let last = null;
    let startedAt = null;
    let waiting = null;

    function begin(content) {
        if (current || waiting) return;
        startedAt = performance.now();
        waiting = create();
        waiting.classList.add('activity-waiting');
        waiting.open = true;
        const pdf = typeof content === 'string' && /\b(?:generate_pdf|pdfs?)\b/i.test(content);
        const format = [
            [/\b(?:generate_doc|docx?|word document)\b/i, 'Word document'],
            [/\b(?:generate_ppt|pptx?|powerpoint|presentation|slide deck)\b/i, 'presentation'],
            [/\b(?:generate_excel|xlsx?|excel|spreadsheet|workbook)\b/i, 'spreadsheet'],
            [/^\/(?:generate_)?app\b/i, 'app'],
            [/^\/(?:generate_)?image\b/i, 'image'],
        ].find(([pattern]) => pattern.test(content || ''));
        const search = /^\/(?:deep_?search|research)\b/i.test(content) ? 'research queries' :
            /^\/(?:web_search|search)\b/i.test(content) ? 'web search' : null;
        showPreparation('Preparing ' + (search || (pdf ? 'PDF request' : format?.[1] || 'response')));
        els.messagesList.append(waiting);
        // Bring the first row above the dock even in a long conversation.
        els.messagesContainer.scrollTop = els.messagesContainer.scrollHeight;
    }

    function followsLatest() {
        const area = els.messagesContainer;
        return area.scrollHeight - area.clientHeight - area.scrollTop < 160;
    }

    function showPreparation(label, style) {
        if (!waiting) return;
        const follow = followsLatest();
        const details = style ? [style + ' style selected'] : [];
        paint(waiting, {status: 'running', elapsed_ms: 0, steps: [{label, status: 'running', details}]});
        if (follow && waiting.isConnected) els.messagesContainer.scrollTop = els.messagesContainer.scrollHeight;
    }

    function phase(label) {
        const log = current || waiting;
        if (!log) return;
        const target = log.querySelector('.activity-phase');
        if (target.textContent === (label || '')) return;
        const follow = label && followsLatest();
        target.textContent = label || '';
        target.hidden = !label;
        if (waiting && label) {
            const action = waiting.querySelector('.activity-action');
            if (action.textContent === 'Preparing response' || action.dataset.phase) {
                action.dataset.phase = 'true';
                action.textContent = label;
                target.hidden = true;
            }
        }
        if (follow) els.messagesContainer.scrollTop = els.messagesContainer.scrollHeight;
    }

    function clearWaiting() {
        if (!waiting) return;
        waiting.remove();
        waiting = null;
        clearInterval(clock);
        clock = null;
    }

    function element(tag, name, text) {
        const node = document.createElement(tag);
        node.className = name;
        if (text != null) node.textContent = text;
        return node;
    }

    function duration(ms) {
        const seconds = Math.max(0, ms / 1000);
        return seconds < 60 ? seconds.toFixed(1) + 's'
            : Math.floor(seconds / 60) + 'm ' + Math.floor(seconds % 60) + 's';
    }

    function create() {
        const log = element('details', 'activity');
        const summary = element('summary', 'activity-summary');
        summary.innerHTML = '<svg class="icon activity-star" aria-hidden="true"><use href="#i-spark"/></svg>' +
            '<span class="activity-title"></span><span class="activity-time"></span>' +
            '<span class="activity-warning"></span><svg class="icon activity-chevron" aria-hidden="true"><use href="#i-chev"/></svg>';
        const list = element('ol', 'activity-list');
        list.setAttribute('aria-live', 'polite');
        const status = element('div', 'activity-phase');
        status.setAttribute('role','status');
        status.hidden = true;
        log.append(summary, list, status);
        return log;
    }

    function groupSearches(steps) {
        const rows = [];
        for (const step of steps) {
            const previous = rows.at(-1);
            if (step.tool === 'web_search' && step.status === 'done' && !step.cached &&
                !step.retry && previous?.tool === 'web_search' && previous.status === 'done' && !previous.cached) {
                const queries = previous.queries.concat(step.queries);
                rows[rows.length - 1] = {...previous, queries, duration_ms: previous.duration_ms + step.duration_ms,
                    label: 'Ran ' + queries.length + ' searches'};
            } else {
                rows.push(step);
            }
        }
        return rows;
    }

    function renderStep(step) {
        const row = element('li', 'activity-step');
        row.dataset.status = step.status;
        const head = element('div', 'activity-head');
        const mark = element('span', 'activity-mark',
            {done:'✓', failed:'!', stopped:'–', running:'', legacy:'·'}[step.status]);
        mark.setAttribute('aria-hidden', 'true');
        const label = element('span', 'activity-action', (step.retry ? 'Retry · ' : '') + step.label);
        if (step.subject) label.append(element('span', 'activity-subject', ' · ' + step.subject));
        head.append(mark, label);
        if (step.duration_ms >= 100) head.append(element('span', 'activity-duration', duration(step.duration_ms)));
        row.append(head);
        for (const query of step.queries || []) {
            const line = element('div', 'activity-detail', query.text);
            if (query.result) line.append(element('span', 'activity-result', ' → ' + query.result));
            row.append(line);
        }
        if (step.sources) row.append(element('div', 'activity-detail', step.sources));
        for (const detail of step.details || []) row.append(element('div', 'activity-detail', detail));
        for (const detail of step.draft || []) row.append(element('div', 'activity-detail activity-draft', detail));
        return row;
    }

    function paint(log, snapshot) {
        const {steps, status, elapsed_ms: elapsed} = snapshot;
        const running = status === 'running';
        const title = {running:'Working', done:'Worked for', failed:'Failed after', stopped:'Stopped after',
                       legacy:'Tools used'}[status];
        const issues = steps.filter(step => step.status === 'failed').length;
        log.dataset.status = status;
        log.querySelector('.activity-title').textContent = title;
        log.querySelector('.activity-warning').textContent = issues ? issues + ' failed' : '';
        log.querySelector('.activity-list').replaceChildren(...groupSearches(steps).map(renderStep));
        const timer = log.querySelector('.activity-time');
        timer.textContent = status === 'legacy' ? '(' + steps.length + ')' : duration(elapsed);
        if (running) {
            clearInterval(clock);
            const tick = () => { timer.textContent = duration(performance.now() - startedAt); };
            tick();
            clock = setInterval(tick, 100);
        } else {
            log.open = !Runtime.collapse;
        }
    }

    function live(snapshot) {
        if (!snapshot?.steps?.length) return;
        if (!current) {
            // A resume includes time spent before the interruption, excluding idle time.
            const serverStart = performance.now() - (snapshot.elapsed_ms || 0);
            startedAt = Math.min(startedAt ?? serverStart, serverStart);
            if (waiting) {
                current = waiting;
                waiting = null;
                current.classList.remove('activity-waiting');
            } else {
                current = create();
                current.open = true;
                els.messagesList.insertBefore(current, state.currentResponseEl);
            }
        }
        last = snapshot;
        const area = els.messagesContainer;
        const follow = followsLatest();
        phase('');
        paint(current, snapshot);
        if (follow) area.scrollTop = area.scrollHeight;
    }

    function finish(status, finalSnapshot) {
        phase('');
        clearWaiting();
        clearInterval(clock);
        clock = null;
        const elapsed = startedAt === null ? 0 : performance.now() - startedAt;
        startedAt = null;
        if (!current) return;
        if (!finalSnapshot || finalSnapshot.status === 'running') {
            // A lost connection may interrupt the run before a final event arrives.
            const steps = last.steps.map(step => step.status === 'running'
                ? {...step, status: 'stopped', label: step.label + ' · interrupted'} : step);
            finalSnapshot = {...last, status, steps, elapsed_ms: elapsed};
        }
        paint(current, finalSnapshot);
        current = null;
        last = null;
    }

    function restore(snapshot) {
        if (!snapshot?.steps?.length || snapshot.status === 'running') return;
        const log = create();
        paint(log, snapshot);
        els.messagesList.append(log);
    }

    // Earlier servers and saved chats only have raw calls and results. Never
    // print their arguments, output, or an estimated historical duration.
    function oldStep(name, result, pending = false) {
        const label = (typeof name === 'string' ? name : 'Tool').replaceAll('_', ' ');
        const step = {label: label.charAt(0).toUpperCase() + label.slice(1), details: [],
            status: pending ? 'running' : 'legacy'};
        if (result) {
            step.status = result.error || result.exit_code ? 'failed' : 'done';
            if (step.status === 'failed') step.label += ' failed';
            if (Array.isArray(result.results)) step.details.push(result.results.length + ' results');
            if (Number.isInteger(result.sources_read) && Number.isInteger(result.sources_selected))
                step.details.push('Read ' + result.sources_read + ' of ' + result.sources_selected + ' sources');
            if (Number.isInteger(result.exit_code)) step.details.push('Exit code ' + result.exit_code);
        }
        return step;
    }

    function oldEvent(data) {
        if (startedAt === null) startedAt = performance.now();
        const steps = last?.steps.slice() || [];
        if (data.type === 'tool_start') steps.push(oldStep(data.name, null, true));
        else if (steps.length) steps[steps.length - 1] = oldStep(data.name, data.result);
        live({status: 'running', elapsed_ms: performance.now() - startedAt, steps});
    }

    function legacy(calls, results) {
        const steps = calls.map(call => oldStep(call.function?.name, results.get(call.id)));
        restore({steps, status: 'legacy'});
    }

    return {begin, showPreparation, phase, clearWaiting, live, finish, restore, legacy, oldEvent};
})();
