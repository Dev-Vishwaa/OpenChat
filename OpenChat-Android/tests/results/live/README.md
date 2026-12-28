# Live Android verification

The Android 15 emulator ran the installed OpenChat APK. Each bot received a fresh, nonprivate brief through its own chat. An isolated instrumentation package selected the bot and captured the app’s saved file and activity log. Chat and file generation used live NVIDIA Nemotron 3.5 Lightning responses. Patent research used the public Europe PMC index. The bot fixtures from the separate offline checks were disabled.

APK SHA-256  
`e089330e27d508422ba105b7d463a31f7c5caf491187ef549471f71fc4f7d892`

| Bot | Output | Model calls | Bot time | Trace |
|---|---|---:|---:|---|
| Vibe Coder | [index.html](coder/coder.html) | 1 | 37.2 s | [Task and activity](coder/result.json) |
| Opportunist | [Consulting Opportunity Ranking.xlsx](scout/scout.xlsx) | 1 | 3.1 s | [Task and activity](scout/result.json) |
| Head of all | [Harbor Launch Plan.pdf](lead/lead.pdf) | 1 | 12.8 s | [Task and activity](lead/result.json) |
| Creative Head | [After Rain.pptx](artist/artist.pptx) | 1 | 4.7 s | [Task and activity](artist/result.json) |
| Patent Searcher | [Battery Recovery Evidence.docx](researcher/researcher.docx) | 2 | 41.5 s | [Task and activity](researcher/result.json) |

Times include on-device generation and checks for each successful final run. Development retries also used provider calls. Model outputs and latency can vary.

The browser test independently opened the returned HTML in offline Brave. It checked touch, the win condition, reset, replay and number keys at two sizes. See [controls](controls.txt) and [mobile preview](coder/game-390.png).

The structured files were read back with openpyxl, pypdf, python-pptx and python-docx. See [results](verified.txt). These checks do not certify the completeness of patent coverage or every statement in a generated report. The general Brave Search API and Gemini were not part of this run.

## Release checks

The signed APK installed on the Android 15 test emulator matched the checksum above. The five successful tasks used six live NVIDIA requests in total. Earlier development runs also consumed requests.

- [Android instrumentation](../device-checks.txt) passed 32 checks. This separate regression suite uses test fixtures for chat responses.
- [Offline Brave](../brave.txt) passed 14 checks, [generation rules](../constraints.txt) passed nine and [game regression tests](../replay.txt) passed two.
- Vibe Coder repaired the draft locally, then passed eight interactions and eleven assertions at each of two widths in Android WebView. [Initial board](coder/game-390.png) and [win screen](coder/win-390.png) show the exported game opened independently in Brave.
- Patent Searcher used two live queries, compared seven abstracts and cited six records. The index is partial. Check the underlying publications before relying on the analysis.
- [PDF page 1](lead/page-1.png) and [page 2](lead/page-2.png) were rendered with the bundled PDF.js viewer. Android logged a Helvetica font warning during preview tests. Both pages rendered in Brave.
- [Activity log during development](../development/final-activity.png) shows a failed earlier draft being revised. The final tasks and durations are listed in the table above.

