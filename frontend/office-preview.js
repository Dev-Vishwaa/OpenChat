// Keep the Office file as the download target. The local printout is view-only.
function officePreview(body, data, signal) {
    if (!/^[0-9a-f]{32}$/.test(data.render_id) || !data.parts.length) {
        throw new Error('Invalid preview');
    }
    const slides = data.file_type === 'pptx';
    const workbook = data.file_type === 'xlsx';
    const unit = slides ? 'Slide' : 'Page';
    const viewer = document.createElement('div');
    viewer.className = 'office-viewer';
    viewer.innerHTML = `
        <div class="office-tools" role="group" aria-label="Preview controls">
          <button data-action="back" aria-label="Previous ${unit.toLowerCase()}" title="Previous ${unit.toLowerCase()}">‹</button>
          <label>${unit} <input inputmode="numeric" aria-label="${unit} number" value="1"> / <span class="office-count"></span></label>
          <button data-action="next" aria-label="Next ${unit.toLowerCase()}" title="Next ${unit.toLowerCase()}">›</button>
          <span class="office-spacer"></span>
          <button data-action="out" aria-label="Zoom out" title="Zoom out">−</button>
          <button data-action="fit" aria-label="Fit to width" title="Fit to width">100%</button>
          <button data-action="in" aria-label="Zoom in" title="Zoom in">+</button>
        </div>
        <div class="office-canvas" tabindex="0" aria-label="Rendered ${slides ? 'slides' : workbook ? 'worksheet' : 'document'}"></div>
        <div class="office-sheets" role="group" aria-label="Worksheets"></div>`;
    body.replaceChildren(viewer);
    const tools = viewer.querySelector('.office-tools');
    const sheetBar = viewer.querySelector('.office-sheets');
    sheetBar.hidden = !workbook;
    const canvas = viewer.querySelector('.office-canvas');
    const input = tools.querySelector('input');
    const control = name => tools.querySelector('[data-action="' + name + '"]');
    const counter = tools.querySelector('.office-count');
    let index = 0, current = 1, zoom = 100;
    let pageNodes = [];
    let observer;
    const address = n => '/api/office-preview/' + data.render_id + '/' + index + '/' + n;
    const part = () => data.parts[index];
    const update = () => {
        input.value = String(current);
        counter.textContent = String(part().pages);
        control('back').disabled = current <= 1;
        control('next').disabled = current >= part().pages;
        control('fit').textContent = zoom + '%';
        control('out').disabled = zoom <= 50;
        control('in').disabled = zoom >= 300;
    };
    function showPrintout() {
        observer?.disconnect();
        const frame = document.createElement('iframe');
        frame.title = workbook ? part().name : data.filename;
        frame.src = address(0) + '#view=FitH&navpanes=0';
        tools.hidden = true;
        canvas.classList.add('office-pdf');
        canvas.replaceChildren(frame);
    }
    function loadImage(node) {
        if (node.children.length || signal.aborted) return;
        const img = document.createElement('img');
        img.alt = unit + ' ' + node.dataset.number;
        img.draggable = false;
        img.onload = () => node.classList.add('loaded');
        img.onerror = () => {
            if (signal.aborted || !node.isConnected) return;
            // A browser PDF viewer is also available if the rasterizer fails.
            showPrintout();
        };
        img.src = address(node.dataset.number);
        node.append(img);
    }
    function showPart(i) {
        observer?.disconnect();
        index = i;
        current = 1;
        sheetBar.querySelectorAll('button').forEach((button,n) => button.setAttribute('aria-pressed',String(i === n)));
        if (!data.raster || part().pages > 500) return showPrintout();
        tools.hidden = false;
        canvas.classList.remove('office-pdf');
        canvas.replaceChildren();
        const stack = document.createElement('div');
        stack.className = 'office-stack';
        stack.style.width = zoom + '%';
        canvas.append(stack);
        observer = new IntersectionObserver(entries => {
            for (const {target, isIntersecting} of entries) {
                if (isIntersecting && target.isConnected) loadImage(target);
            }
        }, {root:canvas, rootMargin:'300px 0px'});
        pageNodes = Array.from({length:part().pages}, (_, n) => {
            const page = document.createElement('div');
            page.className = 'office-page';
            page.dataset.number = n+1;
            page.style.aspectRatio = String(part().ratios?.[n] || (slides ? 16/9 : 8.5/11));
            stack.append(page);
            observer.observe(page);
            return page;
        });
        canvas.scrollTo(0,0);
        const focus = part().focus;
        if (workbook && focus && pageNodes[0].clientWidth > 0) {
            stack.style.width = '100%';
            const fitted = pageNodes[0].clientWidth;
            zoom = Math.min(250, Math.max(100, Math.round(focus.width / fitted * 4) * 25));
            stack.style.width = zoom + '%';
            if (zoom > 100) {
                canvas.scrollLeft = Math.max(0, pageNodes[0].clientWidth * focus.left - 24);
                canvas.scrollTop = Math.max(0, pageNodes[0].clientHeight * focus.top - 35);
            }
        }
        loadImage(pageNodes[0]);
        update();
    }
    function navigate(n) {
        current = Math.min(Math.max(Math.trunc(Number(n)) || 1,1),part().pages);
        const target = pageNodes[current-1];
        if (!target?.isConnected) return;
        loadImage(target);
        canvas.scrollTop = target.offsetTop - pageNodes[0].offsetTop;
        update();
    }
    canvas.addEventListener('scroll', () => {
        if (tools.hidden || document.activeElement === input || !pageNodes.length) return;
        // At small zoom multiple complete pages can fit. Keep the requested page
        // selected while it is entirely visible.
        const top = canvas.scrollTop;
        const bottom = top + canvas.clientHeight;
        const node = pageNodes[current-1];
        if (node.offsetTop >= top && node.offsetTop + node.offsetHeight <= bottom + 1) return;
        const line = top + canvas.clientHeight * .32;
        let page = pageNodes.findIndex(el => el.offsetTop + el.offsetHeight >= line) + 1;
        if (bottom >= canvas.scrollHeight - 2) page = pageNodes.length;
        if (page && page !== current) { current = page; update(); }
    }, {passive:true});
    function scale(newZoom) {
        const node = pageNodes[current-1];
        const offset = (canvas.scrollTop - node.offsetTop) / node.offsetHeight;
        zoom = Math.min(300,Math.max(50,newZoom));
        node.parentElement.style.width = zoom + '%';
        canvas.scrollTop = node.offsetTop + node.offsetHeight * offset;
        if (zoom <= 100) {
            canvas.scrollLeft = 0;
            if (workbook) canvas.scrollTop = node.offsetTop - pageNodes[0].offsetTop;
        }
        update();
    }
    control('back').onclick = () => navigate(current-1);
    control('next').onclick = () => navigate(current+1);
    control('fit').onclick = () => scale(100);
    control('in').onclick = () => scale(zoom+25);
    control('out').onclick = () => scale(zoom-25);
    input.onchange = () => navigate(input.value);
    input.onfocus = () => input.select();
    input.onkeydown = e => {
        if (e.key === 'Enter') { navigate(input.value); input.blur(); }
    };
    canvas.addEventListener('keydown', e => {
        if (!tools.hidden && ['PageUp','PageDown'].includes(e.key)) {
            e.preventDefault();
            navigate(current + (e.key === 'PageUp' ? -1 : 1));
        }
    });
    if (workbook) {
        data.parts.forEach((item,i) => {
            const button = document.createElement('button');
            button.textContent = item.name;
            button.type = 'button';
            button.onclick = () => showPart(i);
            sheetBar.append(button);
        });
    }
    signal.addEventListener('abort', () => observer?.disconnect(), {once:true});
    showPart(0);
}
