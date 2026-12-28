# Security Policy

## Reporting a vulnerability

If you discover a security issue in OpenChat (for example: local session bypass, path traversal, container escape, secret leakage, or XSS), please **do not open a public issue** with exploit details.

Instead, report it privately via GitHub Security Advisories (**Security → Advisories → Report a vulnerability**) on this repository.

Include:
- A concise description of the issue and potential impact
- Steps to reproduce or a minimal proof of concept
- Any affected files, endpoints, or versions

## Security practices

- Keep `backend/.env` and `backend/data/cloudflare-images.env` local and uncommitted.
- OpenChat is designed to bind to loopback (`127.0.0.1`, `localhost`, or `::1`). Do not expose the local server directly to untrusted networks.
- Treat uploaded files, web pages, and generated HTML/code outputs as untrusted data.
