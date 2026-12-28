// Clipboard HTML never enters the document. Represent supported formatting as
// Markdown so edits, conversation history and the model all receive the same text.
const FormattedText = (() => {
    const input = document.getElementById('input');
    const editor = document.getElementById('formattedInput');
    const toggle = document.getElementById('editMarkdown');
    const tags = ['p','div','br','strong','b','em','i','u','s','del','sub','sup','a','blockquote',
        'h1','h2','h3','h4','h5','h6','ul','ol','li','pre','code','hr','table','thead','tbody','tr','th','td'];
    const meaningful = 'h1,h2,h3,h4,h5,h6,ul,ol,pre,code,table,a[href],strong,b,em,i,u,s,del,blockquote,sub,sup';
    let savedValue = '';
    let locked = false;
    function fence(text, length) {
        for (const run of text.matchAll(/`+/g)) length = Math.max(length, run[0].length + 1);
        return '`'.repeat(length);
    }

    function codeBlock(source) {
        const delim = fence(source, 3);
        return delim+'\n'+source.replace(/\r\n?/g, '\n').replace(/\n$/, '')+'\n'+delim;
    }

    function safe(html) {
        const fragment = DOMPurify.sanitize(html, {
            RETURN_DOM_FRAGMENT:true, ALLOWED_TAGS:tags, ALLOWED_ATTR:['href','start','colspan','rowspan'],
            ALLOW_DATA_ATTR:false, ALLOW_ARIA_ATTR:false, ALLOWED_URI_REGEXP:/^https?:\/\//i
        });
        for (const link of fragment.querySelectorAll('a[href]')) {
            link.rel = 'noopener noreferrer';
            link.target = '_blank';
        }
        return fragment;
    }

    function toMarkdown(root) {
        const inline = (raw, mark) => raw.trim() ? raw.replace(/^(\s*)([\s\S]*?)(\s*)$/, (_,a,b,c) => a+mark+b+mark+c) : raw;
        function children(node) {
            const parts = [];
            for (const child of node.childNodes) {
                let part = convert(child);
                if (!part) continue;
                // Adjacent blocks may both supply a paragraph break. Keep the
                // separator once without touching empty lines inside code.
                if (parts.at(-1)?.endsWith('\n\n') && part.startsWith('\n\n')) part = part.slice(2);
                if (part) parts.push(part);
            }
            return parts.join('');
        }
        function convert(node) {
            if (node.nodeType === 3) {
                // HTML source indentation between blocks isn't a Markdown code block.
                const text = node.data.replace(/\u00a0/g, ' ');
                if (/\n/.test(text) && !text.trim()) return '';
                return text.replace(/[ \t]*[\r\n]+[ \t]*/g, ' ');
            }
            if (node.nodeType !== 1) return '';
            const name = node.localName;
            if (['script','style','noscript','iframe','object','svg','template','form','button','input','img'].includes(name)
                || node.hidden || node.style?.display === 'none') return '';
            if (name === 'br') return '\n';
            if (name === 'hr') return '\n\n---\n\n';
            if (name === 'pre' || name === 'code') {
                const source = node.textContent;
                if (name === 'pre') return '\n\n'+codeBlock(source)+'\n\n';
                const delim = fence(source, 1);
                return delim+source+delim;
            }
            if (name === 'table') {
                const rows = Array.from(node.rows, r => Array.from(r.cells, cell =>
                    children(cell).trim().replace(/\n+/g,'<br>').replace(/\|/g,'\\|')));
                if (!rows.length) return '';
                const width = rows.reduce((n, row) => Math.max(n, row.length), 0);
                const format = row => '| '+Array.from({length:width}, (_,i) => row[i] || '').join(' | ')+' |';
                rows.splice(1,0,Array(width).fill('---'));
                return '\n\n'+rows.map(format).join('\n')+'\n\n';
            }
            if (name === 'ul' || name === 'ol') {
                let n = Number(node.getAttribute('start')) || 1;
                return '\n'+Array.from(node.children).filter(li => li.localName === 'li').map(li => {
                    const marker = name === 'ul' ? '- ' : (n++)+'. ';
                    return marker+children(li).trim().replace(/\n+/g, '\n'+' '.repeat(marker.length));
                }).join('\n')+'\n\n';
            }
            let text = children(node);
            if (name === 'a') {
                const url = node.getAttribute('href') || '';
                if (/^https?:\/\/[^\s<>]+$/i.test(url)) return '['+(text.trim() || url)+']('+url.replace(/\(/g,'%28').replace(/\)/g,'%29')+')';
            }
            if (/^h[1-6]$/.test(name)) return '\n\n'+'#'.repeat(+name[1])+' '+text.trim()+'\n\n';
            if (name === 'blockquote') return '\n\n> '+text.trim().replace(/\n/g,'\n> ')+'\n\n';
            if (name === 'sub' || name === 'sup') return '<'+name+'>'+text+'</'+name+'>';
            const style = node.style;
            if ((['b','strong'].includes(name) && !['normal','400'].includes(style?.fontWeight)) ||
                style?.fontWeight === 'bold' || Number(style?.fontWeight) >= 600) text = inline(text, '**');
            if (['i','em'].includes(name) || style?.fontStyle === 'italic') text = inline(text, '*');
            if (['s','strike','del'].includes(name) || style?.textDecorationLine.includes('line-through')) text = inline(text, '~~');
            if (name === 'u' || style?.textDecorationLine.includes('underline')) text = '<u>'+text+'</u>';
            if (name === 'p') return text.trim()+'\n\n';
            if (['div','section','article','header','footer'].includes(name)) return text+'\n';
            return text;
        }
        return children(root).replace(/\r/g, '').trim();
    }

    function fromClipboard(data) {
        const html = data.getData('text/html');
        if (!html || !window.DOMPurify || !window.marked || html.length > 2000000) return null;
        const template = document.createElement('template');
        template.innerHTML = html;
        const root = template.content;
        // A code editor's HTML may expand tabs into spaces or split tokens into spans.
        // Its plain-text flavor is the original source, including literal markup.
        const outer = root.children.length === 1 && root.firstElementChild;
        if (outer && outer.style?.whiteSpace === 'pre' && outer.style.fontFamily) {
            const source = data.getData('text/plain');
            if (source) return codeBlock(source);
        }
        if (!root.querySelector(meaningful+', [style*="font-weight"], [style*="font-style"], [style*="text-decoration"]')) return null;
        if (root.children.length === 1 && root.firstElementChild.matches('pre') &&
            !root.querySelector('code,span') && root.textContent === data.getData('text/plain')) return null;
        return toMarkdown(root) || null;
    }

    function parseMarkdown(value, renderer) {
        const options = {gfm:true, breaks:true, renderer};
        if (!value.includes('\t')) return marked.parse(value, options);
        // Marked expands leading tabs even inside fenced code. Protect only those
        // tabs so list indentation and normal Markdown parsing still work.
        let token = '\uE001';
        if (value.includes(token)) token += crypto.randomUUID() + '\uE002';
        let fence = '';
        const lines = value.split('\n').map(line => {
            const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
            if (!fence) {
                if (marker) fence = marker[1];
                return line;
            }
            if (marker && marker[1].startsWith(fence) && !marker[2].trim()) fence = '';
            return line.replaceAll('\t', token);
        });
        return marked.parse(lines.join('\n'), options).replaceAll(token, '\t');
    }

    function render(target, value) {
        // User prompts may contain literal source code. Suppress raw HTML and all media.
        try {
            const renderer = new marked.Renderer();
            // Escape raw markup only. Escaping the Markdown before parsing changes
            // literal source inside code fences and inline code.
            renderer.html = raw => /^<\/?(?:u|sup|sub|br)\s*\/?>$/i.test(raw.trim()) ?
                raw : raw.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
            renderer.image = (url, title, alt) => alt ? escapeHtml(alt) : '';
              if (target.classList.contains('bubble')) {
                  renderer.link = (href, title, text) => {
                      const url = LinkPanel.href(href);
                      return url ? '<a href="' + escapeHtml(url) + '">' + text + '</a>' : text;
                  };
              }
            const fragment = safe(parseMarkdown(value, renderer));
              if (target.classList.contains('bubble')) LinkPanel.linkify(fragment);
            if (!fragment.querySelector(meaningful+',hr')) target.textContent = value;
            else target.replaceChildren(fragment);
        } catch { target.textContent = value; }
    }

    function plain(focus = false) {
        editor.hidden = toggle.hidden = true;
        editor.replaceChildren();
        input.hidden = false;
        savedValue = '';
        if (focus) {
            input.focus();
            autoResizeTextarea();
        }
    }
    function rich() {
        render(editor, input.value);
        input.hidden = true;
        editor.hidden = toggle.hidden = false;
        savedValue = input.value;
        editor.focus();
        const r = document.createRange();
        r.selectNodeContents(editor);
        r.collapse(false);
        getSelection().removeAllRanges();
        getSelection().addRange(r);
        editor.scrollTop = editor.scrollHeight;
    }
    function sync() {
        input.value = savedValue = toMarkdown(editor);
        if (!editor.textContent && !editor.querySelector('table')) plain(true);
    }
    function selection() {
        if (editor.hidden) return [input.selectionStart, input.selectionEnd];
        const sel = getSelection();
        if (sel.rangeCount && editor.contains(sel.anchorNode)) return sel.getRangeAt(0).cloneRange();
        return null;
    }
    function insertSpeech(text, position) {
        if (!editor.hidden) {
            editor.focus();
            const r = position instanceof Range ? position : document.createRange();
            if (!position) { r.selectNodeContents(editor); r.collapse(false); }
            r.deleteContents();
            const node = document.createTextNode(' '+text+' ');
            r.insertNode(node);
            r.setStartAfter(node);
            r.collapse(true);
            getSelection().removeAllRanges();
            getSelection().addRange(r);
            sync();
        } else {
            const [start, end] = Array.isArray(position) ? position : [input.value.length, input.value.length];
            const left = /\S$/.test(input.value.slice(0,start)) ? ' ' : '';
            const right = /^\S/.test(input.value.slice(end)) ? ' ' : '';
            input.setRangeText(left+text+right, start, end, 'end');
            input.dispatchEvent(new Event('input', {bubbles:true}));
            input.focus();
        }
    }
    function paste(e) {
        if (!e.clipboardData || locked) return;
        let md;
        try { md = fromClipboard(e.clipboardData); } catch { md = null; }
        if (e.currentTarget === editor) {
            e.preventDefault();
            if (md) {
                const block = document.createElement('div');
                render(block, md);
                document.execCommand('insertHTML', false, block.innerHTML);
            } else document.execCommand('insertText', false, e.clipboardData.getData('text/plain'));
            sync();
        } else if (md) {
            e.preventDefault();
            const target = e.currentTarget;
            const block = /\n/.test(md) || /^(?:#{1,6}|>|[-+*]|\d+\.)\s/.test(md);
            const before = block && /\S[ \t]*$/.test(target.value.slice(0,target.selectionStart)) ? '\n\n' : '';
            const after = block && /^[ \t]*\S/.test(target.value.slice(target.selectionEnd)) ? '\n\n' : '';
            target.setRangeText(before+md+after, target.selectionStart, target.selectionEnd, 'end');
            target.dispatchEvent(new Event('input',{bubbles:true}));
            if (target === input) { closeSlashMenu(); rich(); }
        }
    }
    input.addEventListener('paste', paste);
    editor.addEventListener('paste', paste);
    editor.addEventListener('drop', event => event.preventDefault());
    editor.addEventListener('input', sync);
    editor.addEventListener('keydown', e => {
        if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendMessage(); }
    });
    toggle.onclick = () => plain(true);

    async function copy(container, fallback, message) {
        try {
            if (!window.ClipboardItem || !navigator.clipboard.write || !container) throw new Error();
            const clone = container.cloneNode(true);
            for (const label of clone.querySelectorAll('.source-label + .source-label')) label.before(document.createElement('br'));
            for (const ref of clone.querySelectorAll('a.source-ref')) ref.textContent = '['+ref.textContent+']';
            clone.querySelectorAll('.cb-head,button,svg,script,style,.file-card,.katex-mathml').forEach(n => n.remove());
            const html = document.createElement('div');
            html.append(safe(clone.innerHTML));
            html.querySelectorAll('td,th').forEach(cell => cell.style.cssText='border:1px solid #aaa;padding:5px 8px');
            html.querySelectorAll('table').forEach(t => t.style.borderCollapse='collapse');
            html.querySelectorAll('pre').forEach(pre => pre.style.whiteSpace='pre-wrap');
            await navigator.clipboard.write([new ClipboardItem({
                'text/html':new Blob([html.innerHTML],{type:'text/html'}),
                'text/plain':new Blob([fallback],{type:'text/plain'})
            })]);
            toast(message);
        } catch { copyText(fallback, message); }
    }
    return {render, copy, paste, selection, insertSpeech, plain, rich,
        get active() { return !editor.hidden; },
        lock(value) { locked = value; toggle.disabled = value; editor.contentEditable = String(!value); },
        check() { if (!editor.hidden && input.value !== savedValue) plain(); }};
})();
