# Contributing to OpenChat

Thank you for contributing!

## Development setup

1. Fork and clone the repository.
2. Create a virtual environment and install dependencies:
   - **Windows**: `setup.bat`
   - **Linux / macOS**: `./setup.sh`
3. Copy `backend/.env.example` to `backend/.env` and add your local API key only if you are testing live model calls. **Never commit `.env` files or API keys.**

## Running tests

All core tests run offline without paid API calls:

```sh
python -m unittest discover -s tests -q
python -m unittest discover -s android -p "test_*.py" -q
node OpenChat-Android/tests/constraints.test.cjs
```

## Pull requests

- Create a focused feature branch off `main`.
- Keep changes minimal and consistent with existing code style.
- Add or update tests when changing behavior.
- Fill out the PR template and confirm CI passes.
