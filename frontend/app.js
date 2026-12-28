/**
 * Open Chat — Main Application Logic
 */

// ─── State ───────────────────────────────────────────────────
const state = {
    runId: null,
    replacingTurn: false,
    reconnectHistory: null,
    ws: null,
    conversationId: null,
    conversations: {},
    drafts: new Map(),
    formattedDrafts: new Set(),
    currentResponseText: '',
    currentResponseEl: null,
    isStreaming: false,
    reconnectAttempts: 0,
    maxReconnectAttempts: 10,
    // Artifacts & Generated files registry
    generatedFilesMap: new Map(),
};

// ─── DOM References ──────────────────────────────────────────
const els = {
    sidebar:            document.getElementById('sidebar'),
    sidebarOverlay:     document.getElementById('sidebarOverlay'),
    closeSidebar:       document.getElementById('closeSidebar'),
    openSidebar:        document.getElementById('openSidebar'),
    toggleSidebar:      document.getElementById('toggleSidebar'),
    newChatBtn:         document.getElementById('newChatBtn'),
    conversationsList:  document.getElementById('conversationsList'),
    greetingTitle:      document.getElementById('greetingTitle'),
    messagesContainer:  document.getElementById('stage'),
    messagesList:       document.getElementById('thread'),
    messageInput:       document.getElementById('input'),
    plusMenuBtn:        document.getElementById('plusMenuBtn'),
    plusMenu:           document.getElementById('plusMenu'),
    modeSelector:       document.getElementById('modeSelector'),
    modeText:           document.getElementById('modeText'),
    micBtn:             document.getElementById('micBtn'),
    sendBtn:            document.getElementById('btnSend'),
    fileInput:          document.getElementById('fileInput'),
    jumpToBottomBtn:    document.getElementById('jump'),
};

// ─── Markdown Setup ──────────────────────────────────────────
const renderer = new marked.Renderer();
renderer.html = escapeHtml;

function webUrl(value) {
    if (typeof value !== 'string' || !value.trim()) return null;
    try {
        const url = new URL(value, location.href);
        return ['https:', 'http:'].includes(url.protocol) ? url.href : null;
    } catch {
        return null;
    }
}

renderer.link = function(href, title, text) {
    const url = LinkPanel.href(href) || webUrl(href);
    return url ? `<a href="${escapeHtml(url)}" title="${escapeHtml(title)}">${text}</a>` : text;
};
renderer.image = function(href, title, alt) {
    const url = webUrl(href);
    return url ? `<img src="${escapeHtml(url)}" alt="${escapeHtml(alt)}" title="${escapeHtml(title)}">` : escapeHtml(alt);
};

renderer.code = function(code, info) {
    const language = (info || '').split(/\s/, 1)[0].toLowerCase();
    const className = /^[a-z0-9_+#.-]{1,32}$/.test(language) ? 'language-' + language : '';
    return `<pre><code class="${className}">${escapeHtml(code)}</code></pre>`;
};

renderer.table = function(header, body) {
    return `<div class="table-scroll"><table class="mini-table"><thead>${header}</thead><tbody>${body}</tbody></table></div>`;
};
marked.setOptions({ renderer, gfm: true, breaks: true });

function cleanFormatting(html, documentPreview = false) {
    return DOMPurify.sanitize(html, {
        RETURN_DOM_FRAGMENT: true,
        ALLOWED_TAGS: ['a','p','br','hr','strong','b','em','i','del','blockquote','h1','h2','h3','h4','h5','h6',
            'ul','ol','li','pre','code','span','div','table','thead','tbody','tr','th','td','img','input'],
        ALLOWED_ATTR: ['href','src','alt','title','class','start','align','type','checked','disabled'],
        ALLOW_DATA_ATTR: false,
        ALLOW_ARIA_ATTR: false,
        ALLOWED_URI_REGEXP: /^https?:\/\//i,
        FORBID_TAGS: documentPreview ? ['a','img','input','style','svg','math'] : ['style','svg','math']
    });
}

function originalCodeSource(markdown, rendered) {
    // Markdown normalizes CRLF and removes the newline before the closing fence.
    // Match a complete block before restoring those bytes for a direct download.
    let open = null;
    for (const marker of markdown.matchAll(/^ {0,3}(`{3,}|~{3,})([^\r\n]*)\r?$/gm)) {
        if (!open) {
            open = marker;
            continue;
        }
        if (marker[2].trim() || marker[1][0] !== open[1][0] || marker[1].length < open[1].length) continue;
        const raw = markdown.slice(open.index + open[0].length + 1, marker.index);
        if (raw.replace(/\r\n?/g, '\n').replace(/\n$/, '') === rendered) return raw;
        open = null;
    }
    return rendered;
}

function decorateMarkdown(fragment, markdown) {
    LinkPanel.linkify(fragment);
    for (const link of fragment.querySelectorAll('a[href]')) {
        // Lightning sometimes uses 【URL】. GFM includes the closing bracket in
        // auto-linked URLs, breaking both navigation and the saved-source match.
        const label = link.textContent;
        const before = link.previousSibling;
        if (before?.nodeType === Node.TEXT_NODE && before.data.endsWith('【') &&
            /^https?:\/\//i.test(label) && label.endsWith('】') && webUrl(label) === link.href) {
            const clean = label.slice(0, -1);
            const href = webUrl(clean);
            if (href) {
                link.href = href;
                link.textContent = clean;
                link.after('】');
            }
        }
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
    }
    for (const input of fragment.querySelectorAll('input')) {
        input.type = 'checkbox';
        input.disabled = true;
    }
    for (const code of fragment.querySelectorAll('pre > code')) {
        const language = code.className.replace(/^language-/, '');
        const source = code.textContent;
        const pre = code.parentNode;
        const block = document.createElement('div');
        block.className = 'codeblock';
        block.innerHTML = '<div class="cb-head"><span class="cb-lang"></span><div class="cb-actions"></div></div>';
        block.querySelector('.cb-lang').textContent = language || 'code';
        const actions = block.querySelector('.cb-actions');
        const aliases = {javascript:'js', typescript:'ts', python:'py', python3:'py',
            markdown:'md', rust:'rs', ruby:'rb', bash:'sh', powershell:'ps1', 'c++':'cpp', 'c#':'cs'};
        const lang = language.toLowerCase();
        const extension = Object.hasOwn(aliases, lang) ? aliases[lang] :
            /^(html?|css|js|jsx|ts|tsx|py|json|csv|md|xml|ya?ml|sql|java|c|cpp|cs|go|rs|php|rb|lua|kt|swift|vue|sh|ps1)$/.test(lang) ? lang : 'txt';
        const filename = 'code.' + extension;
        if (['html','css','javascript','js'].includes(language)) {
            const preview = document.createElement('button');
            preview.className = 'cb-copy preview-btn';
            preview.textContent = 'Preview';
            preview.onclick = () => openFilePreview(null, language, filename, source);
            actions.append(preview);
        }
        const copy = document.createElement('button');
        copy.className = 'cb-copy';
        copy.textContent = 'Copy';
        copy.onclick = () => copyCode(copy);
        actions.append(copy);
        const save = document.createElement('button');
        save.type = 'button';
        save.className = 'cb-copy cb-download';
        save.title = 'Download code';
        save.setAttribute('aria-label', save.title);
        save.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-down"/></svg>';
        save.onclick = () => download(filename, originalCodeSource(markdown, source));
        actions.append(save);
        pre.replaceWith(block);
        block.append(pre);
        if (window.hljs && language && hljs.getLanguage(language)) hljs.highlightElement(code);
    }
}

// ─── Initialization ──────────────────────────────────────────
function setGreeting() {
    if (els.greetingTitle) els.greetingTitle.textContent = 'What can I help with?';
}

const compactUsage = new Intl.NumberFormat('en', {notation:'compact', maximumFractionDigits:1});
function showUsage(usage) {
    const requests = document.getElementById('usageRequests');
    const count = usage.requests.toLocaleString() + ' provider request' + (usage.requests === 1 ? '' : 's');
    requests.textContent = count + ' · ' + usage.tools.toLocaleString() + ' tool call' + (usage.tools === 1 ? '' : 's');
    const tokens = usage.input_tokens + usage.output_tokens;
    const known = tokens.toLocaleString();
    document.getElementById('usageSummary').textContent = [
        [usage.requests, 'request'], [usage.tools, 'tool call'], [tokens, 'token']
    ].map(([n, label]) => compactUsage.format(n) + ' ' + label + (n === 1 ? '' : 's')).join(' · ');
    const extra = usage.reserved_or_estimated ? ' · ' + usage.reserved_or_estimated.toLocaleString() + ' reserved or estimated' : '';
    document.getElementById('usageTokens').textContent = known + ' reported tokens' + extra;
}

async function refreshUsage() {
    try {
        const response = await fetch('/api/usage');
        if (!response.ok) throw new Error();
        showUsage(await response.json());
    } catch {
        document.getElementById('usageSummary').textContent = 'Usage unavailable';
        document.getElementById('usageRequests').textContent = 'Usage unavailable';
        document.getElementById('usageTokens').textContent = '';
    }
}

function updateUIState() {
    if (els.messagesList.children.length === 0) {
        document.body.classList.add("chat-empty");
        setGreeting();
    } else {
        document.body.classList.remove("chat-empty");
    }
}

async function init() {
    updateUIState();
    Runtime.init();
    setupEventListeners();
    Interface.init();
    refreshUsage();
    await fetchConversations();

    const last=Interface.restore();
    const available=Object.values(state.conversations).filter(c=>!Projects.item(c.id).archived)
        .sort((a,b)=>b.updated_at-a.updated_at);
    if ((last==='new' && state.drafts.has('new')) || !available.length) {
        switchComposer(crypto.randomUUID(),true);
    } else {
        await loadConversation(available.find(c=>c.id===last)?.id || available[0].id);
    }

    connectWebSocket();
    els.messageInput.focus();
    document.body.classList.add('loaded');
    if (window.Core && document.querySelectorAll('.msg').length > 0) Core.setMode('chat');
}

// ─── WebSocket ───────────────────────────────────────────────
function connectWebSocket() {
    if (Power.offline) return;
    updateConnectionStatus('connecting');
    try {
        const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        state.ws = new WebSocket(`${wsProtocol}//${window.location.host}/ws/chat`);
        state.ws.onopen = () => {
            if (state.reconnectHistory) {
                const id = state.reconnectHistory;
                state.reconnectHistory = null;
                loadConversation(id);
            }
            updateConnectionStatus('connected');
            state.reconnectAttempts = 0;
        };
        state.ws.onmessage = handleWebSocketMessage;
        state.ws.onclose = async () => {
            if (Power.offline) return;
            if (state.isStreaming) {
                state.reconnectHistory = state.conversationId;
                handleDone('stopped');
            }
            updateConnectionStatus('disconnected');
            try {
                const session = await fetch('/api/session', {method: 'HEAD'});
                if (session.status === 401) {
                    const link = document.createElement('a');
                    link.href = '/login';
                    link.textContent = 'Unlock OpenChat';
                    document.getElementById('statusText')?.replaceChildren(link);
                    return;
                }
            } catch {
                // The server can be temporarily unavailable during restart.
            }
            handleReconnect();
        };
        state.ws.onerror = (err) => console.error('WebSocket Error:', err);
    } catch (e) {
        console.error('WebSocket creation failed:', e);
        handleReconnect();
    }
}

function handleReconnect() {
    if (state.reconnectAttempts < state.maxReconnectAttempts) {
        state.reconnectAttempts++;
        const delay = Math.min(1000 * Math.pow(1.5, state.reconnectAttempts), 10000);
        setTimeout(connectWebSocket, delay);
    }
}

function updateConnectionStatus(status) {
    const dot = document.getElementById('statusDot');
    const text = document.getElementById('statusText');
    if (!dot || !text) return;
    
    dot.dataset.status = status;
    if (status === 'connected') {
        text.textContent = 'Connected';
    } else if (status === 'connecting') {
        text.textContent = 'CONNECTING...';
    } else if (status === 'disconnected') {
        text.textContent = 'Offline';
    }
}

// ─── WebSocket Message Router ────────────────────────────────
function handleWebSocketMessage(event) {
    if (Power.offline) return;
    const data = JSON.parse(event.data);
    if (data.type === 'shutdown') return Power.shutdown();
    if (data.type === 'stop_all') return Power.stopLocalWork();
    document.body.classList.remove("chat-empty");

    if (data.run_id && (data.run_id !== state.runId || data.conversation_id !== state.conversationId)) return;
    TaskPanel.update(data);
    if (data.members) Team.live(data.members);
    switch (data.type) {
        case 'team':
        case 'run_started':
        case 'thinking_start':
        case 'thinking_token':
        case 'thinking_end':
        case 'tool_start_pending':
        case 'deep_search_progress':
        case 'progress':
        case 'plan_start':
        case 'plan_end':
            break;
        case 'token':
        case 'plan_token':
            handleToken(data.content);
            break;
        case 'activity':
            ActivityLog.live(data.activity);
            break;
        case 'model_status':
            ActivityLog.phase(data.label);
            break;
        case 'generation_request':
            ActivityLog.showPreparation(data.label, data.style);
            break;
        case 'pdf_request':
            ActivityLog.showPreparation('Preparing PDF request', data.style);
            break;
        case 'tool_start':
        case 'tool_result':
            ActivityLog.oldEvent(data);
            break;
        case 'file_generated':
            handleFileGenerated(data.name, data.url, data.file_type, data.raw_content);
            break;
        case 'image_generated':
            handleImageGenerated(data.url, data.prompt);
            break;
        case 'usage':
            showUsage(data.usage);
            break;
        case 'stopped':
        case 'done':
            handleDone(data.type, data.activity);
            if (data.run_id) {
                fetchConversations();
                loadConversation(data.conversation_id);
            }
            if (data.type === 'stopped') {
                refreshUsage();
                toast('Generation stopped');
            }

            break;
        case 'error':
            if (data.saved_steps && data.run_id) {
                handleDone('failed', data.activity);
                toast('Task interrupted. Completed steps are saved.');
                loadConversation(data.conversation_id);
            } else if (data.saved_sources && data.run_id) {
                handleDone('failed', data.activity);
                toast('Answer interrupted. Your search sources are saved.');
                loadConversation(data.conversation_id);
            } else if (data.can_continue && data.run_id) {
                handleDone('failed', data.activity);
                toast('Reply interrupted. You can continue from the saved text.');
                loadConversation(data.conversation_id);
            } else handleError(data.message || data.error, data.activity);
            refreshUsage();
            fetchConversations();
            break;
        case 'new_chat':
            switchComposer(data.conversation_id, true);
            break;
        default:
            console.warn('Unknown WS message type:', data.type);
    }
}

// ─── Token Streaming ─────────────────────────────────────────
let renderRAF = null;
let renderTimer = null;
let lastStreamPaint = 0;

function handleToken(token) {
    // Whitespace before a streamed tool call must not dismiss the progress row.
    if (!state.currentResponseEl && !token.trim()) {
        state.currentResponseText += token;
        return;
    }
    if (!state.currentResponseEl) createAiMessageElement();
    if (token.trim()) ActivityLog.phase('');
    state.currentResponseText += token;
    if (renderRAF !== null || renderTimer !== null) return;
    const paint = () => {
        lastStreamPaint = performance.now();
        renderRAF = null;
        const md = state.currentResponseEl?.querySelector('.msg-body');
        if (!md) return;
        renderMarkdownSafely(md, Citations.streaming(state.currentResponseText));
        md.classList.add('streaming');
        scrollToBottom();
    };
    // Re-parsing a long answer for every small network chunk blocks typing.
    const interval = state.currentResponseText.length > 4000 ? 100 : 34;
    const delay = lastStreamPaint + interval - performance.now();
    if (delay > 0) {
        renderTimer = setTimeout(() => {
            renderTimer = null;
            renderRAF = requestAnimationFrame(paint);
        }, delay);
    } else renderRAF = requestAnimationFrame(paint);
}

function getFileIcon(fileType) {
    const ext = String(fileType || '').toLowerCase();
    const icon = ['png','jpg','jpeg','gif','webp','svg'].includes(ext) ? 'img' :
        ['xls','xlsx','csv'].includes(ext) ? 'grid' : ['ppt','pptx'].includes(ext) ? 'chart' :
        ['html','htm','py','js','css','json'].includes(ext) ? 'code' : 'file';
    return '<svg class="icon" aria-hidden="true"><use href="#i-' + icon + '"/></svg>';
}

function handleFileGenerated(name, url, fileType, rawContent, targetBody = null) {
    const ftype = (fileType || (name ? name.split('.').pop() : 'file')).toLowerCase();
    const fileName = name || url?.split('/').pop();
    url = managedDownload(fileName);
    if (!url) return;

    // Register into state map
    state.generatedFilesMap.set(url, {
        name: fileName,
        url: url,
        fileType: ftype,
        rawContent: rawContent || null,
        timestamp: Date.now()
    });

    if (!targetBody && !state.currentResponseEl) createAiMessageElement();
    const body = targetBody || state.currentResponseEl.querySelector('.msg-body') || state.currentResponseEl;

    let existingCard = body.querySelector(`.file-card[data-filename="${CSS.escape(fileName)}"]`);
    if (!existingCard) {
        const card = document.createElement('div');
        card.className = 'file-card';
        card.setAttribute('data-filename', fileName);
        card.innerHTML = `
            <div class="file-icon">${getFileIcon(ftype)}</div>
            <div class="file-info">
                <div class="file-name" title="${escapeHtml(fileName)}">${escapeHtml(fileName)}</div>
                <div class="file-meta">${escapeHtml(ftype.toUpperCase())} · Saved locally</div>
            </div>
            <div class="file-card-actions">
                <button class="preview-btn-card" aria-label="Preview" title="Open file preview">
                    <svg class="icon"><use href="#i-eye"/></svg>
                    <span>Preview</span>
                </button>
                <a href="${escapeHtml(url)}" download="${escapeHtml(fileName)}" class="download-btn" title="Download">
                    <svg class="icon"><use href="#i-down"/></svg>
                </a>
            </div>
        `;
        // Click handled by global document listener to avoid double-fire
        card.setAttribute('data-url', url);
        card.setAttribute('data-ftype', ftype);
        if (rawContent) card.setAttribute('data-raw', 'true');
        body.appendChild(card);
        scrollToBottom();
    }
}

function populateArtifactsSwitcher() {} // Deprecated, replaced by Universal Preview Modal

let previewRequest = null;
let previewTrigger = null;

// Resize both panes without reloading the preview or losing the chat selection.
const PreviewSplit = (() => {
    const layout = document.querySelector('.app-layout');
    const panel = document.getElementById('previewModal');
    const grip = document.getElementById('previewSplitter');
    const desktop = matchMedia('(min-width:800px)');
    const key = 'openchat.previewRatio';
    const defaultRatio = .44;
    let ratio = defaultRatio;
    let drag = null;
    try {
        const saved = Number(localStorage.getItem(key));
        if (saved > 0 && saved < 1) ratio = saved;
    } catch {}

    function bounds() {
        const {right, width} = layout.getBoundingClientRect();
        return {right, width, min: 320, max: Math.max(320, width - 390)};
    }

    function apply(preferred) {
        if (!desktop.matches || !panel.classList.contains('open')) return;
        const {width, min, max} = bounds();
        const px = Math.round(Math.min(max, Math.max(min, preferred ?? width * ratio)));
        if (preferred != null) ratio = px / width;
        panel.style.setProperty('--preview-width', px + 'px');
        grip.setAttribute('aria-valuemin', String(Math.round(min / width * 100)));
        grip.setAttribute('aria-valuemax', String(Math.round(max / width * 100)));
        grip.setAttribute('aria-valuenow', String(Math.round(px / width * 100)));
        grip.setAttribute('aria-valuetext', Math.round(px / width * 100) + '% preview');
    }

    function save() {
        try { localStorage.setItem(key, String(ratio)); } catch {}
    }

    function stop() {
        if (!drag) return;
        const id = drag.id;
        drag = null;
        layout.classList.remove('resizing-preview');
        if (grip.hasPointerCapture(id)) grip.releasePointerCapture(id);
        save();
    }

    function reset() {
        ratio = defaultRatio;
        apply();
        save();
    }

    grip.addEventListener('pointerdown', event => {
        if (event.button !== 0 || drag || !desktop.matches) return;
        event.preventDefault();
        grip.setPointerCapture(event.pointerId);
        drag = {id:event.pointerId, offset:event.clientX - panel.getBoundingClientRect().left};
        layout.classList.add('resizing-preview');
    });
    grip.addEventListener('pointermove', event => {
        if (drag?.id !== event.pointerId) return;
        apply(bounds().right - event.clientX + drag.offset);
    });
    for (const name of ['pointerup','pointercancel','lostpointercapture']) {
        grip.addEventListener(name, event => { if (drag?.id === event.pointerId) stop(); });
    }
    grip.addEventListener('dblclick', reset);
    grip.addEventListener('keydown', event => {
        const step = event.shiftKey ? 80 : 24;
        const width = panel.getBoundingClientRect().width;
        const limits = bounds();
        const values = {ArrowLeft:width+step, ArrowRight:width-step, Home:limits.min, End:limits.max};
        if (event.key === 'Enter') reset();
        else if (Object.hasOwn(values, event.key)) {
            apply(values[event.key]);
            save();
        } else return;
        event.preventDefault();
    });
    window.addEventListener('blur', stop);
    desktop.addEventListener('change', () => { stop(); apply(); });
    new ResizeObserver(() => apply()).observe(layout);
    return {apply, stop};
})();

function closeFilePreview() {
    LinkPanel.close();
    Workspace.hide();
    PreviewSplit.stop();
    previewRequest?.abort();
    previewRequest = null;
    document.getElementById('previewModalBody').replaceChildren();
    document.getElementById('previewModal').classList.remove('open');
    document.getElementById('downloadModalBtn').onclick = null;
    previewTrigger?.focus({preventScroll:true});
    previewTrigger = null;
}

function showPreviewPanel(name, trigger = document.activeElement) {
    closeFilePreview();
    previewTrigger = trigger;
    document.getElementById('previewModalName').textContent = name;
    document.getElementById('previewModal').classList.add('open');
    PreviewSplit.apply();
    const close = document.getElementById('closeModalBtn');
    close.onclick = closeFilePreview;
    document.getElementById('previewModalBackdrop').onclick = closeFilePreview;
    close.focus({preventScroll:true});
}

function managedDownload(name) {
    if (typeof name !== 'string' || !name || name.startsWith('.') || /[\\/\u0000-\u001f]/.test(name)) return null;
    return '/api/download/' + encodeURIComponent(name);
}

function isolatedHtml(content, title) {
    const frame = document.createElement('iframe');
    frame.title = title;
    frame.sandbox = 'allow-scripts';
    frame.referrerPolicy = 'no-referrer';
    const policy = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; form-action 'none'; base-uri 'none'";
    // Games can read innerWidth and innerHeight immediately on startup.
    // Let Brave lay out the sandbox first so they never start at 0 × 0.
    const ready = new ResizeObserver(([entry]) => {
        if (!frame.isConnected) return ready.disconnect();
        if (!entry.contentRect.width || !entry.contentRect.height) return;
        ready.disconnect();
        frame.srcdoc = `<!doctype html><meta http-equiv="Content-Security-Policy" content="${policy}">` + content;
    });
    ready.observe(frame);
    return frame;
}

async function openFilePreview(url, fileType, name, rawContent) {
    const fileUrl = managedDownload(name);
    if (!fileUrl) return;
    showPreviewPanel(name);
    const body = document.getElementById('previewModalBody');
    const type = String(fileType || name.split('.').pop()).toLowerCase();
    document.getElementById('previewModalIcon').innerHTML = getFileIcon(type);
    document.getElementById('downloadModalBtn').onclick = () => {
        if (rawContent != null) return download(name, rawContent, 'text/plain');
        const a = document.createElement('a');
        a.href = fileUrl;
        a.download = name;
        a.click();
    };

    const request = new AbortController();
    previewRequest = request;
    const officeNames = {docx:'Word', pptx:'PowerPoint', xlsx:'Excel'};
    const loading = document.createElement('div');
    loading.className = 'office-loading';
    loading.setAttribute('role', 'status');
    loading.textContent = officeNames[type] ? 'Rendering with ' + officeNames[type] + '…' : 'Loading preview…';
    body.replaceChildren(loading);
    const isHtml = type === 'html' || type === 'htm';
    const isImage = ['png','jpg','jpeg','gif','webp','svg'].includes(type);
    try {
        let data = {};
        if (rawContent != null) {
            data = {view_type: isHtml ? 'iframe_html' : 'code', content: rawContent};
        } else {
            const res = await fetch('/api/preview/' + encodeURIComponent(name), {signal: request.signal});
            if (res.ok) data = await res.json();
            if (!data.success) data = {};
        }
        if (request.signal.aborted) return;
        if (data.success || rawContent != null) Workspace.attach(name,rawContent,request.signal);
        if (data.truncated) document.getElementById('previewModalName').textContent = name + ' · Partial preview';
        if (data.view_type === 'html') document.getElementById('previewModalName').textContent = name + ' · Extracted content';
        if (data.view_type === 'office') {
            officePreview(body, data, request.signal);
        } else if (data.view_type === 'iframe_html') {
            body.replaceChildren(isolatedHtml(data.content, name));
        } else if (data.view_type === 'html') {
            const div = document.createElement('div');
            div.className = 'html-preview';
            div.append(cleanFormatting(data.content, true));
            body.replaceChildren(div);
        } else if (data.view_type === 'code') {
            const pre = document.createElement('pre');
            pre.className = 'code-preview';
            const code = document.createElement('code');
            code.textContent = data.content;
            pre.append(code);
            body.replaceChildren(pre);
        } else if (isImage) {
            const img = document.createElement('img');
            img.className = 'img-preview';
            img.alt = name;
            img.src = fileUrl;
            body.replaceChildren(img);
        } else if (type === 'pdf' && name.toLowerCase().endsWith('.pdf')) {
            const frame = document.createElement('iframe');
            frame.title = name;
            frame.src = fileUrl;
            body.replaceChildren(frame);
        } else {
            body.textContent = 'Preview unavailable. Use Download to open this file.';
        }
    } catch {
        if (!request.signal.aborted) body.textContent = 'Preview unavailable. Use Download to open this file.';
    }
}

function handleImageGenerated(url, prompt) {
    url = webUrl(url);
    if (!url) return;
    if (!state.currentResponseEl) createAiMessageElement();

    const img = document.createElement('img');
    img.src = url;
    img.alt = prompt || 'Generated image';
    img.className = 'generated-image';
    img.onclick = () => {
        const viewer = document.createElement('dialog');
        const full = img.cloneNode(false);
        full.style.maxWidth = '85vw';
        viewer.append(full);
        viewer.onclick = () => viewer.close();
        viewer.onclose = () => viewer.remove();
        document.body.append(viewer);
        viewer.showModal();
    };

    const wrapper = state.currentResponseEl.querySelector('.msg-body') || state.currentResponseEl;
    wrapper.appendChild(img);
    scrollToBottom();
}

// ─── Done / Error ────────────────────────────────────────────

function handleDone(status = 'done', activity) {
    Team.finish(status);
    TaskPanel.finish(status);
    state.currentResponseText = Citations.streaming(state.currentResponseText);
    Voice.done(status,state.currentResponseText);
    ActivityLog.finish(status, activity);
    if (renderRAF !== null) {cancelAnimationFrame(renderRAF); renderRAF=null;}
    if (renderTimer !== null) {clearTimeout(renderTimer); renderTimer=null;}
    lastStreamPaint = 0;
    if (state.currentResponseEl) {
        state.currentResponseEl.dataset.raw = state.currentResponseText;
    }
    state.isStreaming = false;
    state.runId = null;
    state.replacingTurn = false;
    els.sendBtn.setAttribute("aria-label","Send message");
    els.messageInput.disabled = false;
    // Reset send button
    els.sendBtn.classList.remove('generating');

    els.sendBtn.title = 'Send message';
    updateAttachmentStatus();
    

    removeTypingIndicator();

    // Final markdown render & File Scan
    if (state.currentResponseEl && state.currentResponseText) {
        const md = state.currentResponseEl.querySelector('.msg-body');
        if (md) {
            const attachments = [...md.querySelectorAll(':scope > .file-card, :scope > .generated-image')];
            renderMarkdownSafely(md, state.currentResponseText);
            md.append(...attachments);
        }
    }
    
    // Reset state
    if (state.currentResponseEl) {
        const md = state.currentResponseEl.querySelector('.msg-body');
        if (md) md.classList.remove('streaming');
    }
    state.currentResponseEl = null;
    state.currentResponseText = '';
    if (!document.getElementById('settingsPanel').matches(':popover-open') &&
        !document.activeElement.closest('#previewModal')) els.messageInput.focus();
    document.body.classList.remove('gen');
    if (window.Core) Core.setMood('idle');
}

function handleError(errorMsg, activity) {
    const replacing = state.replacingTurn;
    handleDone('failed', activity);
    if (replacing) {
        // The server discards the draft on failure. Undo the optimistic edit too.
        toast(errorMsg || 'Could not replace the reply');
        loadConversation(state.conversationId);
        return;
    }
    const errEl = document.createElement('div');
    errEl.className = 'msg msg-ai';
    errEl.innerHTML = `
        <span class="reply-error">Error</span>
        <div class="msg-body" style="color:var(--red)">${escapeHtml(errorMsg || 'Unknown error')}</div>
    `;
    els.messagesList.appendChild(errEl);
    scrollToBottom();
}

// ─── Send / Stop ─────────────────────────────────────────────
function handleSendOrStop() {
    if (state.isStreaming) {
        stopGeneration();
    } else {
        sendMessage();
    }
}

function sendMessage(overrideText, clarificationId = null) {
    if (Dictation.active) return toast('Finish dictation before sending.');
    if (state.isStreaming || !state.ws || state.ws.readyState !== WebSocket.OPEN) return;
    const blocked = attachmentBlockReason();
    if (blocked) return toast(blocked);

    const text = (typeof overrideText === 'string' ? overrideText : els.messageInput.value).trim();
    if (!text && !document.querySelector('.file-tags [data-attachment-id]')) return;
    const artifact = Workspace.snapshot;
    document.body.classList.remove("chat-empty");

    const hero = document.getElementById('hero');
    if (hero) { hero.classList.add('gone'); setTimeout(() => hero.classList.add('hidden'), 600); }

    // User message bubble
    const userMsg = document.createElement('div');
    userMsg.className = 'msg msg-user';
    userMsg.innerHTML = `
        <div style="display: flex; flex-direction: column; align-items: flex-end; width: 100%;">
            <div class="uwrap"><div class="bubble">${escapeHtml(text)}</div></div>
            <div class="user-message-actions" style="display: flex; gap: 8px; margin-top: 6px; opacity: 0; transition: opacity 0.2s;">
                <button class="icon-btn edit-msg-btn" style="width: 28px; height: 28px;" title="Edit message">
                    <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"></path></svg>
                </button>
                <button class="icon-btn copy-msg-btn" style="width: 28px; height: 28px;" title="Copy message">
                    <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
                </button>
            </div>
        </div>
    `;
    FormattedText.render(userMsg.querySelector('.bubble'), text);
    Workspace.badge(userMsg, artifact);
    els.messagesList.appendChild(userMsg);
    
    const actionsDiv = userMsg.querySelector('.user-message-actions');
    userMsg.onmouseenter = () => { actionsDiv.style.opacity = '0.6'; };
    userMsg.onmouseleave = () => { actionsDiv.style.opacity = '0'; };
    
    const copyBtn = userMsg.querySelector('.copy-msg-btn');
    if (copyBtn) {
        copyBtn.onclick = () => {
            FormattedText.copy(userMsg.querySelector('.bubble'), text, 'Message copied');
            const originalHtml = copyBtn.innerHTML;
            copyBtn.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="20 6 9 17 4 12"></polyline></svg>`;
            setTimeout(() => copyBtn.innerHTML = originalHtml, 2000);
        };
    }

    // Enter streaming mode
    state.isStreaming = true;
    state.currentResponseText = '';
    els.sendBtn.classList.add('generating');
    els.sendBtn.title = 'Stop generation';
    els.sendBtn.setAttribute('aria-label','Stop generation');
    
    document.body.classList.add('gen');

    // Send to backend
    const attachmentIds = [...document.querySelectorAll('.file-tags [data-attachment-id]')].map(el => el.dataset.attachmentId);
    startRun({type:'message', content:text || 'Review the attached files.', attachment_ids:attachmentIds,
              ...(clarificationId ? {clarification_id:clarificationId} : {}),
              ...(artifact ? {artifact_context:artifact} : {})});
    clearAttachments();

    els.messageInput.value = '';
    autoResizeTextarea();
    Interface.persist();
    scrollToBottom(true);
}

function stopGeneration() {
    if (!state.isStreaming) return;

    if (state.ws?.readyState === WebSocket.OPEN && state.runId) {
        state.ws.send(JSON.stringify({type:'stop', run_id:state.runId, conversation_id:state.conversationId}));
        els.sendBtn.title = 'Stopping…';
    }
}

function startRun(payload) {
    if (state.ws?.readyState !== WebSocket.OPEN) return;
    Team.close();
    state.runId = crypto.randomUUID();
    TaskPanel.begin();
    state.replacingTurn = payload.type !== 'message';
    state.isStreaming = true;
    els.sendBtn.disabled = false;
    state.currentResponseText = '';
    document.body.classList.add('gen');
    if (payload.type==='message' && Projects.selected() && !state.conversations[state.conversationId]) {
        payload.project_id = Projects.selected();
    }
    state.ws.send(JSON.stringify({...payload, auto_team:Team.auto, run_id:state.runId, conversation_id:state.conversationId, ...Runtime.generation()}));
    // Edits remove the old DOM after dispatch, so attach their row after that cleanup.
    if (payload.type === 'edit_message') {
        queueMicrotask(() => { if (state.isStreaming) ActivityLog.begin(payload.content); });
    } else {
        ActivityLog.begin(payload.content);
    }
    els.sendBtn.classList.add('generating');
    els.sendBtn.title = 'Stop generation';
    els.sendBtn.setAttribute('aria-label','Stop generation');
}

// ─── AI Message Element ──────────────────────────────────────
function createAiMessageElement() {
    removeTypingIndicator();
    state.currentResponseEl = document.createElement('div');
    state.currentResponseEl.className = 'msg msg-ai';
    state.currentResponseEl.innerHTML = `
        <div class="toolstack"></div>
        <div class="msg-body"></div>
        <div class="ai-actions" style="display: flex; align-items: center; gap: 6px; margin-top: 8px;">
            <button class="act" title="Copy text" data-act="copy"><svg class="icon"><use href="#i-copy"/></svg></button>
            <button class="act" title="Download as .md" data-act="save"><svg class="icon"><use href="#i-down"/></svg></button>
            <button class="act" title="Refresh response" data-act="refresh"><svg class="icon"><use href="#i-refresh"/></svg></button>
            <span class="ai-stats" style="margin-left: 8px; font-size: 11px; color: var(--faint); font-family: var(--mono); letter-spacing: 0.05em;"></span>
        </div>
    `;
    
    // Add event listeners to the actions
    const actions = state.currentResponseEl.querySelector('.ai-actions');
    actions.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-act]');
        if (!btn) return;
        
        const act = btn.dataset.act;
        const msgBody = btn.closest('.msg-ai').querySelector('.msg-body');
        const textContent = Citations.streaming(state.currentResponseText) || msgBody.innerText;
        
        if (act === 'copy') {
            FormattedText.copy(msgBody.querySelector('.md-content'), textContent, 'Answer copied');
        } else if (act === 'save') {
            download(`answer-${Date.now().toString(36)}.md`, textContent, 'text/markdown');
            toast('Answer saved as .md');
        } else if (act === 'refresh') {
            if (!state.isStreaming) startRun({type:'regenerate'});
        }
    });

    els.messagesList.appendChild(state.currentResponseEl);
}

// ─── Typing Indicator ────────────────────────────────────────
function removeTypingIndicator() {
    ActivityLog.clearWaiting();
}

// ─── Event Listeners ─────────────────────────────────────────
function prefixDraft(command) {
    if (Dictation.active) return toast('Finish dictation first.');
    FormattedText.plain();
    els.messageInput.value = command + els.messageInput.value.replace(/^\/\w+\s+/, '');
    els.messageInput.focus();
    autoResizeTextarea();
}

function setupEventListeners() {
    document.addEventListener('keydown', event => {
        const preview = document.getElementById('previewModal');
        if (event.key === 'Escape') {
            if (document.querySelector(':popover-open')) return;
            if (LinkPanel.active) return LinkPanel.close();
            if (preview.classList.contains('open')) return closeFilePreview();
            if (els.sidebar.classList.contains('open')) return closeSidebar();
            closePlusMenu();
            document.getElementById('modeMenu').classList.remove('open');
            els.modeSelector.setAttribute('aria-expanded','false');
        }
        const panel = els.sidebar.classList.contains('open') && window.innerWidth < 1040 ? els.sidebar :
            (preview.classList.contains('open') && window.innerWidth < 800 ? preview : null);
        if (panel && event.key === 'Tab') {
            const list = [...panel.querySelectorAll('button:enabled, input:enabled, a[href], iframe, [tabindex="0"]')].filter(el=>el.getClientRects().length);
            const first=list[0], last=list[list.length-1];
            if (event.shiftKey && document.activeElement===first) {event.preventDefault();last?.focus();}
            else if (!event.shiftKey && document.activeElement===last) {event.preventDefault();first?.focus();}
        }
    });

    // Send / Stop
    els.sendBtn.addEventListener('click', handleSendOrStop);
    els.messageInput.addEventListener('keydown', (e) => {
        if (e.defaultPrevented || e.isComposing) return;
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            if (!state.isStreaming) sendMessage();
        }
    });
    els.messageInput.addEventListener('input', autoResizeTextarea);

    // Jump to bottom button
    if (els.jumpToBottomBtn) {
        els.jumpToBottomBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            scrollToBottom(true);
        });
        
        const checkScroll = () => {
            const c = els.messagesContainer || document.getElementById('stage');
            if (!c) return;
            const distFromBottom = c.scrollHeight - c.scrollTop - c.clientHeight;
            if (distFromBottom > 100) {
                els.jumpToBottomBtn.classList.remove('hidden');
            } else {
                els.jumpToBottomBtn.classList.add('hidden');
            }
        };

        if (els.messagesContainer) {
            els.messagesContainer.addEventListener('scroll', checkScroll, { passive: true });
        }
        window.addEventListener('scroll', checkScroll, { passive: true });
    }

    // File upload
    els.fileInput.addEventListener('change', handleFileUpload);

    

    // Drag and Drop
    let dragDepth = 0;
    const dropzone = document.getElementById('dropzone');
    
    document.body.addEventListener('dragenter', (e) => {
        e.preventDefault();
        dragDepth++;
        if (dropzone) dropzone.classList.add('on');
    });
    
    document.body.addEventListener('dragover', (e) => {
        e.preventDefault();
    });
    
    document.body.addEventListener('dragleave', (e) => {
        dragDepth--;
        if (dragDepth <= 0) {
            dragDepth = 0;
            if (dropzone) dropzone.classList.remove('on');
        }
    });
    
    document.body.addEventListener('drop', (e) => {
        e.preventDefault();
        dragDepth = 0;
        if (dropzone) dropzone.classList.remove('on');
        
        if (e.dataTransfer && e.dataTransfer.files) {
            // Fake an event object to pass to handleFileUpload
            const fakeEvent = { target: { files: e.dataTransfer.files } };
            handleFileUpload(fakeEvent);
        }
    });


    document.querySelector('.quick-actions').addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button) return;
        if (button.hasAttribute('data-attach')) els.fileInput.click();
        else prefixDraft(button.dataset.prefill);
    });
    const filter = document.getElementById('findChats');
    filter.addEventListener('input',searchMessages);
    document.getElementById('chatScope').addEventListener('change',searchMessages);
    document.addEventListener('keydown', event => {
        if(event.altKey && !event.repeat && !event.ctrlKey && !event.metaKey &&
                !document.querySelector('dialog[open]') && !event.isComposing){
            const key=event.key.toLowerCase();
            if(key==='b'||key==='n'||key===','){
                event.preventDefault();
                if(key==='n')els.newChatBtn.click();
                if(key===',')document.getElementById('settingsButton').click();
                if(key==='b'){
                    if(innerWidth>=1040)els.toggleSidebar.click();
                    else if(els.openSidebar.getAttribute('aria-expanded')==='true')closeSidebar();
                    else openSidebar();
                }
                return;
            }
        }
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
            event.preventDefault();
            if (window.innerWidth < 1040) openSidebar();
            else if (document.body.classList.contains('sidebar-collapsed')) els.toggleSidebar.click();
            filter.focus({preventScroll:true});
            filter.select();
        }
    });
    // Sidebar
    try {
        setSidebarCollapsed(localStorage.getItem('openchat.sidebarCollapsed') === 'true');
    } catch {
        // Browser storage may be unavailable in a private window.
    }
    els.toggleSidebar.addEventListener('click', () => {
        const collapsed = !document.body.classList.contains('sidebar-collapsed');
        setSidebarCollapsed(collapsed);
        try {
            localStorage.setItem('openchat.sidebarCollapsed', String(collapsed));
        } catch {
            // The toggle still works for this page.
        }
    });
    window.matchMedia('(min-width: 1040px)').addEventListener('change', event => {
        if (event.matches) closeSidebar();
    });
    els.openSidebar.addEventListener('click', openSidebar);
    els.closeSidebar.addEventListener('click', closeSidebar);
    els.sidebarOverlay.addEventListener('click', closeSidebar);
    
    // (Old artifacts panel listeners removed — now using Universal Preview Modal)

    // Global File Card Click Handler (opens 2nd screen preview for ANY file card in chat)
    document.addEventListener('click', (e) => {
        const card = e.target.closest('.file-card');
        if (!card) return;
        
        // Ignore clicks directly on the download button link
        if (e.target.closest('.download-btn')) return;
        
        const fileName = card.getAttribute('data-filename') || card.querySelector('.file-name')?.textContent?.trim();
        if (!fileName) return;

        const downloadAnchor = card.querySelector('a.download-btn') || card.querySelector('a[href]');
        const url = downloadAnchor ? downloadAnchor.getAttribute('href') : `/api/download/${fileName}`;
        const ftype = fileName.split('.').pop().toLowerCase();

        // Register into state map if missing
        if (!state.generatedFilesMap.has(url)) {
            state.generatedFilesMap.set(url, {
                name: fileName,
                url: url,
                fileType: ftype,
                rawContent: null,
                timestamp: Date.now()
            });
        }

        // Get rawContent from state if available
        const fileObj = state.generatedFilesMap.get(url);
        openFilePreview(url, ftype, fileName, fileObj?.rawContent);
    });

    // (Old artifact file switcher listeners removed — now using Universal Preview Modal)

    // New chat
    els.newChatBtn.addEventListener('click', () => {
        if (state.isStreaming) return toast('Stop the current response before switching chats');
        document.getElementById("threadTitle").textContent = "New conversation";
        conversationLoadNumber++;
        switchComposer(crypto.randomUUID(), true);
        state.generatedFilesMap.clear();
        els.messagesList.innerHTML = '';
        state.currentResponseEl = null;
        renderConversationsList();
        updateUIState();
        // Close preview modal if open
        closeFilePreview();
        closeSidebar();
        els.messageInput.focus();
    });

    // Plus menu
    if (els.plusMenuBtn) {
        els.plusMenuBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            if (!els.plusMenu) return;
            const open = els.plusMenu.classList.contains('open');
            if (open) {
                closePlusMenu();
            } else {
                openPlusMenu();
            }
        });
    }

    // Plus menu item clicks
    if (els.plusMenu) {
        els.plusMenu.addEventListener('click', (e) => {
            const btn = e.target.closest('.menu-item');
            if (!btn) return;
            
            const action = btn.dataset.action;
            const cmd = btn.dataset.cmd;
            const skill = btn.dataset.skill;
            
            if (skill) {
                e.stopPropagation();
                if (skill === 'create') {
                    if(typeof toast === 'function') toast('Skill creation mode enabled');
                } else if (skill === 'manage') {
                    if(typeof toast === 'function') toast('Skills manager active');
                } else {
                    const currentVal = els.messageInput.value.trim();
                    const prefix = `/${skill} `;
                    if (!currentVal.startsWith(prefix)) {
                        els.messageInput.value = prefix + currentVal;
                    }
                    els.messageInput.focus();
                    if(typeof autoResizeTextarea === 'function') autoResizeTextarea();
                    if(typeof toast === 'function') toast(`Skill active: ${skill}`);
                }
                closePlusMenu();
                return;
            }
            
            if (cmd) {
                prefixDraft(cmd);
                closePlusMenu();
            } else if (action === 'upload') {
                els.fileInput.click();
                closePlusMenu();
            }
        });
    }

    // Close plus menu on outside click
    document.addEventListener('click', (e) => {
        if (els.plusMenu && els.plusMenuBtn) {
            if (!els.plusMenu.contains(e.target) && e.target !== els.plusMenuBtn && !els.plusMenuBtn.contains(e.target)) {
                closePlusMenu();
            }
        }
    });

    // Suggestion chips
    document.querySelectorAll('.hero-chip, .hero-item').forEach(chip => {
        chip.addEventListener('click', () => {
            els.messageInput.value = chip.dataset.prompt;
            els.messageInput.focus();
            autoResizeTextarea();
        });
    });

    // Mode selector dropdown
    const modeMenu = document.getElementById('modeMenu');
    els.modeSelector.addEventListener('click', (e) => {
        e.stopPropagation();
        modeMenu.classList.toggle('open');
        els.modeSelector.setAttribute("aria-expanded",modeMenu.classList.contains("open"));
    });

    modeMenu.addEventListener('click', (e) => {
        const item = e.target.closest('.menu-item');
        if (!item) return;
        const mode = item.dataset.mode;
        Runtime.setMode(mode.charAt(0).toUpperCase() + mode.slice(1));
        modeMenu.classList.remove('open');
        els.modeSelector.setAttribute('aria-expanded','false');
        els.modeSelector.focus({preventScroll:true});
    });

    // Close mode menu on outside click
    document.addEventListener('click', (e) => {
        if (!modeMenu.contains(e.target) && e.target !== els.modeSelector && !els.modeSelector.contains(e.target)) {
            modeMenu.classList.remove('open');
        els.modeSelector.setAttribute('aria-expanded','false');
        }
    });


    // Keyboard shortcuts
    document.addEventListener('keydown', (e) => {
        if (e.ctrlKey && e.key === 'n') {
            e.preventDefault();
            els.newChatBtn.click();
        }
    });
}

function openPlusMenu() {
    els.plusMenu.classList.add('open');
    els.plusMenuBtn.setAttribute('aria-expanded','true');
    els.plusMenuBtn.classList.add('active');
    els.plusMenuBtn.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-x"/></svg>';
    }

function closePlusMenu() {
    els.plusMenu.classList.remove('open');
    els.plusMenuBtn.setAttribute('aria-expanded','false');
    els.plusMenuBtn.classList.remove('active');
    els.plusMenuBtn.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-plus"/></svg>';
}


function setSidebarCollapsed(collapsed) {
    document.body.classList.toggle('sidebar-collapsed', collapsed);
    const label = collapsed ? 'Expand sidebar' : 'Collapse sidebar';
    els.toggleSidebar.setAttribute('aria-expanded', String(!collapsed));
    els.toggleSidebar.setAttribute('aria-label', label);
    els.toggleSidebar.title = label;
}

function openSidebar() {
    els.sidebar.classList.add('open');
    els.sidebarOverlay.classList.add('active');
    els.openSidebar.setAttribute('aria-expanded','true');
    requestAnimationFrame(() => els.closeSidebar.focus());
}

function closeSidebar() {
    els.sidebar.classList.remove('open');
    els.sidebarOverlay.classList.remove('active');
    els.openSidebar.setAttribute('aria-expanded','false');
    if (window.innerWidth < 1040) els.openSidebar.focus();
}

// ─── Auto-Resize Textarea ────────────────────────────────────
function autoResizeTextarea() {
    FormattedText.check();
    els.messageInput.style.height = 'auto';
    els.messageInput.style.height = els.messageInput.scrollHeight + 'px';
    if (els.messageInput.value === '') {
        els.messageInput.style.height = 'auto';
    }
}


// ─── File Upload ─────────────────────────────────────────────
const pendingUploads = new Set();

function attachmentBlockReason() {
    if (pendingUploads.size) return 'Wait for attachments to finish processing or remove them.';
    if (document.querySelector('.file-tags [data-upload-error]')) return 'Remove failed attachments before sending.';
    if (document.querySelectorAll('.file-tags [data-attachment-id]').length > 8) return 'Choose up to eight attachments.';
    return '';
}

function updateAttachmentStatus() {
    if (state.isStreaming) return; // The same button stops an active response.
    const reason = attachmentBlockReason();
    els.sendBtn.disabled = Boolean(reason);
    els.sendBtn.title = reason || 'Send message';
}

function clearAttachments() {
    for (const controller of pendingUploads) controller.abort();
    pendingUploads.clear();
    document.querySelector('.file-tags')?.replaceChildren();
    updateAttachmentStatus();
}

async function handleFileUpload(e) {
    const files = Array.from(e.target.files);
    if (!files.length) return;
    els.fileInput.value = '';

    // Show attached file tags above input
    let container = document.querySelector('.file-tags');
    if (!container) {
        container = document.createElement('div');
        container.className = 'file-tags';
        container.style.cssText = 'display:flex; gap:8px; padding:0 8px 8px; flex-wrap:wrap;';
        document.getElementById("chips").append(container);
    }

    // Register the entire queue before the first await, including files not yet sent.
    const queue = files.map(file => {
        const controller = new AbortController();
        pendingUploads.add(controller);
        const tag = document.createElement('div');
        tag.style.cssText = 'display:flex; align-items:center; gap:6px; background:var(--bg-tertiary); padding:4px 10px; border-radius:12px; font-size:0.85rem; color:var(--text-secondary);';
        controller.signal.addEventListener('abort', () => tag.remove(), {once:true});
        const label = document.createElement('span');
        label.textContent = 'Processing ' + file.name + '…';
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'remove-file';
        remove.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-x"/></svg>';
        remove.setAttribute('aria-label', 'Remove ' + file.name);
        remove.onclick = () => {
            controller.abort();
            pendingUploads.delete(controller);
            tag.remove();
            updateAttachmentStatus();
        };
        tag.append(label, remove);
        container.appendChild(tag);
        return {file, tag, label, controller};
    });
    updateAttachmentStatus();

    for (const {file, tag, label, controller} of queue) {
        const {signal} = controller;
        if (signal.aborted) continue;
        const formData = new FormData();
        formData.append('file', file);
        try {
            const res = await fetch('/api/upload', {method: 'POST', body: formData, signal});
            const data = await res.json().catch(() => ({}));
            if (signal.aborted || !tag.isConnected) continue;
            if (!res.ok || !data.success || !(data.is_audio ? data.content : data.file_id)) {
                throw new Error(typeof data.detail === 'string' ? data.detail : 'Upload failed');
            }
            if (data.is_audio) {
                // Insert the complete transcript before re-enabling Send.
                els.messageInput.value = [els.messageInput.value, data.content].filter(Boolean).join(' ');
                tag.remove();
                autoResizeTextarea();
            } else {
                tag.dataset.attachmentId = data.file_id;
                label.textContent = file.name;
                if (data.notices?.length) toast(data.notices.join('. '));
            }
        } catch (err) {
            if (!signal.aborted) {
                tag.dataset.uploadError = 'true';
                label.textContent = file.name + ' · ' + (err.message || 'Upload failed');
            }
        } finally {
            pendingUploads.delete(controller);
            updateAttachmentStatus();
        }
    }
}

// ─── Conversations API ───────────────────────────────────────
function switchComposer(id, isNew = false) {
    if (id === state.conversationId) return;
    Team.close();
    Team.finish('stopped');
    Workspace.detach();
    TaskPanel.clear();
    Voice.stop();
    Dictation.cancel();
    Interface.remember();
    const previous = state.conversationId;
    // An unsent new chat has no sidebar row. Keep its draft under one temporary key.
    const previousKey = els.messagesList.childElementCount ? previous : 'new';
    if (previous && els.messageInput.value && (previousKey === 'new' || state.conversations[previous])) {
        state.drafts.set(previousKey, els.messageInput.value);
        if (FormattedText.active) state.formattedDrafts.add(previousKey);
        else state.formattedDrafts.delete(previousKey);
    }
    const key = isNew ? 'new' : id;
    els.messageInput.value = state.drafts.get(key) || '';
    state.drafts.delete(key);
    FormattedText.plain();
    if (state.formattedDrafts.delete(key) && els.messageInput.value) FormattedText.rich();
    clearAttachments();
    closeSlashMenu();
    autoResizeTextarea();
    state.conversationId = id;
    queueMicrotask(Interface.persist);
}

async function fetchConversations() {
    try {
        const res = await fetch('/api/conversations');
        const data = await res.json();
        Projects.refresh(data.library);
        state.conversations = {};
        data.conversations.forEach(c => {
            state.conversations[c.id] = c;
        });
        const current = state.conversations[state.conversationId];
        if (current) document.getElementById('threadTitle').textContent = current.title;
        renderConversationsList();
    } catch (e) {
        console.error('Failed to fetch conversations:', e);
    }
}

const sourcePreview = document.createElement('aside');
sourcePreview.className='citation-preview';
sourcePreview.hidden=true;
sourcePreview.setAttribute('role','tooltip');
sourcePreview.id='citation-preview';
document.body.append(sourcePreview);
function dismissCitation(){sourcePreview.hidden=true; sourcePreview.replaceChildren();}
document.addEventListener('scroll',dismissCitation,true);
window.addEventListener('resize',dismissCitation);
document.addEventListener('keydown',e=>{if(e.key==='Escape')dismissCitation();});
function evidenceText(node,text,terms) {
    let start=0;
    for(const hit of text.matchAll(/[\p{L}\p{N}]+/gu)){
        if(!terms.has(hit[0].toLowerCase()))continue;
        const mark=document.createElement('mark');
        mark.textContent=hit[0];
        node.append(text.slice(start,hit.index),mark);
        start=hit.index+hit[0].length;
    }
    node.append(text.slice(start));
}
function bindCitation(button,source,terms) {
    const show=()=>{
        const title=document.createElement('strong');
        title.textContent=source.title;
        const site=document.createElement('small');
        site.textContent=[source.url.hostname,source.published,source.read?'Page read':'Search snippet'].filter(Boolean).join(' · ');
        const text=document.createElement('p');
        const best=source.passages.map(value=>({value,score:(value.toLowerCase().match(/[\p{L}\p{N}]+/gu)||[]).filter(w=>terms.has(w)).length}))
            .sort((a,b)=>b.score-a.score)[0]?.value||'';
        const pos=[...best.matchAll(/[\p{L}\p{N}]+/gu)].find(h=>terms.has(h[0].toLowerCase()))?.index||0;
        const start=Math.max(0,pos-80);
        evidenceText(text,(start?'…':'')+best.slice(start,start+330)+(best.length>start+330?'…':''),terms);
        sourcePreview.replaceChildren(site,title,text);
        sourcePreview.hidden=false;
        const rect=button.getBoundingClientRect(), tip=sourcePreview.getBoundingClientRect();
        sourcePreview.style.left=Math.max(8,Math.min(innerWidth-tip.width-8,rect.left-28))+'px';
        sourcePreview.style.top=Math.max(8,rect.top>tip.height+16?rect.top-tip.height-8:
            Math.min(rect.bottom+8,innerHeight-tip.height-8))+'px';
    };
    button.setAttribute('aria-describedby',sourcePreview.id);
    button.onmouseenter=button.onfocus=show;
    button.onmouseleave=button.onblur=dismissCitation;
}

// Only links returned by the search tools. Never load icons or page images.
function showSearchSources(message, outputs, answer, references = new Map()) {
    const terms = new Set((answer.replace(/https?:\/\/\S+/g,'').toLowerCase().match(/[\p{L}\p{N}]+/gu)||[])
        .filter(w=>w.length>4 || /^\d+$/.test(w)).slice(0,60));
    const sources = new Map();
    function add(record, read) {
        const href = record?.url || record?.source_url || record?.href;
        if (typeof href !== 'string' || !/^https?:\/\//i.test(href) || /[\s\\]/.test(href)) return;
        let url;
        try { url = new URL(href); } catch { return; }
        if (url.username || url.password || url.origin === location.origin) return;
        url.hash = '';
        const saved = sources.get(url.href);
        const clean = (value, length) => typeof value === 'string' ?
            value.replace(/\s+/g, ' ').trim().slice(0, length) : '';
        const evidence=clean(read?(record.highly_relevant_excerpt || record.content):record.snippet,1200);
        if (saved?.read) {
            if (read && evidence && !saved.passages.includes(evidence) && saved.passages.length<8) saved.passages.push(evidence);
        } else if (!saved || read) {
            sources.set(url.href, {
                url, read, title: clean(record.title, 180).replace(/https?:\/\/\S+/gi, url.hostname) || url.hostname,
                published: /^\d{4}-\d\d-\d\d$/.test(record.published) ? record.published : '',
                passages:evidence?[evidence]:[],
            });
        }
        const id = record.source_id;
        if (typeof id === 'string' && /^S[\da-fA-F]{12}$/.test(id)) {
            const conflict = references.has(id) && references.get(id)?.url.href !== url.href;
            references.set(id, conflict ? null : sources.get(url.href));
        }
    }
    for (const result of outputs) {
        if (result.source_type === 'search_snippets' && Array.isArray(result.results)) {
            for (const item of result.results) add(item, false);
        } else if (result.source_type === 'untrusted_web_content') {
            if (Array.isArray(result.hybrid_retrieval_findings)) {
                for (const item of result.hybrid_retrieval_findings) add(item, true);
            } else if (result.content) add(result, true);
        }
    }
    const analyses = outputs.filter(o => o.checked_on && o.evidence_review);
    const prepared = Citations.prepare(answer,sources,references);
    if (answer) renderMarkdownSafely(message.querySelector('.msg-body'),prepared);
    if (!sources.size && !analyses.length) return answer ? {body:prepared} : undefined;
    const log = document.createElement('details');
    log.className = 'answer-sources';
    const {entries,cited,numbers} = Citations.arrange(message,sources,(cite,source) => {
        bindCitation(cite,source,terms);
        cite.onclick = event => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            dismissCitation();
            LinkPanel.visit(cite.href || source.url.href,cite);
        };
    });
    const body = Citations.forExport(prepared,numbers,sources);
    const summary = document.createElement('summary');
    summary.textContent = entries.length ? 'Sources · ' + entries.length : 'Research checks';
    if (cited && cited < entries.length) summary.textContent = 'Sources · '+cited+' cited · '+(entries.length-cited)+' more';
    log.append(summary);
    for (const result of analyses) {
        const checks = document.createElement('section');
        checks.className = 'research-checks';
        const title = document.createElement('strong');
        title.textContent = 'Checked ' + result.checked_on + ' · Read ' + result.sources_read + ' of ' +
            result.sources_selected + ' selected pages';
        checks.append(title);
        const row = (label, detail) => {
            const line = document.createElement('div');
            const value = document.createElement('span');
            value.textContent = detail;
            line.append(document.createTextNode(label), value);
            checks.append(line);
        };
        if (result.job_review) {
            const review = result.job_review;
            row('Matching openings', review.requested ? review.matched + ' of ' + review.requested + ' requested' : review.matched);
            for (const [reason, count] of Object.entries(review.excluded || {})) {
                row(reason[0].toUpperCase()+reason.slice(1), count + ' excluded');
            }
        } else {
            const review = result.evidence_review;
            for (const item of (review.coverage || []).slice(0,5)) {
                const sites = item.sites === 1 ? '1 site' : item.sites + ' sites';
                row(item.query, !item.sites ? 'No matching passage' : sites +
                    (review.stale?.includes(item.query) ? ' · Check dates' : ''));
            }
            for (const attempt of result.follow_ups || []) {
                if (attempt.query) row(attempt.query,attempt.reason);
            }
        }
        log.append(checks);
    }
    const notes = [...new Set(outputs.flatMap(o=>Array.isArray(o.evidence_review?.notes) ? o.evidence_review.notes : []))];
    for (const note of notes.slice(0,4)) {
        const warning = document.createElement('p');
        warning.textContent = note;
        log.append(warning);
    }
    for (const check of outputs.flatMap(o => o.evidence_review?.comparisons || []).slice(0,5)) {
        if (!Array.isArray(check.sources)) continue;
        const row = document.createElement('p');
        const summary = check.status==='disputed'?'Different figures':'Matching figures';
        row.textContent = summary + ' · ' + check.sources.map(s =>
            s.domain + ' ' + s.value + (s.published?' ('+s.published+')':'')).join(' / ');
        row.title = check.statement || '';
        log.append(row);
    }
    const report = document.createElement('button');
    report.className='source-report';
    report.textContent='Save research report';
    report.onclick=()=>{
        const escape = t=>String(t).replace(/[<>]/g,c=>c==='<'?'&lt;':'&gt;');
        const lines = entries.map((s,i)=>[(i+1)+'. ['+escape(s.title).replace(/[\[\]\\]/g,'\\$&')+'](<'+s.url.href+'>) — '+(s.read?'Page read':'Snippet only'),
            s.published, ...s.passages.map(value=>'   > '+escape(value))].filter(Boolean).join('  \n'));
        download('research-report.md', [body, ...notes, '## Sources',...lines].join('\n\n'), 'text/markdown');
    };
    log.append(report);
    for (const [index,source] of entries.entries()) {
        if (cited && (index === 0 || index === cited)) {
            const section = document.createElement('h4');
            section.textContent = index === 0 ? 'Cited in this answer' : 'Other search results';
            log.append(section);
        }
        const item = document.createElement('div');
        item.tabIndex = -1;
        const link = document.createElement('a');
        link.href = source.url.href;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        const number = document.createElement('span');
        number.className = 'source-number';
        number.textContent = String(index+1);
        link.append(number,source.title);
        const meta = document.createElement('div');
        meta.className = 'source-meta';
        meta.textContent = [source.url.hostname, source.published,
            source.read ? 'Page read' : 'Search snippet'].filter(Boolean).join(' · ');
        item.append(link, meta);
        for(const passage of source.passages){
            const excerpt = document.createElement('p');
            evidenceText(excerpt,passage,terms);
            item.append(excerpt);
        }
        log.append(item);
    }
    message.querySelector('.ai-actions').before(log);
    return {log,body};
}

// A failed or stopped turn can end in tool results with no assistant bubble.
function showUnfinishedResearch(outputs, lastTool, prompt) {
    if (!outputs.length) return;
    const el = document.createElement('div');
    el.className = 'msg msg-ai saved-research';
    el.innerHTML = '<div class="msg-body">Sources saved. The answer was interrupted.</div><div class="ai-actions"></div>';
    if (!showSearchSources(el, outputs, '')) return;
    if (lastTool?.role === 'tool' && lastTool.id) {
        const resume = document.createElement('button');
        resume.className = 'act continue-reply finish-research';
        resume.textContent = 'Finish from saved sources';
        resume.onclick = () => {
            if (state.isStreaming || Dictation.active) return;
            if (state.ws?.readyState !== WebSocket.OPEN) return toast('Reconnect to finish the answer.');
            startRun({type:'finish_research', message_id:lastTool.id});
        };
        el.querySelector('.ai-actions').append(resume);
    }
    if (prompt?.id) {
        const fresh = document.createElement('button');
        fresh.className = 'act continue-reply fresh-research';
        fresh.textContent = 'Run fresh research';
        fresh.title = 'Search again using the original request and rebuild the requested files';
        fresh.onclick = () => {
            if (state.isStreaming || Dictation.active) return;
            if (state.ws?.readyState !== WebSocket.OPEN) return toast('Reconnect to run research.');
            startRun({type:'regenerate', message_id:prompt.id});
        };
        el.querySelector('.ai-actions').append(fresh);
    }
    els.messagesList.append(el);
}

function showClarification(el, msg) {
    const options = msg.clarification?.options;
    if (!msg.id || !Array.isArray(options) || options.length < 2) return;
    const group = document.createElement('div');
    group.className = 'clarification-choices';
    group.setAttribute('role','group');
    group.setAttribute('aria-label','Answer the question');
    const reply = text => {
        if (!group.isConnected || state.isStreaming) return;
        if (state.ws?.readyState !== WebSocket.OPEN) return toast('Reconnect to send your answer.');
        if (els.messageInput.value.trim() || Workspace.snapshot || document.querySelector('.file-tags [data-attachment-id]'))
            return toast('Send or clear your draft first.');
        sendMessage(text,msg.id);
        if (state.isStreaming) group.remove();
    };
    options.forEach((option,i) => {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = option;
        if (i === 0) {
            const tag = document.createElement('span');
            tag.textContent = 'Suggested';
            button.append(tag);
        }
        button.onclick = () => reply(option);
        group.append(button);
    });
    const form = document.createElement('form');
    const field = document.createElement('input');
    field.type = 'text';
    field.placeholder = 'Or write your own answer';
    field.setAttribute('aria-label','Custom answer');
    field.maxLength = 2000;
    const submit = document.createElement('button');
    submit.type = 'submit';
    submit.textContent = 'Send';
    submit.disabled = true;
    field.oninput = () => { submit.disabled = !field.value.trim(); };
    form.onsubmit = event => {
        event.preventDefault();
        if (field.value.trim()) reply(field.value.trim());
    };
    form.append(field,submit);
    group.append(form);
    el.querySelector('.ai-actions').before(group);
}

function showPendingTask(last, prompt) {
    const el = document.createElement('div');
    el.className = 'msg msg-ai saved-research';
    el.innerHTML = '<div class="msg-body"></div><div class="ai-actions"><button class="act continue-reply resume-work">Resume task</button></div>';
    el.querySelector('.msg-body').textContent = prompt?.writing_progress
        ? 'Writing paused. ' + prompt.writing_progress + ' Resume to continue from the last saved section.'
        : last.role === 'user'
        ? 'The request was interrupted before a result was saved.'
        : 'This task was interrupted. Completed steps are saved.';
    el.querySelector('button').onclick = () => {
        if (state.isStreaming || Dictation.active) return;
        if (state.ws?.readyState !== WebSocket.OPEN) return toast('Reconnect to resume this task.');
        startRun({type:'resume_work', message_id:last.id});
        // The server includes the earlier steps in the resumed run.
        if (prompt?.activity?.steps?.length && el.previousElementSibling?.matches('.activity')) {
            el.previousElementSibling.remove();
        }
        el.remove();
    };
    els.messagesList.append(el);
}

let conversationLoadNumber = 0;
function restoreToolOutputs(outputs, published) {
    const visible = name => typeof name === 'string' &&
        (!published || published.includes(name));
    for (const data of outputs) {
        if (visible(data.preview_file) && data.preview_file) {
            handleFileGenerated(data.preview_file, null, 'html');
        }
        if (visible(data.file)) {
            const type = typeof data.file_type === 'string' ? data.file_type : null;
            handleFileGenerated(data.file, null, type);
        }
        if (Array.isArray(data.files)) {
            for (const name of data.files) {
                if (visible(name)) handleFileGenerated(name);
            }
        }
        if (typeof data.image_url === 'string' && data.image_url && (!data.file || visible(data.file))) handleImageGenerated(data.image_url, '');
    }
    outputs.length = 0;
}

async function loadConversation(id) {
    if (state.isStreaming) return toast('Stop the current response before switching chats');
    const loadNumber = ++conversationLoadNumber;
    setTimeout(() => updateUIState(), 50);
    try {
        const res = await fetch(`/api/conversations/${id}`);
        const data = await res.json();
        if (loadNumber !== conversationLoadNumber || state.isStreaming || !res.ok) return;
        const sameChat = id === state.conversationId;
        if (sameChat) Interface.remember();
        switchComposer(id);
        document.getElementById("threadTitle").textContent = state.conversations[id]?.title || "Conversation";
        state.generatedFilesMap.clear();

        els.messagesList.innerHTML = '';

        // A reply refreshes its own history. Keep the open editor and browser mounted.
        if (!sameChat) closeFilePreview();

        document.body.classList.toggle("chat-empty",!(data.messages || []).some(m=>m.role==="user" || m.role==="assistant"));
        if (data.messages) {
            let pendingTools = [];
            let hasActivity = false;
            let published = null;
            const legacyResults = new Map();
            const outputs = [];
            // A follow-up can quote an earlier source. Never share IDs between chats.
            const references = new Map();
            function flushOldSteps() {
                if (pendingTools.length) ActivityLog.legacy(pendingTools, legacyResults);
                pendingTools = [];
                legacyResults.clear();
            }
            state.currentResponseEl = null;
            data.messages.forEach((msg, idx) => {
                if (msg.role === 'user') {
                    // A stopped tool run may have exports but no final assistant text.
                    flushOldSteps();
                    showUnfinishedResearch(outputs);
                    restoreToolOutputs(outputs, published);
                    published = Array.isArray(msg.published_files) ? msg.published_files : null;
                    state.currentResponseEl = null;
                    const el = document.createElement('div');
                    el.className = 'msg msg-user';
                    el.dataset.messageIndex=idx;
                    if (msg.id) el.dataset.turnId = msg.id;
                    el.innerHTML = `
                        <div style="display: flex; flex-direction: column; align-items: flex-end; width: 100%;">
                            <div class="uwrap"><div class="bubble">${escapeHtml(msg.content)}</div></div>
                            <div class="user-message-actions" style="display: flex; gap: 8px; margin-top: 6px; opacity: 0; transition: opacity 0.2s;">
                                <button class="icon-btn edit-msg-btn" style="width: 28px; height: 28px;" title="Edit message">
                                    <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"></path></svg>
                                </button>
                                <button class="icon-btn copy-msg-btn" style="width: 28px; height: 28px;" title="Copy message">
                                    <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
                                </button>
                            </div>
                        </div>
                    `;
                    els.messagesList.appendChild(el);
                    FormattedText.render(el.querySelector('.bubble'), msg.content);
                    Workspace.badge(el, msg.artifact);
                    if (msg.team?.length) Team.restore(msg.team,el);
                    else if (msg.specialist) Team.restore([{name:msg.specialist}],el);
                    hasActivity = Boolean(msg.activity?.steps?.length);
                    if (hasActivity) ActivityLog.restore(msg.activity);
                    
                    const actionsDiv = el.querySelector('.user-message-actions');
                    el.onmouseenter = () => { actionsDiv.style.opacity = '0.6'; };
                    el.onmouseleave = () => { actionsDiv.style.opacity = '0'; };
                    
                    if (msg.id && msg.content.length<=500) {
                        const keep = document.createElement('button');
                        const current = state.conversationId;
                        keep.className='act keep-context';
                        const paint = () => {
                            keep.textContent=msg.keep?'Kept in context':'Keep in context';
                            keep.title='Retain this text in long chats. Attachments are excluded.';
                            keep.setAttribute('aria-pressed',String(!!msg.keep));
                        };
                        paint();
                        keep.onclick=async()=>{
                            if(state.isStreaming)return toast('Finish the current reply first.');
                            keep.disabled=true;
                            try{
                                const r=await fetch('/api/conversations/'+encodeURIComponent(current)+'/keep',{
                                    method:'POST',headers:{'Content-Type':'application/json'},
                                    body:JSON.stringify({message_id:msg.id,enabled:!msg.keep})});
                                if(!r.ok)throw new Error();
                                msg.keep=(await r.json()).enabled;
                                paint();
                            }catch{toast('Could not change the saved decision.');}
                            finally{keep.disabled=false;}
                        };
                        actionsDiv.prepend(keep);
                    }

                    // Copy message logic
                    const copyBtn = el.querySelector('.copy-msg-btn');
                    copyBtn.onclick = () => {
                        FormattedText.copy(el.querySelector('.bubble'), msg.content, 'Message copied');
                        const originalHtml = copyBtn.innerHTML;
                        copyBtn.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="20 6 9 17 4 12"></polyline></svg>`;
                        setTimeout(() => copyBtn.innerHTML = originalHtml, 2000);
                    };
                    
                    // Edit message logic
                    const editBtn = el.querySelector('.edit-msg-btn');
                    editBtn.onclick = () => {
                        const msgContentEl = el.querySelector('.bubble');
                        if (!msgContentEl) return;
                        const originalHtml = msgContentEl.innerHTML;
                        const originalMaxWidth = msgContentEl.style.maxWidth;
                        const originalMinWidth = msgContentEl.style.minWidth;
                        
                        actionsDiv.style.display = 'none';
                        
                        // Expand horizontally for editing but keep it reasonable
                        msgContentEl.style.maxWidth = '100%';
                        msgContentEl.style.minWidth = 'min(100%, 450px)';
                        
                        // Create inline edit UI
                        msgContentEl.innerHTML = `
                            <textarea class="edit-msg-textarea" style="width: 100%; min-height: 40px; background: transparent; color: white; border: none; padding: 0; font-family: inherit; font-size: 0.95rem; line-height: 1.6; resize: none; outline: none; overflow: hidden;" oninput="this.style.height = ''; this.style.height = this.scrollHeight + 'px'"></textarea>
                            <div style="display: flex; gap: 8px; margin-top: 12px; justify-content: flex-end; align-items: center;">
                                <button class="cancel-edit-btn" style="padding: 8px 16px; font-size: 0.95rem; background: transparent; color: white; border: none; cursor: pointer; font-weight: 500; opacity: 0.8;">Cancel</button>
                                <button class="save-edit-btn" style="padding: 8px 18px; font-size: 0.95rem; background: white; color: black; border: none; border-radius: 20px; cursor: pointer; font-weight: 500;">Save</button>
                            </div>
                        `;
                        
                        const textarea = msgContentEl.querySelector('.edit-msg-textarea');
                        textarea.value = msg.content;
                        textarea.addEventListener('paste', FormattedText.paste);
                        setTimeout(() => {
                            textarea.style.height = textarea.scrollHeight + 'px';
                            textarea.focus();
                            textarea.setSelectionRange(textarea.value.length, textarea.value.length);
                        }, 0);
                        
                        const restoreStyles = () => {
                            msgContentEl.style.maxWidth = originalMaxWidth;
                            msgContentEl.style.minWidth = originalMinWidth;
                            actionsDiv.style.display = 'flex';
                        };

                        msgContentEl.querySelector('.cancel-edit-btn').onclick = () => {
                            msgContentEl.innerHTML = originalHtml;
                            restoreStyles();
                        };
                        
                        msgContentEl.querySelector('.save-edit-btn').onclick = () => {
                            const newContent = textarea.value.trim();
                            if (newContent && newContent !== msg.content) {
                                if (state.ws && state.ws.readyState === WebSocket.OPEN) {
                                    if (state.isStreaming) return;
                                    startRun({
                                        message_id:msg.id,
                                        type: 'edit_message',
                                        conversation_id: state.conversationId,
                                        index: idx,
                                        content: newContent
                                    });
                                    FormattedText.render(msgContentEl, newContent);
                                    restoreStyles();
                                    // Enter streaming mode logic
                                    state.isStreaming = true;
                                    els.messageInput.disabled = true;
                                    els.sendBtn.classList.add('generating');
                                    
                                    // Remove all messages after this one in the DOM
                                    let nextSibling = el.nextElementSibling;
                                    while (nextSibling) {
                                        const toRemove = nextSibling;
                                        nextSibling = nextSibling.nextElementSibling;
                                        toRemove.remove();
                                    }
                                }
                            } else {
                                msgContentEl.innerHTML = originalHtml;
                            }
                        };
                    };
                } else if (msg.role === 'assistant' && msg.tool_calls) {
                    if (!hasActivity) pendingTools.push(...msg.tool_calls);
                } else if (msg.role === 'assistant' && msg.content) {
                    const el = document.createElement('div');
                    el.className = 'msg msg-ai';
                    el.dataset.messageIndex=idx;
                    el.innerHTML = `
                        <div class="toolstack"></div>
                        <div class="msg-body"></div>
                        <div class="ai-actions" style="display: flex; align-items: center; gap: 6px; margin-top: 8px;">
                            <button class="act copy-msg-btn" title="Copy text"><svg class="icon"><use href="#i-copy"/></svg></button>
                            <button class="act download-msg-btn" title="Download as .md"><svg class="icon"><use href="#i-down"/></svg></button>
                            <button class="act regen-msg-btn" title="Refresh response" data-index="${idx}"><svg class="icon"><use href="#i-refresh"/></svg></button>
                            ${msg.interrupted ? '<span class="ai-stats">Stopped</span>' : ''}
                            ${msg.interrupted && msg.id && idx === data.messages.length-1 ?
                                '<button type="button" class="act continue-reply">Continue reply</button>' : ''}
                        </div>
                    `;
                    flushOldSteps();
                    els.messagesList.appendChild(el);

                    const md = el.querySelector('.msg-body');
                    const note=document.createElement('button');
                    note.type='button';
                    note.className='act project-note';
                    note.title='Save to project notes';
                    note.setAttribute('aria-label',note.title);
                    note.innerHTML='<svg class="icon"><use href="#i-plus"/></svg>';
                    el.querySelector('.ai-actions').append(note);
                    note.onclick = () => {
                        const selection = window.getSelection();
                        const picked = selection?.rangeCount && md.contains(selection.getRangeAt(0).commonAncestorContainer)
                            ? selection.toString().trim() : '';
                        Projects.open(null,picked || answer);
                    };
                    const answer = showSearchSources(el, outputs, msg.content, references)?.body ?? msg.content;
                    if (idx === data.messages.length-1 && msg.clarification) showClarification(el,msg);
                    state.currentResponseEl = el;
                    if (Array.isArray(msg.delivered_files)) outputs.push({files: msg.delivered_files});
                    restoreToolOutputs(outputs, published);
                    state.currentResponseEl = null;
                    scanAndInjectFileCards(md, msg.content, published !== null);
                    if (msg.fold_reprint && md.querySelector('.file-card')) {
                        const details = document.createElement('details');
                        const summary = document.createElement('summary');
                        summary.textContent = 'Show previous reply';
                        details.className = 'previous-reply';
                        details.append(summary, md.querySelector('.md-content'));
                        md.append(details);
                    }
                    
                    // Copy logic
                    const copyBtn = el.querySelector('.copy-msg-btn');
                    if (copyBtn) {
                        copyBtn.onclick = () => FormattedText.copy(md.querySelector('.md-content'), answer, 'Answer copied');
                    }
                    
                    // Download logic
                    const downloadBtn = el.querySelector('.download-msg-btn');
                    if (downloadBtn) {
                        downloadBtn.onclick = () => {
                            if (typeof download === 'function') {
                                download(`answer-${Date.now().toString(36)}.md`, answer, 'text/markdown');
                                if (typeof toast === 'function') toast('Answer saved as .md');
                            }
                        };
                    }
                    
                    const read = document.createElement('button');
                    read.className='act read-aloud';
                    read.title='Read aloud on device';
                    read.setAttribute('aria-label',read.title);
                    read.innerHTML='<svg class="icon"><use href="#i-speaker"/></svg>';
                    read.onclick=()=>Voice.speak(answer);
                    Interface.actions(el,msg);
                    el.querySelector('.regen-msg-btn').after(read);
                    const resume = el.querySelector('.continue-reply');
                    if (resume) resume.onclick = () => {
                        if (state.isStreaming || Dictation.active) return;
                        startRun({type:'continue_reply', message_id:msg.id});
                    };

                    // Regenerate logic
                    const regenBtn = el.querySelector('.regen-msg-btn');
                    if (regenBtn) {
                        regenBtn.onclick = () => {
                            if (state.ws && state.ws.readyState === WebSocket.OPEN) {
                                if (state.isStreaming) return;
                                startRun({type:'regenerate', message_id:msg.id, index:idx});
                                // Show loading UI
                                els.messageInput.disabled = true;
                                els.sendBtn.classList.add('generating');
                            }
                        };
                    }
                    
                } else if (msg.role === 'tool' && msg.content) {
                    try {
                        const data = JSON.parse(msg.content);
                        if (data && typeof data === 'object') {
                            outputs.push(data);
                            if (!hasActivity && msg.tool_call_id) legacyResults.set(msg.tool_call_id, data);
                        }
                    } catch (e) {
                        // Not a JSON tool result or normal tool output
                    }
                }
            });
            flushOldSteps();
            const last = data.messages.at(-1);
            const prompt = data.messages.findLast(m => m.role === 'user');
            const resume = data.recoverable && (prompt?.multi_step || !outputs.some(o =>
                o.source_type && (o.results?.length || o.hybrid_retrieval_findings?.length || o.content)));
            showUnfinishedResearch(outputs, resume ? null : last, last?.role==='tool' ? prompt : null);
            if (resume) showPendingTask(last,prompt);
            restoreToolOutputs(outputs, published);
            state.currentResponseEl = null;
        }

        Interface.position(id);
        renderConversationsList();
    } catch (e) {
        console.error('Failed to load conversation:', e);
    }
}

let searchTimer,searchController,searchQuery='';
const messageMatches=new Map();
function searchMessages(){
    clearTimeout(searchTimer);
    searchController?.abort();
    const ctrl=searchController=new AbortController();
    messageMatches.clear();
    const field=document.getElementById('findChats');
    const q=searchQuery=field.value.trim().toLocaleLowerCase();
    renderConversationsList();
    if(q.length<2 || q.startsWith('/'))return;
    searchTimer=setTimeout(async()=>{
        const ids=Object.keys(state.conversations).filter(id=>Projects.visible(id));
        try{
            for(let i=0;i<ids.length;i+=100){
                const r=await fetch('/api/history-search',{method:'POST',signal:ctrl.signal,
                    headers:{'Content-Type':'application/json'},body:JSON.stringify({query:q,ids:ids.slice(i,i+100)})});
                if(!r.ok)throw Error();
                const data=await r.json();
                if(ctrl.signal.aborted || field.value.trim().toLocaleLowerCase()!==q)return;
                for(const match of data.matches)messageMatches.set(match.id,match);
                renderConversationsList();
            }
        }catch(e){if(!ctrl.signal.aborted)toast('Message search unavailable. Showing matching titles.');}
    },300);
}

function renderConversationsList() {
    els.conversationsList.innerHTML = '';
    const filter = document.getElementById('findChats').value.toLocaleLowerCase().trim();
    const sorted = Object.values(state.conversations)
        .filter(c => Projects.visible(c.id) && ((c.title || c.id).toLocaleLowerCase().includes(filter) || (filter===searchQuery && messageMatches.has(c.id))))
        .sort((a,b)=>Number(!!Projects.item(b.id).pinned)-Number(!!Projects.item(a.id).pinned) || b.updated_at-a.updated_at);

    if (filter && !sorted.length) els.conversationsList.textContent = 'No matching chats';
    sorted.forEach(c => {
        const el = document.createElement('div');
        el.tabIndex = 0;
        el.addEventListener('keydown', e => {if (e.target === el && ['Enter',' '].includes(e.key)) {e.preventDefault();el.click();}});
        el.className = `conversation-item${c.id === state.conversationId ? ' active' : ''}`;
        
        // Title container
        const titleEl = document.createElement('span');
        titleEl.className = 'conv-title';
        titleEl.textContent = c.title || c.id.slice(0, 12);
        const match=filter && filter===searchQuery && messageMatches.get(c.id);
        if(match){
            const snippet=document.createElement('small');
            snippet.className='search-excerpt';
            snippet.textContent=match.excerpt;
            titleEl.append(snippet);
        }
        
        // Action buttons
        const actionsEl = document.createElement('div');
        actionsEl.className = 'conv-actions';
        
        const renameBtn = document.createElement('button');
        renameBtn.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-edit"/></svg>';
        renameBtn.className = 'conv-btn';
        renameBtn.title = 'Rename';
        renameBtn.onclick = async (e) => {
            e.stopPropagation();
            const newTitle = prompt('Enter new title:', c.title);
            if (newTitle && newTitle.trim()) {
                try {
                    const res = await fetch(`/api/conversations/${c.id}`, {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ title: newTitle.trim() })
                    });
                    if (res.ok) {
                        c.title = newTitle.trim();
                        if (state.conversationId === c.id) {
                            document.getElementById('threadTitle').textContent = c.title;
                        }
                        renderConversationsList();
                    }
                } catch (err) {
                    console.error('Rename failed', err);
                }
            }
        };
        
        const deleteBtn = document.createElement('button');
        deleteBtn.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-trash"/></svg>';
        deleteBtn.className = 'conv-btn delete';
        deleteBtn.title = 'Delete';
        deleteBtn.onclick = async (e) => {
            e.stopPropagation();
            if (confirm(`Delete conversation "${c.title}"?`)) {
                try {
                    const res = await fetch(`/api/conversations/${c.id}`, { method: 'DELETE' });
                    if (res.ok) {
                        delete state.conversations[c.id];
                        try { localStorage.removeItem('openchat.bookmarks.' + c.id); } catch {}
                        state.drafts.delete(c.id);
                        state.formattedDrafts.delete(c.id);
                        if (state.conversationId === c.id) {
                            els.newChatBtn.click();
                        } else {
                            Interface.persist();
                            renderConversationsList();
                        }
                    }
                } catch (err) {
                    console.error('Delete failed', err);
                }
            }
        };
        
        const organize = document.createElement('button');
        organize.className='conv-btn';
        organize.title='Organize chat';
        organize.setAttribute('aria-label','Organize chat');
        organize.innerHTML='<svg class="icon" viewBox="0 0 24 24" fill="currentColor" stroke="none"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg>';
        organize.onclick=event=>{event.stopPropagation();Projects.open(c.id);};
        el.classList.toggle('pinned',!!Projects.item(c.id).pinned);
        actionsEl.appendChild(organize);
        actionsEl.appendChild(renameBtn);
        actionsEl.appendChild(deleteBtn);
        
        el.appendChild(titleEl);
        el.appendChild(actionsEl);
        
        el.addEventListener('click', async () => {
            await loadConversation(c.id);
            closeSidebar();
            if(match && state.conversationId===c.id && !state.isStreaming){
                const msg=els.messagesList.querySelector('[data-message-index="'+match.index+'"]');
                if(msg){
                    msg.scrollIntoView({block:'center'});
                    msg.classList.add('search-hit');
                    setTimeout(()=>msg.classList.remove('search-hit'),3000);
                }
            }
        });
        els.conversationsList.appendChild(el);
    });
}

// ─── Markdown & Math Rendering ───────────────────────────────
function renderMarkdownSafely(element, text) {
    if (!element) return;
    try {
        let processedText = text || '';
        processedText = processedText.replace(/<think>([\s\S]*?)<\/think>/g, '');
        processedText = processedText.replace(/<think>([\s\S]*)/g, '');
        
        let mdContainer = element.querySelector('.md-content');
        if (!mdContainer) {
            mdContainer = document.createElement('div');
            mdContainer.className = 'md-content';
            element.insertBefore(mdContainer, element.firstChild);
        }
        
        const fragment = cleanFormatting(marked.parse(processedText));
        decorateMarkdown(fragment, processedText);
        if (state.currentResponseEl?.contains(element)) {
            for (const link of fragment.querySelectorAll('a[href]')) {
                if (Citations.isAddress(link)) link.textContent = link.hostname.replace(/^www\./,'');
            }
        }
        mdContainer.replaceChildren(fragment);
        
        if (typeof renderMathInElement === 'function') {
            renderMathInElement(mdContainer, {
                delimiters: [
                    { left: '$$', right: '$$', display: true },
                    { left: '$', right: '$', display: false },
                    { left: '\\[', right: '\\]', display: true },
                    { left: '\\(', right: '\\)', display: false }
                ],
                trust: false,
                throwOnError: false
            });
        }
    } catch (e) {
        let mdContainer = element.querySelector('.md-content') || element;
        mdContainer.textContent = text;
    }
}

// ─── Utilities ───────────────────────────────────────────────
function scrollToBottom(force = false) {
    Interface.scroll(force === true);
}

function escapeHtml(str) {
    return String(str ?? '').replace(/&/g, '&amp;')
              .replace(/</g, '&lt;')
              .replace(/>/g, '&gt;')
              .replace(/"/g, '&quot;')
              .replace(/'/g, '&#039;');
}

window.copyCode = function(button) {
    const codeblock = button.closest('.codeblock');
    const code = codeblock.querySelector('code').innerText;
    navigator.clipboard.writeText(code).then(() => {
        const orig = button.innerHTML;
        button.innerHTML = `<span style="color:var(--acc2)">✓ Copied</span>`;
        setTimeout(() => button.innerHTML = orig, 2000);
    });
};

// ─── Boot ────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', init);

function toast(msg, type='info'){
  const t = document.createElement('div');
  t.className = 'toast toast-'+type;
  t.textContent = msg;
  const toasts = document.getElementById('toasts');
  if (toasts) toasts.appendChild(t);
  setTimeout(()=> {
    t.style.opacity = '0';
    t.style.transform = 'translateY(10px) scale(0.95)';
    setTimeout(()=>t.remove(), 300);
  }, 3000);
}

function copyText(text, successMsg='Copied to clipboard') {
  navigator.clipboard.writeText(text).then(() => {
    toast(successMsg);
  }).catch(err => {
    console.error('Copy failed', err);
    toast('Copy failed', 'error');
  });
}

function download(name, content, mime='text/plain') {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function scanAndInjectFileCards(containerEl, textContent, hasManifest = false) {
    if (!containerEl || !textContent || hasManifest) return;
    const fileRegex = /\b([\w\-\.]+\.(?:pdf|html|htm|pptx|ppt|docx|doc|xlsx|xls|png|jpg|jpeg|gif|webp|txt|csv|json|py|js|css|zip))\b/gi;
    let match;
    const foundFiles = new Set();
    while ((match = fileRegex.exec(textContent)) !== null) {
        const fname = match[1];
        if (!foundFiles.has(fname)) {
            foundFiles.add(fname);
            const existingCard = containerEl.querySelector(`.file-card[data-filename="${escapeHtml(fname)}"]`);
            if (!existingCard) {
                fetch(`/api/download/${fname}`, { method: 'HEAD' }).then(res => {
                    if (res.ok && containerEl.isConnected) {
                        const ext = fname.split('.').pop().toLowerCase();
                        handleFileGenerated(fname, `/api/download/${fname}`, ext, null, containerEl);
                    }
                }).catch(() => {});
            }
        }
    }
}


// ─── Slash Commands Logic ───
const SLASH_COMMANDS = [
    { name: 'generate_pdf', desc: 'Create a publication-grade PDF document', icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>' },
    { name: 'generate_doc', desc: 'Create a formatted Word document', icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/></svg>' },
    { name: 'generate_ppt', desc: 'Create a slide presentation', icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/></svg>' },
    { name: 'generate_excel', desc: 'Create a styled Excel workbook with formulas and charts', icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M3 15h18M10 9v12"/></svg>' },
    { name: 'generate_app', desc: 'Build a complete app project', icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>' },
    { name: 'generate_image', desc: 'Generate high-quality images', icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg>' },
    { name: 'web_search', aliases: ['search'], desc: 'Search and check the best matching pages', icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>' },
    { name: 'deep_search', aliases: ['deepsearch', 'research'], desc: 'Compare sources and read supporting passages', icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>' },
    { name: 'read_file', desc: 'Read contents of a file', icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/></svg>' },
    { name: 'run_code', desc: 'Execute python or bash code', icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>' }
];

let slashMenuState = {
    isOpen: false,
    query: '',
    selectedIndex: 0,
    filtered: []
};

const slashMenuEl = document.getElementById('slash-commands-menu');

function updateSlashMenu() {
    if (!slashMenuEl) return;
    if (!slashMenuState.isOpen || slashMenuState.filtered.length === 0) {
        slashMenuEl.classList.remove('visible');
        return;
    }
    
    slashMenuEl.innerHTML = '';
    slashMenuState.filtered.forEach((cmd, idx) => {
        const item = document.createElement('div');
        item.className = "slash-item" + (idx === slashMenuState.selectedIndex ? " active" : "");
        item.innerHTML = `
            <div class="slash-icon">${cmd.icon}</div>
            <div class="slash-details">
                <div class="slash-name">/${cmd.name}</div>
                <div class="slash-desc">${cmd.desc}</div>
            </div>
        `;
        
        item.onmousedown = (e) => {
            e.preventDefault();
            insertSlashCommand(cmd.name);
        };
        
        slashMenuEl.appendChild(item);
    });
    
    slashMenuEl.classList.add('visible');
    
    // Auto-scroll to selected
    const activeEl = slashMenuEl.querySelector('.active');
    if (activeEl) activeEl.scrollIntoView({ block: 'nearest' });
}

function insertSlashCommand(cmdName) {
    const text = els.messageInput.value;
    const cursorPos = els.messageInput.selectionStart;
    
    // Find where the '/' is before the cursor
    const textBeforeCursor = text.substring(0, cursorPos);
    const slashIdx = textBeforeCursor.lastIndexOf('/');
    
    if (slashIdx !== -1) {
        const newText = text.substring(0, slashIdx) + "/" + cmdName + " " + text.substring(cursorPos);
        els.messageInput.value = newText;
        
        // Move cursor after the inserted command
        const newPos = slashIdx + cmdName.length + 2; // +2 for '/' and space
        els.messageInput.selectionStart = newPos;
        els.messageInput.selectionEnd = newPos;
    }
    
    closeSlashMenu();
    els.messageInput.focus();
    autoResizeTextarea();
}

function closeSlashMenu() {
    slashMenuState.isOpen = false;
    updateSlashMenu();
}

els.messageInput.addEventListener('input', (e) => {
    const text = els.messageInput.value;
    const cursorPos = els.messageInput.selectionStart;
    
    // Check if we are typing a slash command
    const textBeforeCursor = text.substring(0, cursorPos);
    const lastWord = textBeforeCursor.split(/\s+/).pop();
    
    if (lastWord.startsWith('/')) {
        slashMenuState.isOpen = true;
        slashMenuState.query = lastWord.substring(1).toLowerCase();
        
        slashMenuState.filtered = SLASH_COMMANDS.filter(c => 
            c.name.toLowerCase().includes(slashMenuState.query) || c.aliases?.some(alias => alias.startsWith(slashMenuState.query))
        );
        slashMenuState.selectedIndex = 0;
        
        updateSlashMenu();
    } else {
        closeSlashMenu();
    }
});

els.messageInput.addEventListener('keydown', (e) => {
    if (!slashMenuState.isOpen || e.isComposing || e.shiftKey || !slashMenuState.filtered.length) return;
    
    if (e.key === 'ArrowDown') {
        e.preventDefault();
        slashMenuState.selectedIndex = (slashMenuState.selectedIndex + 1) % slashMenuState.filtered.length;
        updateSlashMenu();
    } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        slashMenuState.selectedIndex = (slashMenuState.selectedIndex - 1 + slashMenuState.filtered.length) % slashMenuState.filtered.length;
        updateSlashMenu();
    } else if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault();
        if (slashMenuState.filtered.length > 0) {
            insertSlashCommand(slashMenuState.filtered[slashMenuState.selectedIndex].name);
        }
    } else if (e.key === 'Escape') {
        closeSlashMenu();
    }
});
