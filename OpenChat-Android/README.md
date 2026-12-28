# OpenChat for Android

Install **OpenChat-Standalone.apk** (1.3.0) on Android 9 or newer. To upgrade an earlier standalone version, install the new APK over the existing app. Keep the original installation and its private data in place. Use an up-to-date Android System WebView. On the first install, Android may ask you to allow installation from your file manager. You can turn that permission off after installing. No PC, pairing code, USB cable, Docker, development mode or desktop service is required for use.

This is a separately signed Android application with package ID `app.openchat.mobile`. It can coexist with the earlier companion app. The PC deployment, data and startup scripts are independent.

## Appearance and activity

Tap the sliders in the header, then choose **Theme**. Gray, Blue & Pink, Blue & Turquoise, Orange & Amber, Light and System apply immediately across chats and bots. **Ambient background** controls the glow independently. Document designs have their own setting. The launcher uses the blue and turquoise symbol. Android can apply its own color when themed icons are enabled.

Expand a response's activity log to see the total and step times. The timer uses elapsed time even if the device clock changes. On an unexpected app exit, OpenChat shows the last recorded duration. An older interrupted chat without a checkpoint can only show the time through its last recorded step.

## First use

1. For a picture, choose **Image** from the plus menu or type `/image` and a description. The default service is Pollinations. No credentials are needed to make an image. For chat, bots and writing documents, open **Set up provider** or the sliders in the header. Choose NVIDIA or Gemini. Paste a fresh key for that provider and select **Save settings**. The default NVIDIA model is Nemotron 3.5 Lightning. Change the model ID if your provider account serves another model.
2. Reopen Settings and select **Test saved provider** to send a short test message. This uses a provider request. A working internet connection is required for remote models.
3. Choose **Web search** or **Deep search** in the plus menu or type `/web_search` or `/deep_search` followed by your question. No separate search API key is needed. Use your saved chat provider for answers and query planning. For patents, choose **Deep search · Patent abstracts** in the plus menu. This searches Europe PMC's public patent abstract index. It uses your chat provider key for planning and analysis and works without a Brave key. The index is incomplete and does not establish legal status or comprehensive patent coverage. Reading a public HTTPS page directly does not require a search key. Image generation is independent of the chat model. Settings also offers optional Cloudflare Workers AI and NVIDIA image services, which need their respective credentials.
4. Open the sidebar for the bot conversations, Files, search and projects. Use the bot settings icon to set a specialist's instructions, provider, model and optional individual keys. Boss’s Group requests recommendations from the four specialists, asks Head of all to coordinate and then produces a response. This can use six or more provider calls.

## Illustrated documents and long writing

For a book, specify PDF or Word, a title, chapters and an overall word count or range. For example, ask for “a 2,400 to 3,300 word illustrated PDF story in six chapters with three illustrations in Atelier style.” To choose the pictures, add an **Illustrations** heading on a separate line and a numbered list with a cover scene first. Use **no pictures** to skip art. The app excludes source-bound, private and research inputs from automated illustration requests. An illustrated Word document or slide deck embeds the pictures in the file.

The activity log reports received characters, chapter saves, image attempts, provider waits and export checks. Keep the app open. If writing stops, select Retry on the latest interrupted turn to reuse saved chapters. Book writing supports up to 60 sections and 45,000 words, depending on device and model capacity. Artwork is limited to one cover and up to eight interior scenes. A long wait between images is normal. If a picture is unavailable, OpenChat reports how many were included and keeps the usable document.

Pollinations receives the image description through an HTTPS URL. Leave private information out of visual prompts. Generated art may have a small service mark. Images need an internet connection. No reusable image secret ships in the app.

## What runs on the device

- Chat UI, drafts, history, saved memory, projects, bot profiles, search within chats and local file storage. There is no automatic PC sync. The app starts with five role profiles and a team. It contains no copied conversations, personal documents or credentials.
- SQLite holds conversations in the private Android app directory. The Android Keystore protects an AES-GCM key for provider credentials. Conversations and files use ordinary app-private storage. Android app backup is disabled. Export anything important before uninstalling or clearing app data.
- The plus menu contains the editor, Python and JavaScript runtimes, file picker and creation tools. Download a file using its arrow button and select a destination in Android Files. Tap a file in the composer to save it without sending it. A single file is limited to 24 MB. PDF input uses selectable text. Office input supports DOCX, PPTX and XLSX. Generated documents have 15 selectable designs. Office previews are reconstructions or text views. For exact Office layout use a compatible Office viewer. PDF pages are rendered from the saved PDF.
- Web links open in a separate Android WebView, beside chat on wide screens and full screen on phones. Use **Ask** to put the URL in the composer. Reading fetches public page text, without a signed-in browser session. **Brave** opens the page externally if Brave is installed.
- Vibe Coder checks single-file HTML apps in a separate WebView. It tests interaction at two sizes, checks whether controls can receive pointer input, checks layout and script errors, and requests up to two replacement drafts on failure. For compatible grid games it can also test clicks, reset and keyboard behavior independently of model-generated checks. It withholds failed builds. These smoke checks can miss design problems and untested behavior. Only supported standalone HTML goes through this loop. Python runs with the bundled Pyodide standard library. No desktop Brave automation, Docker, native PC binaries or arbitrary desktop tool installations run on the phone.
- Dictation uses the Android speech recognition app and read-aloud uses the installed text-to-speech engine. Their availability, privacy and offline language support depend on the device.

## Privacy and cost

Chat and generation requests send text, relevant chat history, shared memory and applicable attached content to the selected provider. Team requests can reach multiple providers if configured. Search sends public queries to Google and, when more results are needed, DuckDuckGo. If neither returns links, Android tries the public Brave results page, then Bing RSS. When these are sparse, general factual searches can use Wikipedia and its linked websites. Deep search may query Google Patents or scholarly indexes including Crossref, OpenAlex, Semantic Scholar and arXiv. Patent abstract searches use Europe PMC. Results depend on public site availability, verification challenges and rate limits. Reading links contacts websites. Android speech services may use their own network services. Provider limits, fees and service availability apply. There is no local daily call cap. Keep the app open for long requests. Android may suspend a task in the background. Retry can reuse same-day evidence from an interrupted search.

## Building and verification

The signed release is the file at the top of this folder. Only the APK needs to be transferred to the phone. Keep `.signing/` private, including its local password file. Both are needed for updates with the same signing identity. Do not distribute the project directory. The supplied Windows build uses the local Android SDK, a JDK and Python. From this folder run `python -B build.py` to rebuild, sign, verify and refresh the SHA-256 file. The assets and templates are already present. `prepare.py`, `vendor.py` and `templates.py` are provisioning utilities, unnecessary for normal rebuilds.

See [1.3.0 release verification](tests/results/1.3.0/README.md) and the [1.2.0 upgrade, device and layout checks](tests/results/1.2.0/checks.txt), [Android screenshots](tests/results/1.2.0/index.html) and [APK SHA-256](OpenChat-Standalone.apk.sha256). The [1.1.0 live search results](tests/results/search-live/README.md) and [1.0.0 bot examples](tests/results/live/README.md) describe previous versions.
