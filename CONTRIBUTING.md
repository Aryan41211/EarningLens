# Contributing to EarningLens

## How to contribute

1. Open an issue to discuss the change before writing code.
2. Fork the repo and create a branch from `main`.
3. Make your change, with tests.
4. Run the checks below.
5. Open a pull request against `main`.

## Development setup

```bash
git clone https://github.com/Aryan41211/EarningLens.git
cd EarningLens
pip install -e ".[dev,dashboard]"
cp .env.example .env
# Add your LLM API key to .env
earningslens-check-models
```

## Checks

```bash
# Tests (all LLM calls mocked)
pytest tests/ -v

# Type check
mypy src/

# Scripts compile
python -m compileall -q scripts/

# Console scripts start
earningslens-score --list-prompts
earningslens-ingest --dry-run
earningslens-score --dry-run
earningslens-aggregators --help

# Docker build
docker build -t earningslens:ci .
```

## Commit style

Use Conventional Commits: `feat(area): description`, `fix(area): description`, `docs(area): description`, `chore(deps): description`.

## Before you submit

- No uncommitted `.env` files or secrets.
- No uncommitted PDFs in `data/raw_pdfs/`.
- Every LLM call in tests must be mocked; `KNOWN_ISSUES.md` HIGH-1 enforces this.
- Quantitative claims (evaluation scores, token counts) must be reproducible from the pipeline.