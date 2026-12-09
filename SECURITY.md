# Security Policy

## Supported Versions

| Version | Supported |
|---------|-----------|
| 0.5.0   | :white_check_mark: |

## Reporting a Vulnerability

Please do not open public issues for security vulnerabilities. Email the maintainer with details including affected component, version, steps to reproduce, and potential impact. Allow up to 7 days for an initial response.

## Security Practices

- **No committed secrets.** `.env` and `data/*.db` are gitignored; `.env.example` provides the template.
- **No API keys baked into Docker images** — CI asserts the image contains no `LLM_API_KEY` and no `/app/.env`.
- **All LLM calls in tests are mocked** — no test reaches the network.
- **Dry-run mode** prints estimated token cost before any scoring run, preventing accidental spend.
- **Structured logging** via Python's `logging` module; no `print` statements in pipeline code.
- **Module boundaries** — extraction never touches SQLite; scoring never parses PDFs.

## Scope

EarningLens reads Indian earnings call transcripts and scores management credibility. It processes PDF documents you provide. It does not connect to brokerages, execute trades, or store personal financial data.