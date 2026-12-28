<div align="center">

# OpenChat AI

**A local-first AI workspace for research, real document generation, custom bots, and Android — with zero cloud lock-in.**

[![CI](https://github.com/Dev-Vishwaa/OpenChat/actions/workflows/ci.yml/badge.svg)](https://github.com/Dev-Vishwaa/OpenChat/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Dev-Vishwaa/OpenChat?label=APK%20release&color=0ea5e9)](https://github.com/Dev-Vishwaa/OpenChat/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)

<p>
  <img src="docs/screenshots/theme-turquoise.png" alt="OpenChat Turquoise theme" width="230" />
  <img src="docs/screenshots/theme-pink.png" alt="OpenChat Blue & Pink theme" width="230" />
  <img src="docs/screenshots/theme-amber.png" alt="OpenChat Orange & Amber theme" width="230" />
</p>

[Quick Start](#quick-start) · [Download Android APK](https://github.com/Dev-Vishwaa/OpenChat/releases/latest) · [Custom Bots](#create-your-own-bots) · [Docs](#documentation)

</div>

---

## Why OpenChat?

Most AI chat wrappers stop at text. OpenChat gives you a private, loopback-bound desktop workspace (plus Android support) that actually researches, builds, and exports real deliverables:

- **Real files, not markdown walls** — Generate and preview editable **Word (`.docx`)**, **Excel (`.xlsx`)**, **PowerPoint (`.pptx`)**, **PDF**, and standalone **HTML/JS web apps**.
- **Deep web research with inline citations** — Run multi-query searches, compare sources, and inspect live tool activity as it happens.
- **Zero-clutter custom bots** — No pre-built bots cluttering your sidebar. Create your own with custom names, instructions, models, avatars, and optional per-bot API keys — then `@mention` up to five to review in parallel.
- **Free to start** — Connects to **NVIDIA Nemotron 3.5 Lightning** by default via NVIDIA Build's free serverless API, with optional **Google Gemini** (`GEMINI_API_KEY`).
- **Private & loopback-only** — Runs on `127.0.0.1`, keeps `.env` and provider keys off the frontend, redacts secrets from logs and streamed text, and runs custom scripts inside disposable Docker sandboxes.
- **Desktop + Android** — Use the full browser app on Windows/Linux, pair a phone over USB with the signed [Companion APK](https://github.com/Dev-Vishwaa/OpenChat/releases/latest), or build the standalone Android app in `OpenChat-Android/`.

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
3. Copy the key into `backend/.env` (never commit `.env` or paste keys into public issues).

## Quick start

### Windows

```bat
setup.bat
copy backend\.env.example backend\.env
```

Add your key to `backend\.env`:

```dotenv
NEMOTRON_API_KEY=your_nvidia_api_key
```

Launch:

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

The launcher opens OpenChat in Brave when available and binds strictly to loopback (`127.0.0.1`, `localhost`, or `::1`).

## Android companion APK

Download the signed companion APK and its checksum from **[GitHub Releases](https://github.com/Dev-Vishwaa/OpenChat/releases/latest)**:

- [`OpenChat.apk`](https://github.com/Dev-Vishwaa/OpenChat/releases/latest/download/OpenChat.apk)
- [`OpenChat.apk.sha256`](https://github.com/Dev-Vishwaa/OpenChat/releases/latest/download/OpenChat.apk.sha256)

Place `OpenChat.apk` in the repo root and follow [android/README.md](android/README.md) to pair over USB.

## Create your own bots

OpenChat ships with **no pre-built bots** so you build only the assistants you actually want:

- **Standalone Android (`OpenChat-Android/`)** — Open **Bots → Create your first bot** (or **Manage bots → Create bot**), set a name, mascot, instructions, and optional dedicated model/API key.
- **Desktop (`frontend/` + `integrations/rakazo/`)** — Create custom bots in the paired **Bots** workspace and mention them with `@YourBotName` right inside main chat.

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
| `docs/screenshots/` | Theme preview screenshots |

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
- [Standalone Android guide](OpenChat-Android/README.md)
- [Bot integration guide](integrations/rakazo/README.md)
- [Release notes](CHANGELOG.md)
- [Roadmap](ROADMAP.md)
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)

## Contributing & License

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).  
Released under the [MIT License](LICENSE).

<div align="center">
<sub>If OpenChat is useful to you, consider giving the repo a ⭐ so others can find it!</sub>
</div>
