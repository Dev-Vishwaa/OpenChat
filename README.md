# OpenChat

OpenChat is a locally hosted chat application with a browser interface, project workspace and Android companion.

## Getting started

Use 64-bit Python 3.12. On Windows, run `setup.bat` followed by `start.bat`. On Linux, run `./setup.sh` followed by `./start.sh`.

See [SETUP.md](SETUP.md) for configuration and usage, and [android/README.md](android/README.md) for companion setup. Provider credentials belong in a local `backend/.env` file, copied from `backend/.env.example`.

## Project layout

- `backend/` — Python application
- `frontend/` — browser interface
- `android/` — Android companion and connection helper
- `integrations/` — integration source
- `tests/` — automated tests
- `verification/` — verification scripts
