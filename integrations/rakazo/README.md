# OpenChat Bots

Run OpenChat with its usual start file. The launcher starts PostgreSQL, the bot API, job worker, Docker supervisor and web app in the background. A missing Docker daemon leaves normal chat usable. Start Docker Desktop and use **Bots → Retry**.

**Bots** opens the local workspace using your paired OpenChat session. Every browser authorized for this OpenChat instance can access its single imported owner. The private API checks the owner ID pinned during import and issues a separate session that expires with the OpenChat session. Missing or ambiguous ownership blocks automatic access. The back button preserves the workspace and chat drafts. Use OpenChat's power menu to shut down the local services.

## Models

- OpenChat defaults to the configured NVIDIA model. The chat model selector also offers Nemotron Lightning, Ultra and Google Gemini. The choice is saved in this browser.
- Gemini uses a server-side `GEMINI_API_KEY` if one is configured. Otherwise open Bots with exactly one saved Google API connection. The local API checks the session, account membership and credential on each generation. The key stays on the server. `GEMINI_MODEL` defaults to `gemini-3.5-flash`.
- Bots retains its own connection and per-bot model controls, usage accounting and provider fallback settings. The two imported recurring routines are paused in this copy to avoid double execution. Enable the schedules you want in the bot's routine settings.

## Specialists in the main chat

Bot profiles provide identity, expertise, preferences, limits and model settings. The shared behavior in `bot-behavior.json` applies to existing, renamed and newly created bots on both the main chat and direct workspace paths. Follow-ups use the current conversation. A request to draft a prompt or provide a plan only keeps permitted file and history reads where available. Actions described in that draft stay inactive. Ask explicitly to run the task when ready.

Choose a new bot by its name in the sidebar or by typing `@` in main chat. The automatic selection rules cover the built-in specialties. They do not send new work to a custom profile solely because it has been created.

Start a message with **@** or use the **@** button beside the attachment menu. Pick a name with the mouse, or use the arrow keys and Enter. Add another mention before the question to bring in more specialists. Up to five distinct bots can take part.

- `@Patent Searcher /deepsearch Compare recent storage-controller patents`
- `@Creative Head /ppt Turn the findings into a six-slide presentation`
- `@Head of all @Vibe Coder @Creative Head Review the attached prototype and suggest improvements`

**Runtime settings → Auto-select specialists** starts enabled. A local set of rules recognizes clear requests in the five built-in specialties and checks the saved bot names against the current roster. Automatic selection only uses bots matching the chat provider and model. A leading mention selects a bot directly, including a differently configured model. Ordinary messages work when the bot workspace is offline. A specific mention requires a usable bot connection.

The lead uses OpenChat's search, generation, code and preview tools in the current conversation. Attach an upload normally, reference an earlier finished export by filename, or attach a snapshot from the preview. The chat and files stay in OpenChat. This feature does not synchronize independent bot threads, container files or routines.

With two mentions, both specialists review and the first combines their findings. With three or more, the first coordinates and the rest review in parallel. Automatic multi-specialist tasks use Head of all to coordinate when available on the current model. A planned search runs once before reviews. Reviewers work from shared material without running tools. They have 45 seconds each and may be skipped to preserve the answer budget. One lead is responsible for actions and file delivery. Extra reviews use extra provider calls counted against the same OpenChat task and daily limits. Each participant uses its saved primary model connection. Manage assignments in Bots. The normal Bots worker and its fallback settings remain separate.

**Stop** cancels an individual review. **Stop all** on the lead cancels the turn. **Redirect** stops that work and prepares a new message addressed to the specialist. You can edit it before sending. The conversation saves participant status and elapsed time alongside the final answer.

For reusable context, open **Projects and memory**, choose a project, enable **Include in AI requests**, then select **Also include in specialist requests in OpenChat**. Personal memory has its own switch. The plus button below a saved answer opens a review of the text to add to project notes. Select text before clicking to keep just that passage. Changes take effect after saving. Only include material appropriate for each selected provider.

### Choosing connections for a bot

Select the bot, click its name at the top and open **Advanced**. Choose its primary **Model**. Under **API connections**, choose a saved NVIDIA or Google connection. Changes to connections save immediately for future requests. Select **Workspace default** to clear a specific assignment. The gear next to **Model** opens the encrypted connection manager.

The provider setting chooses the model. The connection setting chooses which account pays for a call when that provider runs, including as a configured backup. Selecting a connection does not add a backup. A disconnected assignment must be changed or cleared. Several keys belonging to one provider account may share a quota.

### Fast replies

Direct greetings, short standalone explanations and simple rephrasing requests use a smaller context. The bot retains its identity, instructions and the current date. Rephrasing also includes the preceding reply when it fits. Groups can use quick greetings and introductions with their group context. Actions, ambiguous requests, research, files, group tasks and scheduled runs retain the full agent. Steering with another request restores the full set of allowed tools.

Secret filtering applies to streamed text as well as the saved answer. **Settings → General → Advanced → Stream replies** controls whether partial text appears. Streaming starts enabled unless you previously switched it off.

## Storage and operations

The runtime is an independent local copy of the supplied Apache-2.0 Rakazo software. Its license is in `runtime/LICENSE`. The import includes the web app, API, worker, supervisor, computer image sources and their dependencies. Desktop and mobile clients are separate products.

The copy is a snapshot. There is no ongoing sync with the standalone database. Shut down the services before backing up the complete private `backend/data/rakazo` directory. Keep the database, files and profile together. The profile contains private encryption and connection settings. Exclude this directory from version control, shared archives, previews and uploads.

| Service | Loopback port |
| --- | --- |
| Web workspace | 5187 |
| API | 3187 |
| Docker supervisor | 7187 |
| PostgreSQL 18 | 54387 |

The launcher uses the local Docker images `postgres:18` and `rakazo/computer:local`. Bot computers have their own container and network names. Only the local OpenChat origin is added to the web app's framing policy.

## Maintenance

The runtime and private state are local installation artifacts. Keep them when moving this checkpoint. The import helpers are for initial setup, not regular startup.

- `install.mjs` copies an installed pnpm checkout offline, rebasing its dependency junctions.
- `prepare.py` initializes a stopped source snapshot copied into the checkpoint and mounted in an isolated import container. It refuses to replace an existing profile.
- `adapt.mjs` applies the local integration to the copied source. Run it before rebuilding using the runtime's server build script for each of the three services and Vite's production build for the web app.
- `replies.mjs` installs the per-turn routing and streaming changes. `bot-connections.ts` keeps per-bot references under the private `bot-connections` directory. API keys stay in encrypted model connections.
- Run `node --import ./integrations/rakazo/runtime/node_modules/tsx/dist/loader.mjs --test ./integrations/rakazo/replies.test.mjs ./integrations/rakazo/runtime-turn.test.mjs` from the checkpoint root after applying the integration. The tests use synthetic data and a mock model transport.
- `child.mjs` connects service lifetimes to the launcher. The OpenChat backend owns service health checks and startup recovery.

Use the project regression suite for offline checks. Provider readiness in settings indicates a local connection only. Remote quota and model availability can change independently.

## Shared OpenChat UI

The local web build in `runtime/apps/web` uses the parent chat's appearance preferences when embedded. The OpenChat logo returns to the main conversation. The desktop sidebar can still be resized. The five original roster entries use local animated renders, with a still frame for reduced motion. Custom bot images and custom avatar shapes still use the avatar editor's renderer.

To regenerate the five sprite sheets and copy the shared styles from the checkpoint root, run `node integrations/rakazo/mascots.mjs`. Rebuild the web client from `runtime/apps/web` with `node node_modules/vite/bin/vite.js build`. The UI source changes are in the checkpoint's web app and UI package. Preserve those changes when replacing the upstream checkout.

## Web review for all bot profiles

OpenChat tests a specialist's static web bundles before it creates the ZIP. The Bots API starts direct conversations and the worker takes queued or resumed jobs. Both check standalone HTML before attaching it. All three paths use `backend/brave_review.py`, two isolated offline Brave contexts and an in-memory site. No signed-in browser profile or external assets are used. Apps requiring a live server, an installation or a different runtime need separate tests. A successful check covers only the exercised interactions and measured layout properties.

After changing the shared behavior, run `node integrations/rakazo/install-behavior.mjs` at the checkpoint root to refresh the adapters, then rebuild both services and restart OpenChat. Adding or renaming a bot needs no rebuild.

To test a user flow, include an inert JSON script in the page. The target names are element IDs. Click, fill and key steps drive the UI. The last step checks visible text, and at least one checked element must change.

```html
<script type="application/json" id="openchat-checks">
[{"fill":"item","value":"Tea"},{"click":"add"},{"expect":"list","text":"Tea"}]
</script>
```

For game requests the bot must include a move and a visible result. A smoke test alone cannot release a game. For other pages without a script the reviewer tries the first enabled button, or sends an arrow key to a canvas page. The worker returns failures to the bot to correct and retry. In main chat, a single rejected app gets up to two forced correction requests within the turn budget. A repeated identical failed manifest ends early. The browser test never approves a non-HTML attachment on the strength of these checks.

After changes to shared tools, rebuild both the Bots API and worker. From `runtime/apps/api` run `node ../../scripts/build-server.mjs src/index.ts`. Rebuild the worker from `runtime/apps/worker` using `node ../../scripts/build-server.mjs src/index.ts src/health-check.ts`. For the local worker checks, set `OPENCHAT_REVIEW_PYTHON`, `OPENCHAT_REVIEW_SCRIPT` and `OPENCHAT_REVIEW_BRAVE` to the installed Python executable, the absolute reviewer path and the Brave executable. From the checkpoint root run `node --import ./integrations/rakazo/runtime/node_modules/tsx/dist/loader.mjs --test ./verification/vibe_brave.mjs`.
