# QAZLAW AI

A multi-agent assistant for the legislation of Kazakhstan. It answers legal questions and reviews contracts in Russian, Kazakh and English, with citations that are checked by code and link to the source.

It gives legal information, not legal advice, and does not replace a lawyer.

![A finding in a contract report: a probation of six months instead of three, and beside it the exact words of the law and the assumption behind it](docs/images/finding.png)

**[Look at a demo](https://yeskabyl.github.io/QAZLAW-AI/)** with four recorded reports. It has no server, so you cannot ask a question of your own there. For that, [start the platform](#start-it) on your computer.

*The picture shows a finding from an [example report](docs/examples/README.md) about an invented contract. An AI assistant played the agents by hand, and no lawyer has read it.*

> **Current state: everything runs from start to finish, but nobody has tested the answers with a real model.** The agent harness, the nine agents, the import of thirteen acts, the search, the review of contracts, the web page and the installation on a server are built and tested. No Claude API key was available, so a scripted model has played the agents in the tests. Without a key the platform finds the closest articles, also for every clause of a contract, and says that nobody has analysed them. The [phase reports](docs/phase-reports.md) say what was checked and what was not.

## The idea

A legal assistant does the most harm when it is wrong and sounds certain. So models read and explain, and code decides what may be called verified. Every statement about the law points to an article that was really retrieved and quotes the exact words it relies on. Code checks the quote, the edition and the date. A separate model call judges whether the quote supports the statement. The citations in a report come from the database, not from a model.

## Start it

You need Docker with 3 GB of free memory, and 5 GB on the disk.

```bash
docker compose up -d --build --wait
docker compose run --rm worker python -m app.cli download-model   # once: 590 MB
docker compose run --rm worker python -m app.cli import-laws      # once: hours, see below
docker compose run --rm worker python -m app.cli add-user you@example.com
```

Then open <http://127.0.0.1:8000> and sign in.

No setup is necessary: the first start creates random secrets. For answers and contract reviews, copy [.env.example](.env.example) to `.env`, enter a Claude API key and run the first command again. The file also lists the other settings.

There is no open registration, because every user can spend money on the model. `python -m app.cli --help` shows how to change a password and how to disable or remove a user.

The import reads thirteen acts in Russian and Kazakh from the official database, one request per second, and turns every article into numbers for the search on your own computer. **On a laptop this takes about two hours of full load.** The law of today comes first. The command says when you can use the platform, and then goes on with the editions of the past. You can interrupt it: the next run goes on from there. After that the worker asks the source once a day whether anything has changed. `python -m app.cli laws` shows what you have.

To measure the search, the citation checks, the reading of contracts and more (5 to 25 minutes on a laptop):

```bash
docker compose run --rm -v ./datasets:/datasets:ro worker python -m app.evaluation
```

What needs a language model is measured only with an API key and a limit on the money: add `model --spend 20` to this command to spend at most 20 dollars. [Section 12 of the architecture](docs/architecture.md#12-evaluation) shows the results so far.

To run it on a server that others can reach, with HTTPS, limits and backups, read the [deployment guide](docs/deployment.md).

## Work on it

You need [uv](https://docs.astral.sh/uv/). It downloads Python 3.12 if it is missing.

```bash
docker compose -f docker-compose.test.yml up -d --wait   # PostgreSQL and Redis for the tests
cd backend
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest
```

`uv run pytest tests/unit` needs no services.

The page needs [Node.js](https://nodejs.org) 24:

```bash
cd web
npm ci
npm test && npm run build && npm run check
```

The API serves what `npm run build` has written. The [demo](docs/deployment.md#the-demo-on-github-pages) is the same page, built with two variables. If you change the API, run `uv run python -m scripts.api_types` in `backend/`: it writes the types that the page uses.

`python deploy/check.py` tries the whole installation in Docker, from the first start to a backup that is brought back. It takes a few minutes, uses its own volumes and removes them afterwards.

If the project is in a OneDrive folder on Windows, keep the environment outside it. Otherwise OneDrive syncs thousands of files and may fail to link them. In PowerShell, before `uv sync`:

```powershell
$env:UV_PROJECT_ENVIRONMENT = "$HOME\.venvs\qazlaw-ai"
$env:UV_LINK_MODE = "copy"
```

## Documents

- [Example reports](docs/examples/README.md): what comes out, and how these examples were made
- [Architecture](docs/architecture.md): how the system works and why
- [Roadmap](docs/roadmap.md): ten phases and how we know each is done
- [Phase reports](docs/phase-reports.md): what was built, checked and not checked
- [Deployment](docs/deployment.md): a server, backups, updates, and what to clarify before real users come
- [Security review](docs/security-review.md): what was found and fixed, what was accepted, what was not tested
- [Source audit](docs/source-audit-adilet.md): what the official legal database really returns

## Sources and licence

Legal texts and edition data come from [adilet.zan.kz](https://adilet.zan.kz) (НЦПС «Әділет»). Always confirm the wording in an official publication.

The code is published under the [GNU AGPL v3](LICENSE): if you run a changed version for others, even over the internet, you must offer them its source code. One reason is PyMuPDF, which reads the PDF files and has the same licence.
