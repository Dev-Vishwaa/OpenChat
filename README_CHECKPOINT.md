# OpenChat improvement checkpoint

Checkpoint 9 records 26 of 26 completed tasks.

See SETUP.md for startup instructions, ROADMAP.md for the task list and verification/run_009.md for verification.

Linux: 48 backend tests and 10 Chromium tests passed. The clean Python environment passed pip check. Offline search selected 6 of 6 relevant sources versus 3 of 6 for the original ordering. Word, Excel and PowerPoint templates reopened successfully, and text was recovered from the offline Chromium PDF. Startup and tests use no paid project API calls. See SETUP.md for commands.

Windows, a live Docker Engine, real providers, optional downloaded models and OCR inside a provisioned container still need independent verification. The Docker tests run here exercised simulated transfers and cleanup. A real-engine round-trip script is included.
