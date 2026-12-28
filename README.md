# OpenChat AI | Research, Documents & Intelligent Agents

[![CI](https://github.com/Dev-Vishwaa/OpenChat/actions/workflows/ci.yml/badge.svg)](https://github.com/Dev-Vishwaa/OpenChat/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)

OpenChat is a locally hosted AI chat workspace with a browser interface, document and research tools, user-created custom bots, and an Android companion. The Python server runs on your machine (bound to loopback) and connects to your configured model providers.

## Features

- **Multi-model chat** — Connect to NVIDIA Nemotron by default, with optional Google Gemini support (`GEMINI_API_KEY`).
- **Custom bots (no pre-built clutter)** — Start clean and create your own bots with custom names, instructions, avatars, models, and optional per-bot API keys. Mention them with `@` in chat (multiple mentioned bots review in parallel and the first writes the final reply).
- **Projects & memory** — Organize conversations into projects and manage reusable notes.
- **Document & media generation** — Create and preview Word (`.docx`), Excel (`.xlsx`), PowerPoint (`.pptx`), PDF, and standalone web apps.
- **Web research & tool transparency** — Search the web, compare sources with inline citations, and follow live tool activity.
- **Local voice & Android companion** — Local dictation, text-to-speech, a USB-paired Android companion (`android/`), and a standalone Android app (`OpenChat-Android/`).

## Requirements

- 64-bit Python 3.12+ (tested with 3.12 and 3.14)
- An NVIDIA API key for the default Nemotron connection (optional: `GEMINI_API_KEY` for Google Gemini)
- Brave Browser for the desktop launcher
- Docker Desktop (or compatible engine) for sandboxed code execution and bot workspace services
- Node.js 20+ for JS tests and optional bot workspace runtime

The setup script installs Python dependencies and Playwright Chromium. See [SETUP.md](SETUP.md) for optional local tools and models.

## Get your free NVIDIA API key

1. Visit [NVIDIA Build](https://build.nvidia.com/) and sign in or create an account.
2. Find **Nemotron 3.5 Lightning** and select **Get API Key**.
3. Copy the key into `backend/.env` as shown below.

Keep your API keys private — never commit `backend/.env` or paste keys into issues or pull requests.

## Quick start

### Windows

```bat
setup.bat
copy backend\.env.example backend\.env
```

Edit `backend\.env` and set your key:

```dotenv
NEMOTRON_API_KEY=your_nvidia_api_key
```

Then start OpenChat:

```bat
start.bat
```

### Linux

```sh
./setup.sh
cp backend/.env.example backend/.env
```

Set `NEMOTRON_API_KEY` in `backend/.env`, then run:

```sh
./start.sh
```

The launcher opens the local OpenChat session in Brave when available and binds strictly to loopback (`127.0.0.1`, `localhost`, or `::1`).

## Creating your own bots

OpenChat ships with **no pre-built bots** so your sidebar stays clean:

- **Standalone Android (`OpenChat-Android/`)** — Open **Bots → Create your first bot** (or **Manage bots → Create bot**), give it a name, pick a mascot, write its instructions, and optionally set a dedicated provider, model, or API key.
- **Desktop (`frontend/` + `integrations/rakazo/`)** — Create custom bots in the paired **Bots** workspace, then invoke them directly in chat using `@YourBotName`.

## Project layout

| Path | Purpose |
| --- | --- |
| `backend/` | FastAPI server, model connections, tools, and session security |
| `frontend/` | Browser interface and static assets |
| `android/` | USB-tethered Android companion and connection helper |
| `OpenChat-Android/` | Standalone Android app source and tests |
| `integrations/rakazo/` | Optional local bot workspace integration |
| `tests/` | Automated Python unit tests (offline) |
| `verification/` | Browser rendering, Docker round-trip, and benchmark scripts |

## Tests

All core tests run offline with no paid API calls:

```sh
python -m unittest discover -s tests -q
python -m unittest discover -s android -p "test_*.py" -q
node OpenChat-Android/tests/constraints.test.cjs
```

Run `python run.py --check` to verify local dependencies (Chromium, Docker, speech package, and key status).

## Documentation

- [Setup and usage guide](SETUP.md)
- [Android companion guide](android/README.md)
- [Bot integration guide](integrations/rakazo/README.md)
- [Release notes](CHANGELOG.md)
- [Roadmap](ROADMAP.md)
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)

## License

Released under the [MIT License](LICENSE).
