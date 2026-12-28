# OpenChat autonomous improvement roadmap

Checkpoint 9 records 26 of 26 completed tasks.

## Goal and scope

Repair the reviewed app and deliver a polished modern interface while conserving ChatGPT/Codex usage. Keep the current FastAPI and JavaScript architecture unless a demonstrated defect requires a targeted change. No accounts/cloud collaboration expansion, new paid services, automatic deployment, or patentability conclusions.

## Resume protocol

1. Load the latest persistent checkpoint ZIP (the exact file ID is in the scheduled task prompt). Do not rely on an old scratch folder or chat memory. Read CHECKPOINT.json and only files relevant to the next unfinished task.
2. Work on one coherent subtask per run. Resolve routine choices independently. If blocked, record the exact cause and move to the next independent task when safe. Do not repeatedly retry unchanged blockers.
3. Preserve existing user edits. Use a fresh run directory. Before saving, check the current file version and use guarded replacement where supported. On conflict, reload the newest checkpoint and reconcile; never overwrite a newer checkpoint blindly. Avoid overlapping writers.
4. Use mocked provider responses and small local fixtures. Do not use bundled API secrets, purchase credits, change subscriptions, publish, send messages, or call paid project APIs. Real provider checks stay explicitly unverified unless separately authorized.
5. Run targeted tests for the change; use broader integration checks only where justified. Record exact commands, results, skipped checks, changed files, and the next step in CHECKPOINT.json. Mark completed only when acceptance has evidence.
6. Checkpoint at meaningful boundaries and before finishing: increment checkpoint_sequence, update timestamps/status, package source plus roadmap/state/test evidence, then replace the SAME persistent checkpoint file. Exclude secrets, private datasets, generated caches and dependencies. Never treat scratch-only changes as durable.
7. Give a short run result: fixed, checked, blocked, next. Do not ask the user to assign the next task. Pause/disable the recurring task after completion. If required execution/storage tools are unavailable, report that blocker once and pause instead of repeatedly spending quota on no progress.
8. A five-hour cadence is a schedule, not proof of a quota reset. Respect actual platform limits; do not buy extra usage or claim an invisible remaining balance. No background polling loops or busy waits. No subagents by default.

## Ordered tasks

### Phase 1: Security and reproducible setup

- [x] **1.1** Confine upload/download/preview/read/generated-app paths; validate IDs; use managed file IDs and upload size limits.
  - Acceptance: Traversal and arbitrary-read/write cases rejected; legitimate files still work.
- [x] **1.2** Sanitize Markdown and isolate generated HTML previews; block unsafe URL schemes.
  - Acceptance: Malicious HTML cannot execute in the chat origin; interactive preview still works in isolation.
- [x] **1.3** Add local-session authentication and WebSocket origin checks, bounded inputs, and protected file/conversation routes.
  - Acceptance: Unauthorized HTTP/WebSocket requests rejected; local UI works without exposing tokens.
- [x] **1.4** Restrict webpage/PDF renderer network destinations, redirects and subrequests; treat fetched instructions as untrusted.
  - Acceptance: Private/local destinations denied; public supported fetches and offline fixtures work.
- [x] **1.5** Repair declared dependencies, startup checks, environment example, and documented Windows/Linux setup.
  - Acceptance: Clean startup or clear missing-dependency diagnostic; no credentials packaged.

### Phase 2: Chat lifecycle and persistence

- [x] **2.1** Fix None handling for Regenerate and edited messages; load persisted histories before mutation; use message IDs.
  - Acceptance: Regenerate and edit work after restart without duplicate users or orphan tool calls.
- [x] **2.2** Implement cancellable runs, stream closure, tool termination hooks, and reconnect-safe run IDs.
  - Acceptance: Stop cancels model/tool work and retains partial output; no duplicate replay on reconnect.
- [x] **2.3** Make conversation writes atomic/transactional; keep title metadata and cached state consistent; guard concurrent edits.
  - Acceptance: Rename persists through the next message/restart; concurrent work cannot corrupt histories.
- [x] **2.4** Separate attachment state from typed text and propagate extraction failures honestly.
  - Acceptance: Removing an attachment removes it from the submitted payload; failures are not success.

### Phase 3: Sandbox and artifacts

- [x] **3.1** Isolate execution per conversation/task; enforce deadlines, output/CPU/process limits and cleanup.
  - Acceptance: Timeout kills underlying work; concurrent scripts/files do not collide.
- [x] **3.2** Provision sandbox runtimes/dependencies and implement validated export of DOCX/XLSX/PPTX/code outputs.
  - Acceptance: Generated artifacts leave Docker, open correctly, and can be downloaded; no stale success.
- [x] **3.3** Fix image-provider configuration, validate image content and return explicit provider failures/placeholders.
  - Acceptance: Mock provider success/failure produce truthful statuses without paid calls.
- [x] **3.4** Improve extraction: DOCX tables, per-page scanned PDF handling, spreadsheet truncation notices and bounded reads.
  - Acceptance: Small representative fixtures retain relevant content and clearly mark partial extraction.
- [x] **3.5** Add reusable artifact templates and trustworthy previews with honest fidelity labels and basic layout validation.
  - Acceptance: Simple requests do not get forced luxury covers; exported content matches previews within stated limits.

### Phase 4: Usage control and efficiency

- [x] **4.1** Track model requests, input/output/reasoning tokens when supported, tool calls and errors; enforce configurable per-task/day allowances.
  - Acceptance: Budget checked before each paid operation; reservations/reconciliation handle concurrent requests; unknown cost not presented as exact.
- [x] **4.2** Bound context while preserving tool-call groups, recent instructions and relevant evidence; keep full history outside model input.
  - Acceptance: Long chats stay within configured context budget without invalid tool histories.
- [x] **4.3** Make Fast/Balanced/Precise control real output/reasoning/tool budgets; connect supported model-version thinking options.
  - Acceptance: Modes produce different request limits; unsupported settings are explicit.
- [x] **4.4** Cache read-only fetches/embeddings with freshness rules; deduplicate repeated tool calls across a run; narrow prompts/tool schemas.
  - Acceptance: Repeated read-only operations reuse results; writes are not incorrectly cached; refresh is available.

### Phase 5: Search quality

- [x] **5.1** Create a small offline relevance/coverage benchmark including technical and patent examples, without legal conclusions.
  - Acceptance: Baseline recorded; changes measured on relevance, coverage, latency and calls.
- [x] **5.2** Route queries to appropriate providers; normalize/deduplicate and select a diverse relevant shortlist before fetching.
  - Acceptance: Later queries/providers are represented; no unconditional seven-provider fanout.
- [x] **5.3** Use HTTP extraction first, browser fallback, per-source error isolation, paragraph chunks, per-query ranking and embedding caching.
  - Acceptance: One blocked source does not lose all results; passages retain context; resource limits hold.
- [x] **5.4** Verify patent publication identity/kind codes and full-text status; preserve source IDs and support passages. Evaluate bounded reranking only if benchmark justifies it.
  - Acceptance: Wrong publication/blocked page rejected; citations map to actual evidence; no invented full-text claims.

### Phase 6: Modern interface and release checks

- [x] **6.1** Refresh the existing interface with coherent typography, spacing, responsive chat/sidebar/artifact workspace and restrained futuristic accents.
  - Acceptance: Desktop/mobile layouts are usable; no framework rewrite solely for appearance.
- [x] **6.2** Improve keyboard/focus accessibility, reduced-motion support, attachment UX, connection/run status and truthful usage display.
  - Acceptance: Keyboard journeys and failure states work; labels reflect real backend behavior.
- [x] **6.3** Run offline integration/browser regressions, artifact round-trips, restart/concurrency/security checks and available Docker tests. Document platform/live-provider gaps.
  - Acceptance: All available targeted tests pass; skipped/blocked checks explicit; no unsupported claim of full Windows/live validation.
- [x] **6.4** Package final source, setup guide, changelog and known limitations; report completion and disable this recurring automation.
  - Acceptance: Clean secret-free archive is saved and linked; no remaining actionable task is silently marked done.

## Review evidence and verification boundaries

The earlier review parsed 36 Python files and checked frontend JavaScript syntax. An isolated call reproduced the Regenerate None.lower AttributeError. The final Linux verification covers 48 backend tests and 10 Chromium browser tests. See verification/run_009.md for the checks on this release and CHANGELOG.md for the remaining platform and provider checks.

## Primary references

- https://learn.chatgpt.com/docs/automations
- https://learn.chatgpt.com/docs/pricing
- https://marked.js.org/
- https://docs.docker.com/engine/containers/resource_constraints/
- https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html
- https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html
- https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html
- https://www.sbert.net/examples/sentence_transformer/applications/retrieve_rerank/README.html
- https://docs.nvidia.com/nim/large-language-models/1.13.0/reasoning-model.html
