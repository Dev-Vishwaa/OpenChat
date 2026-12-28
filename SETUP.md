# Start OpenChat locally

Use 64-bit Python 3.12. On Windows run setup.bat, then start.bat. On Linux run ./setup.sh, then ./start.sh. Setup creates a project virtual environment and installs the declared packages and Chromium. On a minimal Linux installation, Playwright may also ask for system browser libraries.

Copy backend/.env.example to backend/.env and set NEMOTRON_API_KEY to enable live chat. For a temporary key, open the sliders button in the top right and select **Add a temporary key**. It is available to all paired browsers until the local server stops. **Check server** reads local configuration without calling NVIDIA or validating credentials with the provider.

After updating the code, stop the previous OpenChat server before using the start file. Otherwise the launcher reopens the existing process. Mode, temperature and display preferences are saved in this browser. Switching modes resets temperature to the mode default. Generation changes apply to the next request.

Tool activity appears above replies when tools are used. Click the summary to expand it. The local conversation stores step summaries, elapsed times, search queries, counts and output names. Turning off **Show tool activity** hides those summaries. Older conversations show available tool records without invented timings.

## Reading and navigation

Use Settings to change text size, chat width, spacing and accent. Ctrl+K opens search for chats, commands and files. Select text in a message to prepare a follow-up, or use **Branch into new chat** on a saved reply to copy the chat up to that point. Click the elapsed time under a reply for usage details when available.

The tab remembers unsent text and reading position across a reload. Attachments must be reselected. Scrolling up pauses automatic scrolling during a reply. Scroll back to the bottom to resume.

## Voice chat

Dictation puts text in the composer for review. Settings offers a list of installed Windows recognizers and an automatic punctuation switch. The speaker beside a reply reads it aloud using an on-device browser voice. Hands-free chat, started explicitly from settings, sends transcripts to the configured chat model after a pause, reads the reply and listens again. Audio stays local. Interrupt stops playback and listens again. Escape or End voice chat ends the session. Device language packs and a local playback voice must be installed. Separately uploaded audio files follow the existing attachment processing path.

## Projects and personal memory

Open the folder button in the sidebar to create a project or choose Personal memory. Project notes and instructions apply to assigned chats. Personal notes apply across chats. Both stay local unless you enable Include in AI requests, which includes that context in requests to NVIDIA. Disabling it stops future inclusion. Use Clear memory to remove personal notes.

Select a project and start a new chat, or choose Organize chat on an existing conversation to move, pin or archive it. Archived chats remain available from the filter. Removing a project preserves the chats.

## Workspace

Open a generated file and click Edit. Word paragraphs, PowerPoint slide text, worksheet cells and supported text and code files are editable. Select a slide or worksheet from the toolbar. Compare highlights changed fields. Save copy creates an independent revision in outputs. Reopen Edit on any copy or the original to switch versions. The chat keeps the original attachment. For a code snippet, Download edit saves a local copy. Live HTML uses the preview sandbox.

The editor supports up to 6,000 fields and one million characters. Formula cells, dates, times and booleans are read-only. Text pasted into cells stays text. The editor preserves source files and does not rebuild app archives or change chart data embedded in PowerPoint. Unsaved file edits persist in memory for this tab only.

## File quality checks

OpenChat checks generated content before saving the final attachment. In Windows, installed desktop Office applications can print internally generated Word, PowerPoint and Excel files in a private temporary folder. Poppler's pdftotext enables word position checks for overlapping and off-page text. OpenChat retries a detected layout problem once and checks the new result before saving. It reuses the selected printout for the preview. Without the desktop renderer, Office generation still checks the native package. Without pdftotext, page checks still run. Custom script results receive package validation and are never automatically opened in Office.

The layout checks are heuristics. They cannot certify color contrast, writing quality, every chart label or the accuracy of a claim.

## Chat, clipboard and dictation

Press Ctrl+K to filter conversations by title. Paste formatted text into the composer to edit headings, emphasis, links, lists, code and tables. The Markdown button shows the text that goes into the conversation. Use Ctrl+Shift+V for plain text. The Copy button puts sanitized HTML and Markdown on the clipboard when the browser supports both. Source fonts, page layout, colors, images and complex merged tables may change.

In Chrome on localhost, select the microphone, allow microphone access and wait for “Listening locally”. Select the check mark to insert the words into the draft, or use Escape to discard them. Review the text before sending. Sessions stop after about three minutes. Microphone audio stays on the computer. Separately attaching an audio file uses the existing NVIDIA upload transcription service.

Windows dictation uses an installed Windows desktop speech recognizer and PowerShell when no project model is present. To use local Vosk recognition, place an extracted model under `backend/models/vosk-model-…` with `am/final.mdl` inside it and restart OpenChat. Other operating systems require a local Vosk model. The microphone does not download models on startup.

## Web search and Deep Search

Use `/search` for quick links or `/deepsearch` to read and compare pages. The slash picker also accepts `/web_search`, `/deep_search` and `/research`. Open **Sources** below a reply to inspect the retrieved links and excerpts. A **Search snippet** comes from a search provider. **Page read** indicates that the page was opened. Check that the passage supports the claim.

Searches send the query to external providers. Google is tried first. OpenChat reads DuckDuckGo’s public HTML results when needed. It checks the Lite page once if a normal HTML response has no usable results. A verification challenge or rate limit stops that provider. Deep Search routes academic and patent queries to specialized indexes. It accepts up to six distinct queries, selects up to twelve URLs, and reads up to four pages concurrently. When a site is blocked or irrelevant, OpenChat tries remaining candidates within the page and time limits. Missing topics take priority. Query progress shows when the general search providers are being checked. Page text is cached locally for ten minutes. Request a refresh for changing information.

The public page reader supports HTML, plain text and the first 16 pages of text PDFs when Poppler's `pdftotext` is available. The existing 2 MB download limit applies. Scanned PDFs, paywalls, scripts requiring network access and larger files may yield no extract. When no matching passage is available, any remaining search snippets are marked as such.

OpenChat sizes the follow-up request to fit the remaining task budget. If the final answer is interrupted after the search, expand **Sources** to review or save the evidence. In the last unfinished turn, **Finish from saved sources** sends the existing evidence to the configured chat model without making new searches. The action uses one model request and leaves the original evidence intact on failure.

## PDF output

For one document, OpenChat publishes the last successful PDF when the turn finishes. Ask explicitly for separate PDFs if you want more than one. The activity timer starts when you send a message and disappears after a plain reply. For document generation, it shows formatting, rendering and page checks as they happen.

OpenChat selects a print style from the document type you ask for. If the request leaves the type open, it can also use headings, tables and code to choose a layout. You can name a style directly, for example “Create a PDF of this recipe in minimal style.” A short follow-up like “generate” can reuse the preceding PDF's style.

| Style | Best suited to |
| --- | --- |
| Executive | Business proposals, board briefs and project roadmaps |
| Finance | Budgets and statements with aligned figures |
| Technical | API references, code and specifications |
| Research | Academic papers, figures and references |
| Travel | Itineraries with route markers |
| Culinary | Ingredient lists and cooking instructions |
| Workbook | Lessons, exercises and checklists |
| Poster | Invitations, flyers and short announcements |
| Editorial | Essays and illustrated handouts |
| Minimal | Letters, résumés, forms and contracts |
| Atelier | Engraved linework and ivory accents for craft and luxury brands |
| Prism | Indigo and refracted light for technology launches |
| Grove | Forest silhouettes and warm light for field guides and conservation |
| Bauhaus | Geometric modernist graphics for exhibitions and design briefs |
| Blueprint | Architectural linework for engineering and infrastructure |

The activity panel opens on send. With **Show tool activity** enabled, it displays preparation time, the selected style and PDF progress as each stage starts. Ordinary text replies clear the temporary row.

The renderer uses local fonts, flowing A4 layouts and offline print styles. For a bespoke HTML design, request the custom theme with self-contained CSS, inline SVG or embedded images. External resources remain blocked. The renderer checks the PDF structure and page content before saving. These checks cannot verify factual accuracy or guarantee every design is visually perfect.

Double-click `start.bat` on Windows or run `./start.sh` on Linux. The launcher opens your default browser and signs it in automatically. Run it again to reopen the same server. The launcher link works once and expires after 60 seconds. If you open the address manually in a different browser, use the backup pairing code shown in the server terminal. Restarting the server rotates that code.

Run the virtual environment’s Python with `run.py --check` for dependency, browser and Docker status. Set OPENCHAT_CHROMIUM to an existing Chromium executable if needed. Code execution and document extraction require Docker Engine or Docker Desktop with Linux containers. Offline voice recognition needs a Vosk language model on first use. Dense ranking is optional and can use the sentence-transformers package with an available model. Public pages that require interactive login and external assets that are absent from offline PDFs may have limited coverage.

Sandbox jobs require the Docker CLI on PATH and a running engine. The first job builds the image from backend/Dockerfile.sandbox. To build it ahead of time, run `docker build -t openchat-sandbox:2 - < backend/Dockerfile.sandbox` in a shell with input redirection. Each job gets a disposable, network-disabled container. Save custom outputs under outputs/ inside the job. Structured Word, Excel and PowerPoint templates run without Docker.

## Word, PowerPoint and Excel

Use `/doc`, `/ppt`, or `/excel` followed by the task. The aliases `/docx`, `/pptx`, and `/xlsx` also work. Add a style to override automatic selection, for example “Use research style” or “Use minimal style”. The fifteen PDF style families also guide Office generation. Excel additionally supports tracker, dashboard and data styles.

For example, try `/ppt Present our workshop plan in Grove style` or `/doc Create a project brief in Blueprint style`. The five illustrated styles also work with images and apps. OpenChat draws decorative artwork locally for structured presentations, Word documents and PDFs. In a PDF, a supplied illustration takes precedence. Use minimal style for unillustrated layouts.

PowerPoint uses a common title size and position across content slides, equal columns for short comparisons, and aligned numeric columns even when tables continue. Word uses named paragraph styles, heading levels, repeating table headers and page fields. Excel charts share their palette with the sheet and sit below short tables when space permits.

- Word supports editable headings, bullet lists, comparison tables, takeaways and page numbers.
- PowerPoint supports widescreen slides, speaker notes, tables and editable bar or line charts. Include the title slide when specifying a slide count.
- Excel supports multiple sheets, filters, dates, units, calculated columns, totals and optional charts. Imported text stays literal. Excel evaluates generated arithmetic formulas when the file opens.
- App and image requests can specify a visual direction, such as portfolio or watercolor. Image prompts also support macro, printmaking, miniature and fashion styles. App checks cover the manifest, static script and stylesheet references, and ZIP integrity. Test the app in its target runtime before using it.

Structured Office generation runs locally. Custom scripts still use Docker. File checks catch common errors and empty content but cannot establish factual accuracy.

## Office previews

On Windows with Microsoft Office and pywin32 installed, Preview opens a temporary read-only copy of a DOCX, PPTX or XLSX with macros disabled and exports the print layout locally. The original Office file is still the download. OpenChat keeps up to eight renderings in server memory, up to 64 MiB total. Changing the source invalidates its preview.

Use the page or slide controls to navigate, the zoom buttons to inspect details, and the percentage button to fit the page width. Excel opens on the first visible worksheet. Select a sheet tab to switch. This is a static view of Excel’s print area. Open the workbook in Excel for editing and interactive filters. Animations, video and interactive controls do not play in a print view.

The built-in page controls use the local Poppler `pdftoppm` executable when available. Otherwise the panel uses the browser’s PDF viewer for the same Office printout. If rendering is unavailable or a document contains unsupported features such as macros or linked external resources, the panel labels its text fallback “Extracted content”. No cloud viewer is used.

To check all three local Office applications with sample files, run `python verification/office_previews.py`.

## Live progress and split view

The activity log distinguishes waiting for a model response from receiving file content, running a tool and checking its output. Streamed app filenames and line counts are provisional until the file is saved. If a provider buffers a whole tool call, individual files become visible only once the provider sends them. Raw source and private model reasoning are excluded from the activity log.

On screens at least 800 pixels wide, drag the vertical grip on the left edge of a preview. Left and right arrows resize the preview, Shift makes larger changes, and Home or End jumps to the limits. Double-click the grip or press Enter to reset. The browser remembers the split. Phones keep the full-screen preview.

## Usage controls

The sidebar reports usage by UTC day. OpenChat has no daily cap on provider requests, tokens or tool calls. Provider quotas and billing still apply. Each new task has its own budget to prevent runaway tool loops, configured with the OPENCHAT_TASK_* settings in backend/.env.example. Model calls reserve UTF-8 request-size units plus the output cap before dispatch. Provider-reported token counts replace that reservation when available. If the provider omits usage or the connection drops, the reservation remains visible as an estimate. The ledger tracks local requests, tool executions and reported reasoning tokens. Audio and image calls count as requests.

Fast, Balanced and Precise permit 1,024, 3,072 and 6,144 output tokens respectively, subject to MAX_TOKENS. Their tool caps are 2, 5 and 8. The default model is [NVIDIA Nemotron 3.5 Lightning](https://docs.nvidia.com/aiq-blueprint/2.2.0/customization/swapping-models.html) (`nvidia/nemotron-3.5-lightning-30b-a3b`). An explicit NEMOTRON_MODEL takes precedence. The app stays on the selected model if NVIDIA reports an outage. If a previous installation sets NEMOTRON_MODEL to the retired `nvidia/llama-3.3-nemotron-super-49b-v1`, remove that override or update it. The legacy ENABLE_THINKING and THINKING_BUDGET settings apply only to the old 49B integration. The OpenChat ledger is independent of a ChatGPT or Codex account quota.

## Verification

From the extracted project root, run these commands using the project virtual environment.

```sh
python -m unittest discover -s tests -q
python verification/browser_rendering.py -q
python verification/search_benchmark.py
python verification/docker_roundtrip.py
```

The browser suite uses a real loopback server and simulated providers. The Docker check requires a running local engine and builds the image if it is missing. For optional dense ranking, install sentence-transformers and set OPENCHAT_DENSE_MODEL_PATH to a local model directory. The default ranking runs without that download.
