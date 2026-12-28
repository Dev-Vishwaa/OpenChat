# OpenChat release notes

## Reliability fixes after checkpoint 9

- OpenChat uses Nemotron 3.5 Lightning by default. Existing model overrides still take precedence. See SETUP.md if NVIDIA reports that the previous model is retired.
- Python and Node scripts that print results without exporting files now complete successfully in Docker.
- Streams that close without a completion signal now report an interruption. Incomplete tool requests are discarded. Generated apps offer both a preview and a ZIP download.
- Unsent text stays with its conversation while the page is open. Enter selects a highlighted slash command without sending. Renames, deletions and stopped requests refresh the header, sidebar and usage meter.
- Edit and Regenerate keep the original conversation until a complete replacement has been saved. Stopping a replacement keeps the original thread. Stopping an ordinary new message still saves the partial reply.
- Send waits for all selected attachments. Remove a failed upload to continue. Switching conversations cancels queued uploads and ignores late results.
- Conversations restore downloads for every file exported by a code run, including files the answer does not mention.
- Search recognizes Unicode words and uses character pairs for unspaced Japanese and Chinese text. It skips passages without searchable text. Optional dense ranking now reorders passages that share a search term with the query, so a synonym alone will not qualify.
- The usage ledger counts a code run with an empty error message and a zero exit code as successful.

## Chat and interface

- Stop preserves the partial reply. Edit and Regenerate work on a saved conversation after reloading. Removing an attachment also removes it from the next submission.
- The desktop sidebar shows conversations and daily usage. On narrow screens it opens as a keyboard-accessible drawer. The composer reports connection and response status.

## Local files and execution

- Local pairing protects conversations and downloads. Generated HTML previews run in an isolated frame. The web fetcher checks network destinations across redirects, and the PDF renderer works with embedded assets offline.
- Word, Excel and PowerPoint templates produce editable files directly. Custom scripts use disposable Docker containers with execution limits and checked file exports. Extraction handles Word tables and reports partial spreadsheet and PDF results.

## Usage and research

- Requests reserve a share of the task and daily allowance before dispatch. When available, the provider’s token counts replace the estimate. The three chat modes have different output and tool limits.
- Search selects sources across queries before fetching them, ranks passages per query and retains publication identifiers and supporting passages. In the offline benchmark the revised shortlist included all six relevant sources, up from three at the same shortlist size.

## Verification and remaining limits

The Linux backend and Chromium suites cover 58 tests. The tests use local fixtures and simulated provider responses. The desktop layout was checked at 1366 × 820 and the mobile layout at 390 × 844. Office templates were reopened and checked. Chromium also generated a PDF that was reopened for text verification.

Windows startup, real Docker execution and export, live model and search responses, optional speech and dense-ranking models, and OCR in a provisioned container still require checks on equipped hosts. The small search benchmark measures source selection on its fixtures. Run the commands in SETUP.md to repeat the checks, including the Docker round trip.
