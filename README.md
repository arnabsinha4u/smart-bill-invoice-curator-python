# Smart Bill Invoice Curator Python

FastAPI + Jinja2 + HTMX port of the Smart Bill Invoice Curator reference app.

## Specifications

The product specification files for this project are maintained in the companion repository:

- Repository: https://github.com/arnabsinha4u/smart-bill-invoice-curator
- Spec root: https://github.com/arnabsinha4u/smart-bill-invoice-curator/tree/main/specs
- Experience flow: https://github.com/arnabsinha4u/smart-bill-invoice-curator/blob/main/specs/000-experience-flow/flow.md
- Dashboard insights: https://github.com/arnabsinha4u/smart-bill-invoice-curator/tree/main/specs/001-dashboard-insights
- Scan and intake: https://github.com/arnabsinha4u/smart-bill-invoice-curator/tree/main/specs/002-scan-and-intake
- Extraction review: https://github.com/arnabsinha4u/smart-bill-invoice-curator/tree/main/specs/003-extraction-review
- Bills and archive: https://github.com/arnabsinha4u/smart-bill-invoice-curator/tree/main/specs/004-bills-and-archive

Use the upstream `specs/` directory as the source of truth for requirements, clarifications, plans, tasks, and related data models. This repository contains the Python/FastAPI implementation.

## Setup

```bash
uv sync --extra dev
```

Copy `.env.example` if you want to enable app auth, Groq extraction, or a live Postgres connection.

## Run

```bash
uv run uvicorn app.main:app --reload
```

When `DATABASE_URL` is set, the app bootstraps the private `smart_bill_invoice_curator` schema, tables, indexes, trigger, and grants at startup. No migration step is required for an empty database.

## Checks

```bash
uv run ruff check .
uv run mypy
uv run pytest
```
