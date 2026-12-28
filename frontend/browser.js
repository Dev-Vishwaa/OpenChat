// Websites run in a separate, disposable Brave session. This module has no chat payload.
const LinkPanel = (() => {
    const byId = id => document.getElementById(id);
    const panel = byId('previewModal'), toolbar = byId('browserToolbar');
    const surface = byId('browserSurface'), canvas = byId('browserViewport');
    const address = byId('browserAddress'), external = byId('browserExternal');
    const notice = byId('browserNotice'), toggle = byId('openBrowser');
    const back = byId('browserBack'), forward = byId('browserForward'), reload = byId('browserReload');
    const closeButton = byId('closeModalBtn'), grip = byId('previewSplitter');
    const ctx = canvas.getContext('2d', {alpha:false});
    const zoomOut = byId('browserZoomOut'), zoomIn = byId('browserZoomIn'), reset = byId('browserZoomReset');
    const levels = [50, 67, 75, 80, 90, 100, 110, 125, 150, 175, 200];
    const zoomKey = 'openchat.browserZoom';
    let zoom = 100, view, densityCheck;
    try {
        const saved = Number(localStorage.getItem(zoomKey));
        if (levels.includes(saved)) zoom = saved;
    } catch {}
    let socket, target, prior, resizing, moving, pointer, copyPending = false;

    function parse(value) {
        try {
            const url = new URL(value);
            const host = url.hostname.replace(/\.$/, '');
            if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password ||
                url.port || url.href.length > 4096 || !host.includes('.') ||
                /(?:^|\.)(localhost|local|internal)$/i.test(host) ||
                /^(?:0|10|127|169\.254|192\.168|172\.(?:1[6-9]|2\d|3[01]))\./.test(host)) return null;
            return url;
        } catch { return null; }
    }

    function href(value) {
        const raw = value.trim();
        if (raw.startsWith('//')) return parse('https:' + raw)?.href;
        if (/^https?:\/\//i.test(raw)) return parse(raw)?.href;
        if (/\.(?:pdf|docx?|pptx?|xlsx?|zip|md|html?|txt|svg|png|jpe?g|webp|gif|csv|js|py|css|json)(?:[?#]|$)/i.test(raw)) return null;
        if (/^(?:[\w-]+\.)+[a-z]{2,24}(?:[/?#]|$)/i.test(raw)) return parse('https://' + raw)?.href;
        return null;
    }

    // Marked already handles most URLs. Also recognize bare domains in prose,
    // without treating email, code, local paths or generated filenames as links.
    function linkify(fragment) {
        const walker = document.createTreeWalker(fragment, NodeFilter.SHOW_TEXT);
        const nodes = [];
        while (walker.nextNode()) {
            const node = walker.currentNode;
            if (node.data.includes('.') && !node.parentElement?.closest('a,pre,code')) nodes.push(node);
        }
        const domains = /(?<![\w.@/\\-])(?:[\w-]{1,63}\.)+(?:com|org|net|gov|edu|io|ai|dev|app|co|in|uk|de|fr|au|info|tech|cloud|example)(?![\w.-]*\.\w|\w)(?:[/?#][^\s<>"【】]*)?/gi;
        for (const node of nodes) {
            const parts = [];
            let start = 0;
            for (const hit of node.data.matchAll(domains)) {
                const value = hit[0].replace(/[.,;:!?)}\]]+$/, '');
                const url = href(value);
                if (!url) continue;
                const a = document.createElement('a');
                a.href = url;
                a.target = '_blank';
                a.rel = 'noopener noreferrer';
                a.textContent = value;
                parts.push(node.data.slice(start,hit.index), a);
                start = hit.index + value.length;
            }
            if (start) node.replaceWith(...parts, node.data.slice(start));
        }
    }

    function dimensions() {
        // Match Chromium's snapped physical edges, including fractional Windows scaling.
        const box = surface.getBoundingClientRect();
        const dpr = Math.min(4, Math.max(.5, window.devicePixelRatio || 1));
        const w = Math.round(box.right*dpr) - Math.round(box.left*dpr);
        const h = Math.round(box.bottom*dpr) - Math.round(box.top*dpr);
        const fit = Math.min(1, 3840/w, 2160/h);
        const scale = Math.max(.25, dpr*fit*zoom/100);
        return {width:Math.min(Math.floor(scale*7680), Math.max(120,Math.round(w*fit))),
                height:Math.min(Math.floor(scale*4320), Math.max(50,Math.round(h*fit))), scale};
    }
    function resizeView() {
        clearTimeout(resizing);
        if (toolbar.hidden || socket?.readyState !== WebSocket.OPEN) return;
        const next = dimensions();
        if (view && next.width === view.width && next.height === view.height && next.scale === view.scale) return;
        view = next;
        send('resize',view);
    }
    function updateZoom() {
        reset.textContent = zoom + '%';
        reset.setAttribute('aria-label', 'Website zoom ' + zoom + '%, reset to 100%');
        zoomOut.disabled = zoom === levels[0];
        zoomIn.disabled = zoom === levels[levels.length-1];
    }
    function changeZoom(step) {
        const next = step ? levels[levels.indexOf(zoom)+step] : 100;
        if (!next || next === zoom) return;
        zoom = next;
        updateZoom();
        try { localStorage.setItem(zoomKey, String(zoom)); } catch {}
        resizeView();
    }
    zoomOut.onclick = () => changeZoom(-1);
    zoomIn.onclick = () => changeZoom(1);
    reset.onclick = () => changeZoom(0);
    updateZoom();
    function send(action, fields={}) {
        if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({action,...fields}));
    }
    function message(text) {
        notice.textContent = text;
        notice.hidden = !text;
    }
    function disconnect() {
        clearTimeout(resizing);
        cancelAnimationFrame(moving);
        copyPending = false;
        pointer = null;
        const old = socket;
        socket = null;
        old?.close();
    }
    function setAddress(url) {
        if (!url) return;
        target = url.href;
        external.href = target;
        address.value = target;
        address.setCustomValidity('');
        reload.disabled = false;
    }
    function fail(text) {
        surface.classList.remove('busy');
        canvas.hidden = true;
        message(text);
    }
    function close() {
        if (toolbar.hidden) return;
        clearInterval(densityCheck);
        disconnect();
        toolbar.hidden = surface.hidden = canvas.hidden = true;
        canvas.width = canvas.height = 1;
        target = '';
        address.value = '';
        address.setCustomValidity('');
        external.removeAttribute('href');
        message('');
        surface.classList.remove('busy');
        toggle.setAttribute('aria-expanded','false');
        panel.classList.remove('browsing');
        panel.classList.toggle('open',prior.file);
        panel.setAttribute('aria-labelledby','previewModalName');
        grip.setAttribute('aria-label','Resize file preview');
        grip.setAttribute('aria-controls','previewModalBody chatPane');
        closeButton.onclick = prior.handler;
        closeButton.title = 'Close';
        if (prior.file) PreviewSplit.apply();
        (prior.trigger?.isConnected ? prior.trigger : toggle).focus({preventScroll:true});
        prior = null;
    }
    function open(trigger) {
        if (!toolbar.hidden) return;
        prior = {file:panel.classList.contains('open'), handler:closeButton.onclick, trigger};
        panel.classList.add('open','browsing');
        toolbar.hidden = surface.hidden = false;
        // A monitor switch can change only DPR, with no CSS resize event.
        let density = window.devicePixelRatio;
        densityCheck = setInterval(() => {
            if (density === window.devicePixelRatio) return;
            density = window.devicePixelRatio;
            queueResize();
        },750);
        panel.setAttribute('aria-labelledby','browserAddress');
        grip.setAttribute('aria-label','Resize browser');
        grip.setAttribute('aria-controls','browserSurface chatPane');
        closeButton.onclick = close;
        closeButton.title = prior.file ? 'Return to file' : 'Close browser';
        toggle.setAttribute('aria-expanded','true');
        back.disabled = forward.disabled = reload.disabled = true;
        PreviewSplit.apply();
        message('Enter a web address or click a link in chat.');
        address.focus();
    }

    async function draw(data, source) {
        const requested = view;
        const frame = await createImageBitmap(data);
        if (socket === source && requested === view && view) {
            // A resize capture may contain a few extra pixels from the last
            // fractional CSS unit. Crop those pixels instead of stretching text.
            const {width,height,scale} = view;
            const extra = Math.ceil(scale);
            if (frame.width < width || frame.width > width+extra ||
                frame.height < height || frame.height > height+extra) {
                frame.close();
                return;
            }
            if (width !== canvas.width || height !== canvas.height) {
                canvas.width = width;
                canvas.height = height;
            }
            ctx.drawImage(frame,0,0);
            canvas.hidden = false;
        }
        frame.close();
    }

    function connect() {
        disconnect();
        back.disabled = forward.disabled = true;
        const source = socket = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') +
                                             location.host + '/ws/browser');
        source.onopen = () => {
            if (socket !== source) return;
            view = dimensions();
            send('open',{url:target,...view});
        };
        // Keep only the newest waiting frame while decoding a high-density page.
        // Discarding every in-flight frame can freeze a continuously animating site.
        let decoding = false, pending;
        source.onmessage = async event => {
            if (source !== socket) return;
            if (event.data instanceof Blob) {
                pending = event.data;
                if (decoding) return;
                decoding = true;
                while (pending && source === socket) {
                    const frame = pending;
                    pending = null;
                    await draw(frame,source).catch(()=>{});
                }
                decoding = false;
                return;
            }
            const data = JSON.parse(event.data);
            if (data.error) return fail(data.error);
            if (data.url) setAddress(parse(data.url));
            if ('back' in data) {
                back.disabled = !data.back;
                forward.disabled = !data.forward;
            }
            if ('loading' in data) {
                surface.classList.toggle('busy',data.loading);
                if (!data.loading) message('');
            }
            if (copyPending && typeof data.selection === 'string') {
                copyPending = false;
                if (data.selection) navigator.clipboard.writeText(data.selection).catch(()=>toast('Copy unavailable.'));
            }
        };
        source.onclose = () => {
            if (socket !== source) return;
            socket = null;
            if (!notice.textContent || surface.classList.contains('busy')) fail('Session closed. Reload to reconnect.');
        };
    }
    function navigate(url) {
        setAddress(url);
        surface.classList.add('busy');
        message('Opening ' + url.hostname + '…');
        if (!socket || socket.readyState >= WebSocket.CLOSING) connect();
        else send('open',{url:target});
    }
    function visit(value, trigger) {
        const url = parse(value);
        if (!url) return toast('Use a public web address without credentials.', 'error');
        dismissCitation();
        open(trigger);
        navigate(url);
    }
    byId('thread').addEventListener('click', event => {
        const link = event.target.closest('a[href]');
        if (!link || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey ||
            event.shiftKey || event.altKey || link.hasAttribute('download') ||
            link.closest('.file-card') || link.origin === location.origin ||
            !['http:', 'https:'].includes(link.protocol)) return;
        event.preventDefault();
        visit(link.href,link);
    });
    toggle.onclick = () => toolbar.hidden ? open(toggle) : close();
    toolbar.onsubmit = event => {
        event.preventDefault();
        const raw = address.value.trim();
        const url = parse(/^[a-z][a-z0-9+.-]*:/i.test(raw) ? raw : 'https://' + raw);
        if (url) return navigate(url);
        address.setCustomValidity('Enter a public HTTP or HTTPS address.');
        address.reportValidity();
    };
    address.oninput = () => address.setCustomValidity('');
    address.onfocus = () => address.select();
    address.onblur = () => { if (target) address.value = target; };
    back.onclick = () => send('back');
    forward.onclick = () => send('forward');
    reload.onclick = () => {
        if (!target) return;
        message('');
        surface.classList.add('busy');
        if (socket?.readyState === WebSocket.OPEN) send('reload');
        else connect();
    };
    function queueResize() {
        if (toolbar.hidden) return;
        clearTimeout(resizing);
        resizing = setTimeout(resizeView,100);
    }
    new ResizeObserver(queueResize).observe(surface,{box:'device-pixel-content-box'});
    window.addEventListener('resize',queueResize);

    function point(e) {
        const box = canvas.getBoundingClientRect();
        // Brave maps host pixels to CSS pixels inside the scaled viewport.
        const map = (offset,pixels,size) => Math.floor(Math.max(0,Math.min(pixels-1,offset*pixels/size)));
        return {x:map(e.clientX-box.left,view.width,box.width),
                y:map(e.clientY-box.top,view.height,box.height)};
    }
    let lastClick = 0, count = 1;
    canvas.onpointerdown = e => {
        if (e.button !== 0) return;
        canvas.focus({preventScroll:true});
        canvas.setPointerCapture(e.pointerId);
        const now = performance.now();
        count = now-lastClick < 350 ? count%3+1 : 1;
        lastClick = now;
        pointer = {...point(e), touch:e.pointerType === 'touch'};
        if (!pointer.touch) send('down',{...point(e),count});
    };
    canvas.onpointermove = e => {
        const pos = point(e);
        if (pointer?.touch) {
            const dx = (pointer.x-pos.x)/view.scale, dy = (pointer.y-pos.y)/view.scale;
            if (pointer.scrolled || Math.abs(dx)+Math.abs(dy)>5) {
                pointer = {...pos,touch:true,scrolled:true};
                send('wheel',{...pos,dx,dy});
            }
            return;
        }
        cancelAnimationFrame(moving);
        moving = requestAnimationFrame(()=>send('move',pos));
    };
    canvas.onpointerup = canvas.onpointercancel = e => {
        if (!pointer) return;
        cancelAnimationFrame(moving);
        if (!pointer.touch || (!pointer.scrolled && e.type === 'pointerup')) {
            if (pointer.touch) send('down',{...point(e),count});
            send('up',{...point(e),count});
        }
        pointer = null;
    };
    canvas.addEventListener('wheel',e=>{
        e.preventDefault();
        if (e.ctrlKey || e.metaKey) {
            if (e.deltaY) changeZoom(e.deltaY < 0 ? 1 : -1);
            return;
        }
        const factor = ([1,16,canvas.clientHeight][e.deltaMode] || 1)*100/zoom;
        send('wheel',{...point(e),dx:e.deltaX*factor,dy:e.deltaY*factor});
    },{passive:false});
    canvas.onkeydown = e => {
        if (e.isComposing || e.altKey || e.key === 'Escape') return;
        if (e.ctrlKey || e.metaKey) {
            const key = e.key.toLowerCase();
            if (['+','=','-','0'].includes(key)) {
                e.preventDefault();
                e.stopPropagation();
                changeZoom(key === '0' ? 0 : key === '-' ? -1 : 1);
                return;
            }
            if (!['a','c','z'].includes(key)) return;
            if (key === 'c') {copyPending=true;send('copy');}
            else send('key',{key:'Control+'+key});
        } else if (e.key.length === 1) send('text',{text:e.key});
        else if (['Enter','Backspace','Delete','ArrowUp','ArrowDown','ArrowLeft','ArrowRight',
                  'Home','End','PageUp','PageDown','Tab'].includes(e.key)) {
            send('key',{key:e.key==='Tab' && e.shiftKey?'Shift+Tab':e.key});
        } else return;
        e.preventDefault();
        e.stopPropagation();
    };
    canvas.onpaste = e => {
        e.preventDefault();
        e.stopPropagation();
        send('text',{text:e.clipboardData.getData('text/plain').slice(0,8000)});
    };
    return {close,visit,href,linkify,get active(){return !toolbar.hidden;}};
})();
