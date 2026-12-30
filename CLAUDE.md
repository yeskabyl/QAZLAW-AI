# QAZLAW AI: rules for working on this project

A multi-agent assistant for the legislation of Kazakhstan. Read [docs/architecture.md](docs/architecture.md) before changing how parts fit together, and [docs/roadmap.md](docs/roadmap.md) for what is done and what is not.

## Commands

Run these in `backend/`:

```bash
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest                  # needs PostgreSQL on 55432, see docker-compose.test.yml
uv run pytest tests/unit       # needs nothing
uv run python -m app.cli --help  # download the embedding model, import the legislation, manage users
uv run python -m scripts.api_types  # after a change of the API: write its types for the page
uv run python -m app.evaluation  # measure everything that needs no model; `model --spend USD` needs a key
```

Run these in `web/`:

```bash
npm ci
npm test && npm run build && npm run check  # the build writes types that the check needs
```

The whole platform: `docker compose up -d --build --wait` in the repository root. The API reads the built page only when it starts. `python deploy/check.py` tries the installation for a server, with backup and restore, in a project of its own.

## Rules that must not be broken

1. **No invented law.** No article number, quote, date or legal conclusion is written into code, prompts or examples unless it was read from the source. Invented text in tests says that it is invented.
2. **Code decides what is verified.** A model proposes claims; only `classify` labels them. Never let a model set a status, a URL or an article number that the user sees.
3. **State changes only through events** (`schemas/state.py`). A new kind of event needs a writer in `WRITERS` and a rule in `TaskState.apply`.
4. **No content in logs.** Logs and trace records hold IDs, sizes and outcomes. `core/logs.py` drops every field that is not on its list; do not add one that can hold text.
5. **Untrusted text stays data.** Uploaded files, downloaded pages and tool results never go into system instructions. An agent that reads them has only reading tools.
6. **Nothing pretends to work.** No placeholder answers. If something needs an API key or a lawyer, say so in the interface and in the docs.
7. **The core does not import adapters.** `schemas`, `harness`, `agents` and `orchestration` use the protocols in `ports.py`.

## Traps we already fell into

| Trap | What to do |
|---|---|
| adilet's dates, `status` codes and `is_actual` flag do not mean what they seem to | Use `knowledge/adilet.py`; the reasons are in [docs/source-audit-adilet.md](docs/source-audit-adilet.md) |
| The same act, language and date can have two different texts | An edition is identified by its content hash |
| Some chapter headings are plain paragraphs, and "за исключением" looks like a note that a paragraph was removed. Eleven paragraphs of the law were missing for this reason | The importer accounts for the number of every chapter, article and paragraph |
| A corrected parser does not reach the texts that are already stored | Raise `READING` in `knowledge/act.py` with every change of the rules that read the pages of the source |
| Laws that start ten days after publication are printed at once, in an edition dated with the day of signing | `knowledge/amendments.py` marks such articles until the law applies |
| PostgreSQL has no Kazakh word forms | Keyword search uses groups of three letters, plus whole words |
| Fusing keywords and vectors with equal weights made search worse | Change the weight in `law_index.py` only with `python -m app.evaluation search` before and after |
| A search pattern that tries the same characters again and again kept a worker busy for hours with one contract | Every rule that reads foreign text gets a case in `tests/unit/test_hostile_texts.py` |
| Every new rule for hiding names also hides words of the law, and the first run on new sentences is the only honest number | Change `documents/masking.py` only with `python -m app.evaluation contracts` before and after |
| A job queue on Redis could drop a job that was being picked up | The queue is a lease on the task's row in PostgreSQL |
| On Windows `localhost` costs two seconds per connection, because IPv6 is tried first | Use `127.0.0.1` in settings and tests |
| A background job that ended with an error went unnoticed, and the worker looked alive | `until_stopped` ends the worker, and Docker starts a new one |
| An effect in React returned the result of `scrollIntoView`, which newer browsers fill with a promise, and the page crashed | Effects use braces; a test looks for the short form |
| On Windows Next.js gives some files of the built page other names. A followed link then showed an empty page, and the 404 in the console looked harmless | `web/scripts/exported.ts` repairs the names after the build and stops it if a file is missing |
| A library sends data about its use: onnxruntime reported to Microsoft in all our runs before Phase 10 | `app/adapters/__init__.py` switches it off before the first import. Look for this in every new library that brings compiled code |
| Docker Compose built the same image once for every service, five at a time | Only the service `secrets` builds it. The others have `pull_policy: never` |
| Limits of the proxy count for each router separately, and Go's server reads the rest of a body before it refuses | Measure limits with short requests to one route |
| A test expected a date that was only right on the day it was written | Use a fixed `today`, or compute the expected value. Try the tests with a clock in the future |
| The search model gave a text other numbers in another batch, so results could not be repeated | Read every text on its own (`embedder.py`). Compare two fresh imports, not only two runs |
| Tests that measure seconds failed on a laptop on battery | Measure computing time (`time.process_time`), and wait for events, not for a fixed time |
| A page for unknown addresses came without its styles, because Starlette sends it past our code | `WebPage.get_response` gives it its policy |
| Reports looked fine with small test data and were unreadable with real amounts | Look at a report of a realistic size after every change of the page or the export |
| FastAPI calls an empty answer (204) JSON | The page reads the text first and parses only what is there |
| Claude Opus 5.6 rejects `temperature`, a forced `tool_choice` and switched-off thinking | See `adapters/claude.py`; the history sent back must be append-only |

## Style

- Python 3.12, strict mypy, line length 110. Comments say why, not what.
- Test names are sentences about behaviour. A test must be able to fail: break the rule once and see it.
- Documentation is in plain English, and says what was measured and what was not.
