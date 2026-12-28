# OpenChat improvement queue

## Third improvement pass

Completed in order. Each stage passed focused checks before the next implementation began. The checks used synthetic data and a separate live public search.

- [x] 1. Check and correct unsupported claims — Correct standalone arithmetic and narrowly matched numeric claims against the linked passage. Keep ambiguous values flagged. Reject unsupported event promises before export. Checks passed (26).
- [x] 2. Recover from provider errors and stalls — Time out stalled streams. Retry one transient outage or empty initial answer only before content or tools, with a fresh budget reservation. Preserve saved work otherwise. Checks passed (20).
- [x] 3. Refine document and chart design — Added aligned agenda layouts to slides, Word and print, plus direct labels on compact native bar charts. Verified real Office previews. Checks passed (24 + 1).
- [x] 4. Cross-check research across independent sources — Grouped related domains, discounted duplicate passages and compared measurement values by publisher. Preserve conflicting citations, dates and warnings. Domain grouping is approximate. Checks passed (30 + 2).
- [x] 5. Align facts and styles across multiple exports — Multi-format requests use a shared theme and compact, saved table references. Reject conflicting keyed values before publishing a later export and request correction. Checks passed (24).
- [x] 6. Edit files with natural-language instructions — Local edit commands handle quoted replacements, numbered slide moves, cell assignments and percentage changes. Compare and undo changes before saving a version. Checks passed (4 + 3).
- [x] 7. Preserve context and file references in long chats — Added a bounded local summary of dropped turns, including decision sentences, topics and file references. Pinned instructions take priority. Stored transcripts stay intact. Checks passed (22).
- [x] 8. Show live activity, time and usage — The header shows elapsed time. Task details show the current phase, steps, actual provider requests and reported versus estimated tokens. Checks passed (23 + 2).
- [x] 9. Estimate and protect the API budget — Show conservative per-request estimates and remaining calls, limit optional tool loops, and leave capacity for the final answer. Estimates are local budget units, not billing figures. Checks passed (22 + 2).
- [x] 10. Run regression tests automatically on changes — A local watcher starts with the server, waits for source saves to settle, and runs isolated regression checks serially. Logs only pass counts and status under verification. Disable with OPENCHAT_REGRESSION=0. Checks passed (2).
- [x] 11. Improve hands-free voice and interruption — Added adjustable speaking speed, pause timing, interruption during generation and an opt-in local speech gate during playback. Verified with synthetic audio in Brave. Checks passed (2).
- [x] 12. Polish navigation, history search and layouts — Added local chat text search, excerpts, jump-to-message highlighting, keyboard navigation, sidebar width controls and reduced-motion-aware transitions. Checks passed (5 + 9).

### Using the new controls

- Open **Task** in the header while a reply is running. Its estimate is a conservative local allowance. After completion the panel shows reported usage and any unreported reservations.
- Open **Edit** on a generated Office file. In **Describe an edit**, try `On slide 3 replace “April” with “May”`, `Move slide 4 to 2`, `Set B2 to 42` or `Increase cell B2 by 10%`. A change opens a comparison. Undo reverses it. **Save copy** preserves the original. This is a local command parser with specific supported phrases.
- Press **Ctrl K** to find chat titles or visible message text in the current project or archive view. Use **Alt B** for the sidebar, **Alt N** for a new chat and **Alt ,** for settings. Settings include sidebar width, pause length and speaking speed.
- **Speak to interrupt** is off by default. It uses the microphone during readout while hands-free mode is running. Headphones reduce accidental interruptions. Press **Escape** to stop.
- Starting OpenChat through `run.py` starts a local source watcher. Its last result is in [regression-status.json](verification/regression-status.json). Set `OPENCHAT_REGRESSION=0` before starting OpenChat to disable it. For a standalone check run `python verification/regression.py` from this folder. Set `OPENCHAT_CHROMIUM` to the Brave executable for browser checks. The runner excludes private data directories, does not send prompts to NVIDIA and reports missing browser coverage separately.

### Verification and limits

The per-stage counts above overlap. The final regression suite ran 178 backend tests with 176 passes and two Windows symlink skips. All 52 browser checks passed in Brave. Separate tests verified Office rendering of DOCX, PPTX and XLSX, Docker execution, exports, OCR and timeouts. The search benchmark selected all six relevant fixture pages versus three for the original selector.

In Brave, Lightning compared the public Python 3.12.0 and 3.13.0 release dates. Activity began in 528 milliseconds. Deep Search read six pages and selected eight excerpts. Both links previewed after reload. [View the saved answer in Brave](verification/live-check/source-preview.png). Task totals agreed with the local usage ledger, with two requests and 9,266 reported tokens. This brought the daily request counter from 43 to 45 of 60. The synthetic test chat was archived. No existing chats, uploads or saved preferences were included in the request.

Factual checks use specific evidence, arithmetic and event rules. They cannot establish the accuracy of arbitrary text. Publisher grouping is an approximation. Cross-file value comparisons use matching labels in structured tables. Long-chat summaries extract selected sentences and file references. Voice was tested with simulated audio and local recognition fixtures. Physical microphone and room echo performance were not measured.

## Second improvement pass

All ten items were implemented in order with a focused check after each. Verification included offline fixtures and explicitly authorized live tests in Brave with Lightning.

- [x] 1. Follow-up research for missing, conflicting and stale evidence — 33 local search, coverage and activity checks passed. One bounded follow-up round reuses the page budget.
- [x] 2. Pre-delivery checks for facts, numbers, arithmetic and citations — Finalized replies now flag arithmetic mismatches, unsupported numbers and citations without matching passages. These checks do not establish truth. Checks passed (22 + 2).
- [x] 3. Reduce repeated calls, tool loops and context costs — Repeated searches are normalized, duplicate evidence is sent once, and two consecutive empty lookups stop the search loop. Older completed turns omit bulky tool payloads. Checks passed (28).
- [x] 4. Inspect and improve weak document layouts — Added a four-point slide layout, balanced continuation lists, kept short Word lists together and checked page balance on revised PDF and Office printouts. Checks passed (35 + 1).
- [x] 5. Plan, execute and check multi-step work — Explicit research-to-file and multi-format requests run in sequence with output checks and a bounded correction attempt. Failed research stops dependent work. Checks passed (34).
- [x] 6. Richer editing, slide order and spreadsheet controls — Reorder generated slides without detaching their notes. Search and replace in Word and slide text, jump to worksheet cells and paste ranges with grouped undo. Checks passed (8 + 3).
- [x] 7. Keep important decisions in long conversations — User-selected decisions persist per conversation and are included only if the original turn drops out of context. No attached text is carried forward. Checks passed (19 + 2).
- [x] 8. Citation badges and highlighted source previews — Compact source links, keyboard and hover previews, multiple excerpts per URL, and highlighted matching text. Rendering uses plain text for all retrieved excerpts. Checks passed (4).
- [x] 9. Resume interrupted research and generation after restarts — Saved results survive a restart. Resume task continues a multi-file request from the next export. Stale requests are rejected and no recovery runs automatically. Checks passed (17 + 3).
- [x] 10. Faster startup, rendering and lower memory use — Conversation titles reuse a bounded cache. Inactive histories are evicted, long streams batch Markdown updates, and large text replacements are checked before allocation. 32 backend checks and 10 browser checks passed. Two symlink cases were skipped.

## Verification of the second pass

Ran the changes in order and tested each before moving on. The counts above overlap. The final regression run includes 162 backend passes, two Windows symlink skips and 50 Brave passes with simulated providers.

### Live tests in Brave

These tests used new chats, the local OpenChat server and the configured NVIDIA Nemotron 3.5 Lightning model. Only public questions and invented workshop details went to the services. Project notes, existing conversations and uploads were excluded. The local usage counter increased from 19 to 43 requests, a total of 24 requests including failed calls and retries. The six test chats are archived.

- **Deep Search** read four pages and collected eight passages on each of two comparisons. The Python release answer used abbreviated links, which initially produced no badges. After the fix the saved answer showed two functioning previews. Only unambiguous matches to pages read in the same turn are expanded.
- **Evidence checks** independently reproduced the 121-day interval in the Apollo example. The checker now distinguishes a calculation after a citation from the claim attached to that citation. It still warned about the day of one launch, which was absent from the retrieved passage. Source matching and arithmetic rules cannot establish the truth of every statement.
- **Word and Excel** encountered a real NVIDIA 502 after saving Word. After restarting OpenChat, Resume task retained the exact Word bytes and created Excel. Both Office previews loaded. The initial spreadsheet duplicated a computed field. Replaying that model input locally produced four columns, three formula rows, a formula total and a one-page Office rendering. Conflicting static and calculated figures are rejected.
- **PowerPoint and PDF** initially added a year and address and overshot the slide count. The new checks recognize spelled-out slide counts and reject common invented details in event briefs. On the last run the first activity update arrived in 0.36 seconds. The PDF finished before the deck passed. After a restart, recovery preserved the exact PDF and retried only the deck. Both cards survived a reload. The PDF has one page. All four editable slides rendered in Office. [See the slide previews](verification/live-check/slides.png).
- **Limit of factual checks** — The model still suggested activities and supplies that were absent from the brief. A subsequent check replayed the saved deck and flagged the Q&A, supplies, hands-on activities and take-home items. The warning applies to new generations. Verify proposals with the organizer before distribution.
- **Recovery** requires a click. Completed tool results survive a restart. An interrupted in-progress call may need to run again. An empty final response after successful multi-file exports now falls back to a local file summary.
- **Performance** used twelve synthetic histories. Reopening the list parsed zero unchanged files. Renaming one file required one parse. Streaming tests checked that the final frame is flushed even when redraws are batched.

### Local integrations

- Microsoft Office printed and previewed Word, PowerPoint and Excel samples. Docker passed Python, Node, automatic exports, Word extraction, scanned PDF OCR and timeout checks.
- With six relevant pages in a fixed local collection, the revised search selected all six. The baseline selected three. This measures the fixture only.
- The final local server opened through Brave, consumed its one-use launch ticket and connected over WebSocket. The live run covered search and document generation. It did not test a physical microphone, live image generation or all provider outage conditions.

## Earlier work

All seven original priorities and the model switch are complete. Use Brave for the user-facing browser. Keep work in this checkpoint, use local synthetic fixtures and keep private data and credentials out of tests and reports.

## Completed

1. Generation quality control. Generated native files are printed with local Office when available, reviewed using page geometry and given one corrective pass if needed. Word balances sparse pages. Excel paginates wide sheets. Long presentation captions move to editable slides. The chosen printout is reused in preview. PDFs get print-width checks, collision checks, safe reflow and a checked optional compact version. Scripted Office exports receive package checks only, never automatic desktop execution. Scripted PDF exports are inspected. Image results are checked for completion, requested dimensions and transparency. No aesthetic score is implied.

2. Routing and continuation. Direct generation and search requests receive focused tools. Simple greetings skip tool schemas. Complex tasks get review guidance within the selected budget. Local search restrictions are enforced during dispatch. Successful identical exports are reused within a turn. Continue reply completes the latest interrupted answer without re-running tools or changing the saved draft on failure.

3. Versioned workspace. Local Word text, slide-specific text, worksheet cells and source edits. Compare with the original, undo or redo and save an independent version. HTML includes live sandboxed preview. Generated output only. Inline snippets download locally. Protected calculated cells, headers and numeric types, immutable drafts on stale writes. Tested three backend cases, two browser flows, and actual Office printouts of edited DOCX, PPTX and XLSX files. Large and complex files have editing limits.

4. Research. Topic coverage and fallback reads, source domain diversity, date and first-party tie breakers, warnings for weak support and similar passages with different figures, live comparison status, linked citation controls with excerpts, local Markdown report. 26 search and activity checks plus both browser research flows passed on controlled local fixtures. This does not independently establish truth.

5. Local projects and personal memory. Projects group chats and hold instructions and reference notes. Users can review, edit, remove, archive, move and pin. Separate switches default off for including saved context in provider requests. 42 tests passed with two environment skips plus three browser checks covering project persistence and navigation.

6. Voice. Local recognizer language selector, optional punctuation, local read-aloud, explicitly started hands-free chat with interruption, Escape and tab-hide cleanup. Simulated voice chat and device denial tests passed. Synthetic English speech passed through Windows on a local WebSocket. No physical microphone or provider calls used.

7. Interface and reliability. Appearance controls, text actions, command palette, keyboard navigation, scroll position, branching, draft recovery, context and usage indicators. Browser tests covered saved preferences, drafts, text selection, scroll behavior and branching. Drafts are local to the tab and exclude attachments.

## Deep Search follow-up

The default is back to [NVIDIA Nemotron 3.5 Lightning](https://docs.nvidia.com/aiq-blueprint/2.2.0/customization/swapping-models.html) (`nvidia/nemotron-3.5-lightning-30b-a3b`). A custom model setting still takes precedence. The local server reported Lightning after restart in Brave. NVIDIA's [DEGRADED state](https://docs.nvidia.com/nvcf/overview/function-lifecycle) now shows a short service availability message. The app does not automatically switch models.

Follow-up requests take remaining budget into account before reserving the answer. Saved sources are visible when an answer is interrupted. The latest unanswered search offers **Finish from saved sources**, which uses one model request and never repeats the search. The original evidence remains saved if the attempt fails.

Search recognizes provider redirect links and checks DuckDuckGo Lite when the HTML index returns no rows. Progress follows each query. Alternative page reads continue within the deadline and 12-URL limit. Distinct comparison terms help spot missing coverage. The review flags queries with no links.

## Live Deep Search verification in Brave

The first public test used Nemotron 3.5 Lightning and got no links. Google returned no usable results and the installed DuckDuckGo library reported a rate limit. The connector now reads ordinary DuckDuckGo HTML results directly and stops at a rate limit or verification challenge. Closing brackets in Lightning's URL citations now stay outside the link.

- [Apollo 11 retest](verification/live-search/verified-activity.png) completed in 15.6 seconds. Two queries returned four links each. Four of five selected pages were read. Both citations matched retrieved passages and survived reload. The date matched [NASA's landing record](https://science.nasa.gov/svs/a-new-look-at-the-apollo-11-landing-site/).
- [Release comparison](verification/live-search/verified-comparison.png) completed in 12.9 seconds. Brave opened both cited destinations after the link correction. The release dates matched [Python 3.12.0](https://www.python.org/downloads/release/python-3120/) and [Python 3.13.0](https://www.python.org/downloads/release/python-3130/). Both preview buttons persisted after reload.
- The live tests used two isolated public prompts without saved preferences, project context or attachments. The initial attempt, its retry and the comparison used ten Lightning requests in total. External search availability can change.

## Final verification

- 139 backend tests passed with two Windows symlink skips. All 44 browser tests passed in Brave with simulated providers. They cover recovery after an exhausted daily allowance and resuming without repeating the search. The model outage test used a simulated error. The live searches above were separate from the automated suites.
- Real Microsoft Office previews passed for a Word document, three presentation slides and two worksheets. Separate layout checks covered Word reflow, a wide spreadsheet and preview reuse.
- On six synthetic sources, search selected all six relevant pages. The original selection picked three. No search services were contacted.
- Windows transcribed synthetic English speech through the authenticated local socket. Physical microphone input remains untested.
- Docker passed Python, Node, automatic exports, Word extraction, scanned PDF OCR and timeout checks.
- The updated server started on the local loopback address. Automatic sign-in succeeded. Verified Brave's active connection, served UI assets, model configuration, project and speech APIs. No temporary browser profile remained.

[Chat](verification/interface/thread.png) · [Workspace](verification/interface/workspace.png) · [Projects](verification/interface/projects.png) · [Mobile](verification/interface/mobile.png)
