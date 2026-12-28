import asyncio
import io
import os
import re
from statistics import median
from playwright.async_api import async_playwright
from pypdf import PdfReader
from .code_executor import store_artifact
from .pdf_design import prepare
from .print_quality import balance, inspect_print


def inspect_pdf(data):
    """Reopen every page. Empty margin counters do not count as content."""
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        raise ValueError("The renderer returned an incomplete PDF.")
    reader = PdfReader(io.BytesIO(data))
    if not reader.pages:
        raise ValueError("The PDF has no pages.")
    lengths = []
    for page in reader.pages:
        text = re.sub(r"\s*\d+\s*/\s*\d+\s*$", "", page.extract_text()).strip()
        if not text:
            stream = page.get_contents()
            # Keep genuine image-only or vector pages.
            if not stream or not any(op in {b"Do", b"f", b"f*", b"S", b"sh"} for _, op in stream.operations):
                raise ValueError("An empty page was found. Remove manual page breaks and retry.")
        lengths.append(len(text))
    return lengths


def book_balance(lengths):
    # Cover and contents are deliberately different. Score the weakest body
    # page so a lonely paragraph in the middle also triggers another print.
    body = lengths[2:]
    if len(body)<2:
        return 1
    typical = max(1,median(body))
    return min(1,min(body)/typical)


async def _render(html_content, theme, orientation, websocket, *, prepared=None):
    async def progress(stage, style=None):
        if websocket is not None:
            await websocket.send_json({"type": "pdf_progress", "stage": stage, "style": style})

    await progress("Formatting PDF")
    document, selected = prepared or await asyncio.to_thread(prepare, html_content, theme, orientation)
    await progress("Applying print layout", selected)
    origin = "https://openchat-render.invalid/"
    policy = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'"
    async with async_playwright() as engine:
        browser = await engine.chromium.launch(
            executable_path=os.getenv("OPENCHAT_CHROMIUM") or None
        )
        try:
            context = await browser.new_context(
                java_script_enabled=False, offline=True, service_workers="block"
            )
            page = await context.new_page()

            async def local_document(route):
                if (
                    route.request.url == origin
                    and route.request.frame == page.main_frame
                    and route.request.is_navigation_request()
                ):
                    await route.fulfill(
                        body=document,
                        content_type="text/html; charset=utf-8",
                        headers={"Content-Security-Policy": policy},
                    )
                else:
                    await route.abort()

            await context.route("**/*", local_document)
            await progress("Rendering PDF pages")
            await page.goto(origin, wait_until="load", timeout=15000)
            await page.emulate_media(media="print")
            # Measure the content box at the same width as the A4 printout.
            if selected != "custom":
                landscape = "size: A4 landscape" in document
                await page.set_viewport_size({"width":round(((297 if landscape else 210)-36)*96/25.4),
                                              "height":round(((210 if landscape else 297)-37)*96/25.4)})
            # Evaluate only this fixed inspection script. Page scripts stay disabled.
            check_layout = """async () => {
                await document.fonts.ready;
                if ([...document.images].some(img => !img.complete || !img.naturalWidth))
                    return 'One or more images could not be decoded.';
                if (!document.body.innerText.trim() && !document.querySelector('img, svg'))
                    return 'The print layout has no visible content.';
                const clipped = Array.from(document.querySelectorAll('body, body *')).some(el => {
                    if (!el.clientWidth || !el.clientHeight || !el.innerText?.trim()) return false;
                    const style = getComputedStyle(el);
                    return (['hidden','clip','scroll','auto'].includes(style.overflowY) &&
                            el.scrollHeight > el.clientHeight + 2) ||
                           (['hidden','clip','scroll','auto'].includes(style.overflowX) &&
                            el.scrollWidth > el.clientWidth + 2);
                });
                // Decorative art can intentionally bleed into the page margin.
                // Only reflow horizontal overflow when text actually crosses it.
                const width = document.documentElement.clientWidth;
                let wide = false;
                if (document.body.scrollWidth > width + 3) {
                    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
                    const range = document.createRange();
                    while (walker.nextNode()) {
                        const node = walker.currentNode;
                        if (!node.nodeValue.trim() || node.parentElement.closest('svg, style')) continue;
                        range.selectNodeContents(node);
                        const box = range.getBoundingClientRect();
                        if (box.right > width + 3 || box.left < -3) { wide = true; break; }
                    }
                }
                return clipped || wide ? 'The print layout clips text. Use automatic layout or remove fixed dimensions.' : '';
            }"""

            async def print_checked():
                problems = await page.evaluate(check_layout)
                if problems:
                    raise ValueError(problems)
                data = await page.pdf(format="A4", print_background=True, prefer_css_page_size=True,
                                      tagged=True, outline=True)
                await progress("Checking PDF pages")
                lengths = await asyncio.to_thread(inspect_pdf, data)
                review = await asyncio.to_thread(inspect_print, data, "pdf", len(lengths))
                if review.issues:
                    raise ValueError("PDF print check: " + "; ".join(review.issues[:3]))
                return data, lengths

            try:
                data, lengths = await print_checked()
            except ValueError as exc:
                if selected == "custom" or not str(exc).startswith(("PDF print check:", "The print layout clips", "An empty page")):
                    raise
                await progress("Reflowing PDF content")
                await page.evaluate("document.body.classList.add('reflow')")
                data, lengths = await print_checked()
            if selected != "custom" and await page.locator("body.bound-volume").count() and book_balance(lengths)<.52:
                await progress("Balancing chapter pages")
                for variant in ("finish-chapter","reading","relaxed","compact"):
                    await page.evaluate("""variant => {
                        document.body.classList.remove('compact','relaxed','finish-chapter','reading');
                        document.body.classList.add(variant);
                    }""",variant)
                    try:
                        candidate, counts = await print_checked()
                    except ValueError:
                        continue
                    if sum(counts)>=sum(lengths)*.98 and book_balance(counts)>book_balance(lengths)+.05:
                        data,lengths = candidate,counts
                    if book_balance(lengths)>.65:
                        break
            elif selected != "custom" and len(lengths) > 1 and lengths[-1] < max(550, max(lengths) * .45):
                await progress("Balancing page breaks")
                await page.evaluate("document.body.classList.add('compact')")
                try:
                    compact, counts = await print_checked()
                except ValueError:
                    pass  # The first layout passed. Never trade it for a broken optional variant.
                else:
                    improved = (len(counts) < len(lengths) or
                                (len(counts)==len(lengths) and balance(counts)>balance(lengths)+.12))
                    if improved and sum(counts) >= sum(lengths) * .99:
                        data, lengths = compact, counts
            return data, len(lengths)
        finally:
            await browser.close()


async def render(html_content):
    data, _ = await _render(html_content, "auto", "auto", None)
    return data


async def execute(html_content="", filename="document", theme="auto", orientation="auto", websocket=None,
                  _art=None, _pending=1, **kwargs):
    try:
        args = html_content, theme, orientation
        if _art:
            base = await asyncio.to_thread(prepare, *args, art=_art)
            if await _art.fill(websocket, _pending):
                try:
                    illustrated = await asyncio.to_thread(prepare, *args, art=_art)
                    data, pages = await asyncio.wait_for(_render(*args, websocket, prepared=illustrated), 45)
                except (ValueError, TimeoutError):
                    _art.picture = None
                    _art.interior.clear()
            if not (_art.picture or _art.interior):
                data, pages = await asyncio.wait_for(_render(*args, websocket, prepared=base), 45)
        else:
            data, pages = await asyncio.wait_for(_render(*args, websocket), 45)
        filename = re.sub(r"\.pdf$", "", filename.strip(), flags=re.I) or "document"
        saved = store_artifact(filename + ".pdf", data)
        return {"file": saved, "file_type": "pdf", "pages": pages, **(_art.report() if _art else {}),
                "message": "PDF generated and checked. It will be attached automatically. Do not generate it again."}
    except Exception as exc:
        return {"error": str(exc) or "PDF rendering timed out"}
