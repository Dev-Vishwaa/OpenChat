# OpenChat AI | Research, Documents & Intelligent Agents

OpenChat is a locally hosted AI chat workspace with a browser interface, file tools, specialist bots and an Android companion. The Python server runs on your computer and connects to configured model providers for AI responses.

## Features

- Chat with NVIDIA Nemotron and select other configured models.
- Organize conversations into projects and work with personal notes.
- Create and preview Word, Excel, PowerPoint and PDF files.
- Search the web, compare sources and follow live tool activity.
- Use specialist bots, local dictation and text-to-speech features.
- Access the running desktop session from the Android companion over USB.

## Requirements

- 64-bit Python 3.12
- An NVIDIA API key for the default Nemotron connection
- Brave Browser for the desktop launcher
- Docker Desktop or a compatible Docker engine for container-based execution and bot features

The setup script installs Python dependencies and Playwright Chromium. Some optional features require additional local software or models. See [SETUP.md](SETUP.md) for details.

## Get your free NVIDIA API key

OpenChat needs an NVIDIA API key to connect to Nemotron by default. NVIDIA offers free serverless endpoints for development through NVIDIA Build. Availability and usage limits are set by NVIDIA.

1. Visit [NVIDIA Build](https://build.nvidia.com/) and sign in or create an NVIDIA account.
2. Find **Nemotron 3.5 Lightning** and select **Get API Key**.
3. Copy the generated key for the local configuration step below.

Keep your API key private. Never commit your `backend/.env` file or paste the key into a public issue.

## Quick start

### Windows

From the project folder, run:

```bat
setup.bat
copy backend\.env.example backend\.env
```

Open `backend/.env` in a text editor and set your key:

```dotenv
NEMOTRON_API_KEY=your_nvidia_api_key
```

Then run:

```bat
start.bat
```

### Linux

```sh
./setup.sh
cp backend/.env.example backend/.env
```

Set `NEMOTRON_API_KEY` in `backend/.env`, then start the application:

```sh
./start.sh
```

The launcher opens the local OpenChat session in Brave when available. Follow the terminal instructions if you need to open the browser manually.

## Project layout

| Path | Purpose |
| --- | --- |
| `backend/` | Python server, model connections and application tools |
| `frontend/` | Browser interface and assets |
| `android/` | Android companion and connection helper |
| `OpenChat-Android/` | Standalone Android project source |
| `integrations/` | Bot integration source |
| `tests/` | Automated tests |
| `verification/` | Browser and feature verification scripts |

## Tests

With the project virtual environment active, run the Python test suite from the project root:

```sh
python -m unittest discover -s tests -q
```

Additional browser and Docker checks are described in [SETUP.md](SETUP.md#verification). The Docker check requires a running local engine.

## Documentation

- [Setup and usage guide](SETUP.md)
- [Android companion guide](android/README.md)
- [Bot integration guide](integrations/rakazo/README.md)
- [Release notes](CHANGELOG.md)
- [Roadmap](ROADMAP.md)
