# OpenChat improvement checkpoint (historical)

> Note: This document records a past milestone (Checkpoint 9 — 26 of 26 tasks completed). Current setup, test counts, and roadmap details live in [SETUP.md](SETUP.md), [ROADMAP.md](ROADMAP.md), and [CHANGELOG.md](CHANGELOG.md).

At Checkpoint 9, Linux verification recorded 48 backend tests and 10 Chromium tests passing, a clean `pip check`, offline search selecting 6 of 6 relevant sources versus 3 of 6 originally, Word/Excel/PowerPoint templates reopening cleanly, and PDF text recovered from offline Chromium output. Startup and tests use no paid project API calls.

Windows, a live Docker Engine, real providers, optional downloaded models, and OCR inside a provisioned container were flagged for independent verification. A real-engine Docker round-trip script is included under `verification/docker_roundtrip.py`.
