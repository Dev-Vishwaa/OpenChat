// Tie model footnotes to the URLs returned for this turn. Retrieval order
// (especially across multiple searches) is not a citation identifier.
const Citations = (() => {
    const heading = /^ {0,3}(?:#{1,6}\s+)?(?:\*\*|__)?(?:sources|references|citations|works cited|bibliography):?(?:\*\*|__)?:?\s*$/i;
    const marker = /^(?:\[\^?([0-9⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3})\]|【([0-9⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3})】|(\d{1,3})[.)]\s)/;
    const key = label => Number(label.normalize('NFKC'));
    function lookup(href, sources) {
        try { return sources.get(new URL(href).href.split('#')[0]); }
        catch { return undefined; }
    }

    function proseLines(lines) {
        let fence = '';
        return lines.map(line => {
            const match = line.match(/^ {0,3}(\x60{3,}|~{3,})(.*)$/);
            if (!match) return !fence && !/^(?: {4}|\t)/.test(line);
            if (!fence) fence = match[1];
            else if (match[1].startsWith(fence) && !match[2].trim()) fence = '';
            return false;
        });
    }

    // The search tools use opaque IDs internally. Resolve them against actual
    // tool results, then let arrange() number them like every other citation.
    // While tokens are arriving there may be no source list or closing bracket yet.
    function sourceKeys(answer, sources, references) {
        const streaming = !sources;
        if (streaming) answer = answer.replace(/[【\[]S[\da-fA-F]{0,12}$/, '');
        if (!/S[\da-fA-F]{12}/.test(answer)) return answer;
        const lines = answer.split('\n');
        const plain = proseLines(lines);
        const pattern = /(\x60+).*?\1|https?:\/\/[^\s<>【】]+|【(S[\da-fA-F]{12})】|\[(S[\da-fA-F]{12})\]|\b(S[\da-fA-F]{12})\b/g;
        const resolved = new Set();
        const body = lines.map((line,i) => {
            if (!plain[i]) return line;
            let lastEnd = -1, lastURL;
            return line.replace(pattern, (raw,code,tag,square,bare,offset) => {
                const id = tag || square || bare;
                if (!id) return raw;
                if (streaming) return '';
                const source = references.get(id);
                // Leave unrelated serial numbers alone. Never guess a badge
                // for a missing or ambiguous source.
                if (!source) return bare && !references.has(id) ? raw : '';
                const href = source.url.href;
                const duplicate = (lastEnd === offset && lastURL === href) ||
                    line.endsWith('<'+href+'>',offset) || line.endsWith(']('+href+')',offset) ||
                    line.endsWith('](<'+href+'>)',offset) || line.endsWith('【'+href+'】',offset);
                lastEnd = offset + raw.length;
                lastURL = href;
                if (!sources.has(href)) sources.set(href,source);
                resolved.add(href);
                return duplicate ? '' : '<'+href+'>';
            });
        });
        if (!resolved.size) return body.join('\n');
        // Some replies repeat the very same citation as a URL in backticks.
        // Only unwrap an exact, single source URL, never a code example.
        for (let i=0; i<body.length; i++) {
            if (plain[i]) {
                body[i] = body[i].replace(/(\x60+)(.*?)\1/g, (raw, ticks, url) =>
                    resolved.has(url) ? '<'+url+'>' : raw);
            } else if (/^ {0,3}\x60{3}\s*$/.test(body[i]) && body[i+2] === body[i] &&
                       resolved.has(body[i+1].trim())) {
                body[i] = body[i].replace('\x60\x60\x60','<'+body[i+1].trim()+'>');
                body[i+1] = body[i+2] = '';
                i += 2;
            }
        }
        return body.join('\n');
    }

    // Remove a bibliography only when every entry can be accounted for.
    // Keep notes below the list, literal examples, and incomplete lists intact.
    function prepare(answer, sources, references = new Map()) {
        answer = sourceKeys(answer, sources, references);
        if (!sources.size || !/sources|references|citations|works cited|bibliography/i.test(answer)) return answer;
        const lines = answer.split('\n');
        const plain = proseLines(lines);
        const start = lines.findIndex((line,i) => plain[i] && heading.test(line));
        if (start < 0) return answer;
        const refs = new Map();
        let end = start;
        for (let i=start+1; i<lines.length; i++) {
            if (!lines[i].trim()) continue;
            if (!plain[i]) break;
            const row = lines[i].trim().replace(/^[-*+]\s+/, '');
            const label = row.match(marker);
            if (!label) break;
            const links = marked.Lexer.lexInline(row).filter(t => t.type === 'link');
            if (links.length !== 1) return answer;
            const source = lookup(links[0].href, sources);
            const id = key(label[1] || label[2] || label[3]);
            if (!source || !id) return answer;
            const href = new URL(links[0].href).href;
            if (refs.has(id) && refs.get(id) !== href) return answer;
            refs.set(id,href);
            end = i;
        }
        if (!refs.size) return answer;

        // Use ordinary Markdown links so copies and downloads retain their targets.
        // Skip code spans, escaped brackets, existing links and images.
        const inline = /(\x60+).*?\1|!?\[[^\]\n]*\]\([^\n]*?\)|<https?:\/\/[^>\n]+>|(?<![\\!])(?:\[\^?([0-9⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3})\]|【([0-9⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3})】)/g;
        const used = new Set();
        const body = lines.map((line,i) => {
            if (!plain[i] || (i >= start && i <= end)) return line;
            return line.replace(inline,(raw,code,a,b) => {
                if (!a && !b) return raw;
                const href = refs.get(key(a || b));
                if (!href) return raw;
                used.add(href);
                return '[' + key(a || b) + '](<' + href + '>)';
            });
        });
        if (used.size !== new Set(refs.values()).size) return answer;
        body.splice(start,end-start+1);
        return body.join('\n').trimEnd();
    }

    function forExport(body, numbers, sources) {
        if (!numbers.size) return body;
        const lines = body.split('\n');
        const plain = proseLines(lines);
        const link = /(\x60+).*?\1|(?<![\\!])\[\d{1,3}\]\((?:<(https?:\/\/[^>]+)>|(https?:\/\/[^\s)]+))\)|【(https?:\/\/[^\s】]+)】|(?<!\()<(https?:\/\/[^>]+)>/g;
        return lines.map((line,i) => !plain[i] ? line : line.replace(link,(raw,code,a,b,c,d) => {
            const href = a || b || c || d;
            const n = !code && numbers.get(lookup(href,sources));
            return n ? '[' + n + '](<' + href + '>)' : raw;
        })).join('\n');
    }

    function isAddress(link) {
        const label = link.textContent.trim();
        return /^(?:https?:\/\/|www\.)/i.test(label) ||
            label.split(/[/?#]/)[0] === link.hostname.replace(/^www\./,'');
    }

    // Strip punctuation belonging to the citation itself, e.g. 【https://…】.
    function unwrap(link) {
        const before = link.previousSibling, after = link.nextSibling;
        if (before?.nodeType !== Node.TEXT_NODE || after?.nodeType !== Node.TEXT_NODE) return;
        if ((before.data.endsWith('【') && after.data.startsWith('】')) ||
            (before.data.endsWith('[') && after.data.startsWith(']'))) {
            before.data = before.data.slice(0,-1);
            after.data = after.data.slice(1);
        }
    }

    // In a source column keep each short label beside its own badge, even
    // when the table is narrow. Preserve free-form cells and rich formatting.
    function groupLabels(message) {
        for (const cell of message.querySelectorAll('.md-content td:has(.source-ref)')) {
            const header = cell.closest('table').tHead?.rows[0]?.cells[cell.cellIndex];
            if (!/^(sources?|references?|citations?)$/i.test(header?.textContent.trim())) continue;
            const parts = [...cell.childNodes];
            if (parts.length % 2 || !parts.every((node,i) => i%2 ? node.matches?.('.source-ref') :
                node.nodeType === Node.TEXT_NODE && (i === 0 || /^\s*[,;·]\s*/.test(node.data)) &&
                node.data.trim().length <= 48)) continue;
            const rows = [];
            for (let i=0; i<parts.length; i+=2) {
                const row = document.createElement('span');
                row.className = 'source-label';
                row.append(parts[i+1], ' '+parts[i].data.replace(/^\s*[,;·]\s*/, '').trim());
                rows.push(row);
            }
            cell.replaceChildren(...rows);
        }
    }

    function arrange(message, sources, onPreview) {
        const numbers = new Map();
        for (const link of message.querySelectorAll('.md-content a[href]')) {
            let source = lookup(link.href,sources);
            // Marked HTML-escapes ampersands in autolinks before rendering.
            // Only undo the extra escaping when the exact URL was retrieved.
            if (!source && link.href.includes('&amp;')) {
                const href = link.href.replaceAll('&amp;', '&');
                source = lookup(href,sources);
                if (source) link.href = href;
            }
            if (!source) {
                if (isAddress(link)) link.textContent = link.hostname.replace(/^www\./,'');
                continue;
            }
            if (!numbers.has(source)) numbers.set(source,numbers.size+1);
            const n = numbers.get(source);
            // A meaningful link label is part of the sentence. A bare address
            // or numeric link becomes the control itself, with no second number.
            const compact = isAddress(link) || /^(?:\[?\^?\d{1,3}\]?|source|link|ref)$/i.test(link.textContent.trim().normalize('NFKC'));
            const cite = compact ? link : document.createElement('button');
            if (compact) {
                unwrap(link);
                cite.removeAttribute('title');
                cite.setAttribute('role','button');
                cite.onkeydown = e => {
                    if (e.key === ' ') { e.preventDefault(); cite.click(); }
                };
            } else link.after(cite);
            cite.className = 'source-ref';
            cite.textContent = String(n);
            cite.setAttribute('aria-label','Preview source '+n);
            onPreview(cite,source);
        }
        groupLabels(message);
        const others = [...sources.values()].filter(s=>!numbers.has(s)).sort((a,b)=>Number(b.read)-Number(a.read));
        return {entries:[...numbers.keys(), ...others], cited:numbers.size, numbers};
    }

    return {prepare, arrange, isAddress, forExport, streaming: text => sourceKeys(text)};
})();
