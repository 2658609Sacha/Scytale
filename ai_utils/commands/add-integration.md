---
description: Add a new data source (extractor, transformer, mock and tests) to this project
argument-hint: <source name, e.g. zendesk>
---

Add an integration for **$ARGUMENTS** to this project. If no source name was given, ask for one first.

Use the lower-case name with underscores as `<source>` below.

## 1. Read before writing

Project files:
- `ai_utils/ARCHITECTURE.md` and `ai_utils/CONVENTIONS.md`. Follow both.
- `extract.py`, `transform.py`, `utils.py`, `main.py`, `integrations/__init__.py`, `integrations/mock.py`.
- The reference integrations: `integrations/github/` (extra calls per item, Link-header paging) and `integrations/jira/` (no extra calls, token paging, mock mode), with their tests.
- `ai_utils/examples/jira.md`, a completed spec.

Then read the API's current official documentation. Do not rely on memory for endpoints, parameters, paging or limits. If a page can't be read, look for the vendor's OpenAPI file. If something still can't be confirmed, say so in the spec.

## 2. Confirm the spec with the user

Fill in this table, linking the documentation page behind each API fact:

| Item | Value |
|---|---|
| What one report row represents | |
| List endpoint, and any limits on the query | |
| Authentication and environment variables | |
| Paging: how to get the next page, how the last page is signalled, maximum page size | |
| Rate limiting: status codes and headers | |
| Extra calls per item (`enrich`) | |
| Item id and `scope` folder | |
| Can items change after being saved? (sets `resume`) | |
| CLI options and defaults | |
| Report columns, with the source field or rule for each | |
| Sort order | |
| Edge cases: null fields, deleted users, time zones, unicode | |
| Not confirmed by the documentation | |

**Stop here.** Show the table, ask about anything ambiguous, and wait for approval.

## 3. Build

1. `integrations/<source>/extract.py`: a `BaseExtractor` subclass. Override only the hooks that differ.
2. `integrations/<source>/transform.py`: a `BaseTransformer` subclass. Put the rules in the module docstring, and any non-trivial rule in a pure function.
3. `integrations/<source>/mock_data/*.json` and `mock.py`: at least two pages of realistic, invented data covering the edge cases. Make the first response a rate limit, so the shared retry code runs. Add a `--mock` option.
4. `integrations/<source>/__init__.py`: export both classes.
5. Add one entry to `REGISTRY` in `integrations/__init__.py`.
6. Add the environment variables to `.env.example`, with placeholder values.
7. `tests/test_<source>.py`: see the list in `ai_utils/CONVENTIONS.md`.

Don't change `extract.py`, `transform.py` or `main.py` for one source's needs. If a hook is missing, explain why and ask first.

## 4. Verify

Run these and fix any problems:

```bash
python -m pytest -q
python main.py <source> --mock --output-dir output_check
python main.py <source> --mock --output-dir output_check --skip-extract
python main.py --help
```

Open the files under `output_check/<source>/` and check the row count, columns, null handling and time zones against the mock data. Then delete `output_check/`.

## 5. Document and report

Update `README.md` in place: a section for the source (setup, options, columns, limitations) and the project structure.

Finish with a short summary: files added, test results, and anything not confirmed or not tested against the live API. Don't commit or push unless asked.
