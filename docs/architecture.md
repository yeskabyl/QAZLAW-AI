# Architecture

**Status, 23 December 2026.** Phases 1 to 8 of the [roadmap](roadmap.md) are built and tested: from the infrastructure and the agent harness to the review of contracts and the web page. So far a scripted model has played the agents, because there is no API key. The [phase reports](phase-reports.md) say what was checked and what was not. Numbers marked *measured* come from real runs; limits and targets are my choices. "The specification" means the project brief that this design answers; it is not in the repository.

## 1. The main idea

A legal assistant does the most harm when it is wrong and sounds certain. So the design gives two jobs to two different parts of the system:

- **Models** read, compare and explain.
- **Code** decides what may be called verified.

Every statement about the law is a *claim*. It points to an article that was actually retrieved and quotes the exact words it relies on. Code checks that the article exists in our evidence, that the quote is in it, and that the text applied on the relevant date. Only then does a separate model call, which never sees the author's reasoning, judge whether the quote supports the claim. The citations in the final report (article number, quote and link) are filled in from the database, not typed by a model.

This is built to stop invented and outdated citations. It cannot stop every mistake: a correct quote can still be read wrongly, and search can miss a relevant article. That is why interpretations are labelled as such, and why every serious or uncertain risk comes with a question for a lawyer.

## 2. What was inspected

| Area | Finding | Consequence |
|---|---|---|
| `qazlaw-ai/` | Did not exist | New project, no migration |
| `university-rag-assistant/` | Its file loaders, error codes, embedder interface, retrieval metrics and dependency container are worth adapting | Reuse the ideas in Phases 1, 5 and 7 |
| The same project | Its language detection labels Kazakh as Russian, its search has no keyword part, and it cuts text by pages | Not reused |
| adilet.zan.kz | Dates, status codes and texts have traps | [Source audit](source-audit-adilet.md); the rules are in `app/knowledge/adilet.py` |
| This computer | PostgreSQL 18 already uses port 5432, without pgvector. Under 10 GB of disk is free. There is no Claude API key | Our database uses port 5433. Everything that needs a model is tested with a scripted one and reported as not measured |

## 3. Overview

```mermaid
flowchart LR
  user[Browser] -->|HTTPS and live events| api[API]
  api --> pg[(PostgreSQL + pgvector)]
  pg -->|tasks| worker[Worker: harness and agents]
  worker -->|events, results| pg
  api <-.->|wake-up signals| redis[(Redis)]
  redis <-.-> worker
  worker -->|approved, masked text| claude[Claude API]
  adilet[adilet.zan.kz] --> importer[Importer]
  importer --> pg
```

- **API** handles sign-in, uploads, tasks and live progress, and serves the web page. It never calls a model, so a slow model cannot block it. It does not even have the key: it learns from the worker's heartbeat whether a model is connected.
- **Worker** runs the harness and the agents. Several workers can run side by side.
- **Importer** checks the source on a schedule and stores new editions.
- **PostgreSQL** is the only permanent store and also the queue: a worker takes a task by writing a time-limited lease into its row. If the worker dies, the lease runs out and another one continues.
- **Redis** carries wake-up signals for live events and new tasks, rate limits and the worker's heartbeat. If it fails, nothing is lost and tasks still run, only with a delay of a few seconds.

The stack is the one you specified: Python 3.12, FastAPI, Pydantic, SQLAlchemy and Alembic, PyMuPDF and python-docx, Next.js with TypeScript and Tailwind, Docker Compose, pytest, Ruff and mypy. [Section 13](#13-main-decisions) explains the choices you left open.

## 4. How a request runs

### A legal question

1. The API stores the question with the **date whose law applies** (today, unless the user says otherwise) and queues it.
2. The Orchestrator classifies the request and proposes a plan. Code checks the plan: at most 12 steps, no loops, every claim passes the Fact Checker, writing comes last. After two invalid plans, a built-in plan for that type of request is used.
3. The Legal Researcher splits the request into legal issues and searches in Kazakh and Russian. The Retrieval Agent returns articles in the edition for the chosen date.
4. The Legal Analyst writes claims with quotes and lists assumptions and missing facts.
5. The Fact Checker tests every claim. Failed claims go back to their author with the reason, at most twice.
6. The Legal Writer arranges the surviving claims into a report.
7. A final gate in code blocks a report that uses a rejected claim, states law without a claim, mentions an article that no claim cites, or contains a link. The Writer gets the reasons and can correct its text, up to three times in all. After that, code lists the checked claims as they are, and the same gate looks at every line of that list.
8. The reader also sees words of the other agents, for example the explanation of a risk. When the report is opened, code replaces each of these texts with a notice if it names an article or a link that is neither cited nor printed in the law or the clause behind it.

**When something fails, the user still gets something honest:**

| What failed | What the user gets | Status |
|---|---|---|
| Nothing | The report | complete |
| A step ran out of time, tokens or attempts | The report, with a note about what is missing | partial |
| No claim survived, or the model does not answer | The articles closest to the question, without conclusions | partial |
| There is no API key | The same, and the report says that no model is connected | partial |
| The search does not work | A message that there is no answer, and why | failed |

A task is "complete" only if every step finished, every clause was reviewed, an article was found and nothing is left unconfirmed. Code decides this, and also decides who works again after a check.

### A contract

The same path, with these additions:

- At the upload only the type (by content) and the size are checked. The worker reads the file in a separate limited process, see [section 10](#10-security).
- Code splits the text into clauses. A number starts a clause only if it continues the numbering, so "3 working days" at the beginning of a line does not. Annexes count from one again. A text without numbers is split by paragraphs, and the report says so.
- Personal data is masked: `[PERSON_1]` stands for the same person everywhere, in every grammatical form. The user then approves sending exactly this text to the model provider. The file itself never leaves our storage.
- The original text and the list of what each placeholder stands for are stored encrypted with the document. The owner sees real names in the report. When the document is deleted, the report stays, with placeholders only.
- The Contract Reviewer returns a result **for every clause**. Code compares the list with the parser's list, so a clause cannot be skipped silently, whether by mistake or because of a hidden instruction in the file.
- The Compliance Agent compares clauses with the law and looks for missing provisions. The Risk Analyst rates only findings that passed the Fact Checker.
- The law is taken from the **day the contract was signed** (Civil Code art. 383). The user enters this date. If the contract itself begins with another one, the report points it out. Employment contracts may follow a different rule, which a lawyer should confirm before real use.
- The same article has an exception: a later law can say that it also covers earlier contracts. So code looks up every cited article again for today's date. If the wording has changed, the report says so and asks for a lawyer's check of which version applies.
- Without an API key, or if the user refuses to send the text, nothing leaves our storage. The report then shows the contract clause by clause with the two closest articles for each, and says that nobody has reviewed it.

### When conclusions conflict

- **Agents disagree:** the Fact Checker marks claims that cannot both be true and sends them back with the conflict described. Code decides whether there is another round: as long as a claim has problems and fewer than two rounds were used. If the conflict remains, the report shows both claims as disputed. The system never picks a winner silently.
- **Two laws disagree:** art. 12 of the Law "On Legal Acts" gives the order: the higher act wins, a code prevails over an ordinary law until the code itself is amended, and within one level the act that started to apply later wins. Code can work this out from the type and dates of each act. The result is still shown as an interpretation, with art. 12 as its basis.

## 5. Agents

All nine have their own identity, permissions, limits and trace. Each kind of result has fixed authors (`WRITERS` in `schemas/state.py`). Only the Retrieval Agent adds evidence and only the Fact Checker writes verdicts, so no agent can invent a source or approve its own work.

| Agent | Uses a model? | Job | Writes |
|---|---|---|---|
| Orchestrator | Plan yes, everything after it no | Classify, plan, delegate, decide on rework, publish after the gate | Plan; the report if the Writer has none |
| Legal Researcher | Yes | Settle the area of law, find the legal issues and the provisions that bear on them | Issues |
| Retrieval Agent | No, code | Search and exact article lookup in the right edition | Evidence |
| Legal Analyst | Yes | Apply provisions to the facts, name assumptions and gaps | Claims |
| Contract Reviewer | Parsing no, review yes | Review each clause on its own terms: obligations, unclear or unfair wording, contradictions between clauses | Clause reviews, findings |
| Compliance Agent | Yes | Compare clauses with the law, find missing provisions | Claims, findings |
| Fact Checker | Code first, then a model | Check citations, judge support, mark conflicts, send claims back | Verdicts |
| Risk Analyst | Yes | Rate severity and confidence separately, say what a lawyer should check | Risks |
| Legal Writer | Yes | Build the report in Russian, Kazakh or English | Report |

The specification asks both the Contract Reviewer and the Compliance Agent to compare clauses with the law. To avoid doing this twice, only the Compliance Agent does it.

Agents do not chat with each other. Four kinds of message exist: an assignment, a search query, a rework request and a result. The first three have fixed senders and receivers, and a result can only answer an earlier message. `AgentMessage` checks this.

## 6. Agent Harness

| Requirement | Design |
|---|---|
| **Runtime** | One loop runs every model agent: call, check why the model stopped, run tools, repeat until there is a typed result or a limit is reached. An agent is data (`AgentSpec`): role, model and effort, skills, tools, input and output types, budget, retries. |
| **Tools** | A call passes through a fixed sequence: is the tool on this agent's list, is the input valid, is approval needed, then time limit, output check, record. A failed tool returns an error to the model, never an empty result. |
| **Shared state** | An append-only list of events. The current state is the result of applying them in order. Nothing is edited in place, and two writers cannot overwrite each other. |
| **Control** | Limits on turns, tool calls, tokens and time, for each run and for the whole task. The limit is checked *before* a call with that call's worst case. A run stopped by a limit is reported as incomplete, not as finished. |
| **No deadlock, no endless talk** | Plans cannot contain loops, rework stops after two cycles, attempts after three, and every wait has a deadline. |
| **Cancel and resume** | Cancelling is checked before every call. After a crash, the worker replays the events and continues with the first unfinished step. |
| **Trace** | Each run, model call, tool call and wait is a timed record with tokens, attempts and outcome. Messages between agents are stored with it. The user can open the trace of their own request. |
| **Private logs** | Logs and trace records hold IDs, sizes and outcomes, never prompts or document text. Content is stored once, under access control, and referenced. |
| **Human approval** | An approval covers one action, one exact content (by hash) and one named recipient, and it expires. Changing the content cancels it. |

Four actions need approval:

- **Sending a document out.** This includes sending contract text to the model provider.
- **Changing an original contract.** There is no tool for this. Suggestions are separate text.
- **External actions.** There is no tool for these either. The platform cannot sign, file or contact anyone.
- **Treating an interpretation as settled.** The system never does this itself. A later version can record that a named lawyer confirmed it.

Before the application starts, `wiring_errors` checks the whole configuration. For example, an agent that reads uploaded text may hold only reading tools.

**Starting limits**

| | Question | Contract review |
|---|---|---|
| Input tokens | 250,000 | 600,000 |
| Output tokens | 50,000 | 100,000 |
| Highest cost at current Claude Opus 5.6 prices, cache included | about $2.25 | about $5.00 |
| Time, without waiting for approval | 10 minutes | 30 minutes |

Input that comes from the prompt cache counts as one twentieth, as in the price list. The output limits look high because every call reserves its worst case before it starts. These are ceilings I chose. Nothing has been measured, because there is no API key yet.

## 7. Skills

A skill is a folder with a `SKILL.md`: typed front matter (when to use it, inputs, output format, tools, what to do on errors) and instructions below it. Agents list skills by name, so one skill can serve several agents and be tested alone. The runtime picks the skills before a run starts, so instructions never change in the middle of a conversation.

| Skill | Used by |
|---|---|
| legal-research | Legal Researcher |
| legislation-retrieval | Legal Researcher, Compliance Agent |
| article-verification | Fact Checker |
| contract-parsing | Contract Reviewer |
| contract-risk-detection | Contract Reviewer |
| compliance-analysis | Compliance Agent |
| legal-citation | Legal Analyst, Compliance Agent |
| legal-report-generation | Legal Writer |
| uncertainty-assessment | Legal Analyst, Fact Checker, Risk Analyst |

A skill cannot give an agent a tool it is not allowed to use. Product skills live in `backend/app/skills`. The `.claude/skills` folder is separate and only helps developers.

## 8. Law index

**Import:** download, check status and language, split into sections, chapters and articles, read notices, account for every chapter and article number, cut into chunks, embed, then switch to the new edition in one database transaction. If any check fails, the old edition stays and the import is reported.

**Other sources:** gov.kz and the Reference Control Bank can be added later behind the same interface (`LegalSource`). The first version uses only Adilet.

**Versions:** each edition is kept. Chunks are stored by the hash of their text, so an article that did not change costs nothing in the next edition. We import the current editions of thirteen acts, plus editions since January 2024 for the Civil and Labour Codes. For an earlier date the answer is marked unconfirmed.

**Chunks:** an article of up to 2,000 characters is one chunk. A longer one is cut at its numbered paragraphs, and each piece keeps the article title.

**Search** has three parts:

1. An article that the question names by act and number is looked up exactly.
2. Everything else is ranked by meaning, using vectors. The Kazakh and the Russian text of an article are the same law, so the question is compared with both, and the mean of the two counts. The article comes back in the language that was asked for.
3. For a question in Kazakh or Russian, a keyword score is added: how much of the question's wording the article covers. Rare words count more. Words are compared by their groups of three letters, because PostgreSQL has no Kazakh word forms, and a word that is exactly the same counts in addition.

Each act is searched only in the edition for the chosen date.

**Which embedding model.** Measured on 220 Labour Code articles. The query is an article's title. The target is the same article in another language, or its text without the title in the same language. Each cell shows how often the right article came first / in the first five.

| Method | Kazakh → Russian | English → Russian | Kazakh → Kazakh | Time per chunk |
|---|---|---|---|---|
| Keywords: groups of three letters | 12% / 18% | under 1% | 64% / 86% | – |
| Vectors: e5-small, 118 MB | 55% / 81% | 62% / 90% | 59% / 82% | 38 ms |
| Vectors: e5-base, 279 MB | 59% / 86% | 81% / 96% | 56% / 81% | 84 ms |
| **Vectors: bge-m3, 568 MB** | **91% / 98%** | **92% / 99.5%** | **76% / 93%** | 236 ms |

Keywords cannot connect languages, so vectors are necessary, and bge-m3 (MIT licence, 8-bit version, on the CPU) is clearly better for Kazakh.

**Which combination.** Measured with the finished code on all thirteen acts, 2,749 articles. Each cell shows how often the right article was among the first five.

| Query | Cases per language | Vectors alone: Kazakh / Russian / English | With keywords, as built: Kazakh / Russian / English |
|---|---|---|---|
| Everyday question | 55 | 89.1% / 90.9% / 92.7% | 92.7% / **89.1%** / 92.7% |
| Title of an article | 200 | 99.5% / 100% / – | 99.5% / 100% / – |
| Words around a number | 100 | 45% / 32% / – | 58% / 56% / – |
| One rare word | 100 | 20% / 18% / – | 37% / 39% / – |

- **Keywords earn their place where vectors are weak:** numbers and rare words. The price is one everyday question in Russian that is no longer in the first five (49 of 55 instead of 50). We keep this visible instead of tuning the weight until the one question comes out right.
- **Comparing with both texts matters.** With the Russian text alone, a Kazakh title found its article in the first five in 87% of cases, with both texts in 96% (an experiment on the same acts, 400 titles).
- **The usual way to combine results, rank fusion with equal weights, made search worse** for every language pair in the first test: 54% instead of 98% for Kazakh → Russian.
- **Titles are easy,** because the title is part of the indexed text. The everyday questions are closer to real use, but they were written by an AI assistant that had read the articles, and the weight was chosen with the same questions. Real questions will probably do worse.

**Speed and memory** on a laptop CPU: a search takes 0.1–0.3 s. The first one after a start takes about ten seconds more, to load the model and to build the keyword index. The process then needs 1.4 GB of memory. Computing the vectors of all 8,267 different chunks took 57 minutes while other work was running; later updates only need the articles that changed.

Run it again with `python -m app.evaluation search`. The scripts behind the first table were throwaway and are not in the repository.

## 9. What the user sees

| Category in the specification | Label | When it is used |
|---|---|---|
| Verified legal fact | `verified_fact` | The quote is in the article, the text applied on that date, the Fact Checker confirmed support, and nothing conflicts with it |
| Interpretation | `interpretation` | A conclusion that rests on verified facts |
| Assumption | `assumption` | Something the user did not confirm |
| Missing information | `missing_information` | A fact needed for a better answer |
| Unverified or outdated source | `unconfirmed` | Any doubt about the edition, a notice, partial support, a conflict or a check not yet done. The reason is shown |
| – | `rejected` | Invented or contradicted. Kept in the trace, never shown as an answer |

A conclusion is never more certain than the claims it rests on. "Applied on that date" means that our copy of the source says so and was checked within the last seven days. Whether a provision applies to a particular case remains an interpretation.

A paragraph is only as certain as its weakest claim. The report is stored as sections that point to claims and evidence. The page and the Markdown file are both built from it, so every quote, article number, date and link comes from the database.

Quotes are always Kazakh or Russian. For an English report the translation is ours and is labelled unofficial. Every report also says that AI produced it, which art. 21 of the AI Law appears to require.

## 10. Security

| Threat | Protection | How it is tested |
|---|---|---|
| Hidden instructions in a contract or web page | Untrusted text never enters the system instructions. Agents that read it have only reading tools. Every clause needs a result | Phase 9: a set of contracts with injected instructions |
| Invented citation | Checked by code against retrieved evidence | Real citations altered on purpose; all are caught (`python -m app.evaluation citations`) |
| Contract text reaching others | Approval for each exact text; masking of ID and business numbers, bank accounts, phones, emails and names | Synthetic contracts with known personal data |
| Contract text in logs | Content by reference only | A unique marker in a contract is searched for in all logs, tables and files |
| Harmful file | Type checked by content, limits on size, pages and unpacked size, parsing in a separate limited process, encrypted storage under random names, deletion after 30 days | A set of broken and hostile files |
| Access to another user's documents | Every query is limited to the owner; other people's documents look like they do not exist | Two users on every endpoint. A test fails if a new endpoint was not tried by a stranger |
| Stolen session or forged request | Cookies that scripts cannot read, same-site rules, a request token, strong password hashing | Each rule was broken once on purpose, and a test noticed it. Phase 9 adds a review |
| Flooding and cost | Limits per user, per task and per day | Tests of each limit, with and without Redis. No load test yet |
| Unsafe or invented content in a report | Links and article numbers only from our database, for the words of every agent; no raw HTML | Each field that a model can fill was tried with an invented article and with a link |

**Masking is not perfect.** It finds everything with a fixed form reliably (numbers, accounts, phones, emails), names and addresses less so. On sentences that the rules had never seen it found 16 of 23 names, most of them rare on purpose, and 2 of 4 addresses. The rules were extended after that, so today's higher numbers say less. That is why the user reads the exact text before it is sent.

**The reading process is not a sandbox.** On Linux it has 1.5 GB of memory, one minute, no right to write files or to start other programs, and none of our settings or keys. It can still read what the worker can read, and it can use the network. On Windows, which is meant only for development, just the time is limited. A public installation should run it in a container of its own without a network.

**Before real users,** a lawyer has to look at two points. The Personal Data Law seems to require storage in Kazakhstan (art. 12), so production needs a server there. It also limits sending data abroad (art. 16), and the Claude API is abroad. In addition, Claude Opus 5.6 requires the provider to keep requests for 30 days.

## 11. API and interface

All paths below start with `/api/v1`. In development the complete description is at `/api/docs`.

| Endpoint | Purpose |
|---|---|
| `POST auth/login` · `POST auth/logout` · `GET auth/me` | Session |
| `POST chat` | Ask a question; returns a task |
| `POST documents/upload` · `GET documents` · `GET`, `DELETE documents/{id}` | Contracts |
| `POST documents/{id}/analyze` | Start a review; returns a task |
| `GET tasks` · `GET`, `DELETE tasks/{id}` | Status, active agents, steps, sources, how many statements passed the check |
| `GET tasks/{id}/events` | The same as live events (SSE) |
| `GET tasks/{id}/trace` · `GET tasks/{id}/contents/{ref}` | Every agent run, model call and tool call, and what went in and out |
| `POST tasks/{id}/cancel` | Stop a task |
| `GET`, `POST approvals/{id}` | The exact text that would be sent; approve or refuse |
| `GET reports/{id}` · `GET reports/{id}/markdown` | Final report |
| `GET status` · `GET laws` | Whether the agents can work, how fresh our copy of the law is, which acts it covers |

- **Sessions.** The browser holds a random secret in a cookie that scripts cannot read and that other sites cannot use. The database stores only its hash. A request that changes something also needs a token that only our page knows. A new password, a disabled account or signing out ends a session at once, on the server.
- **Accounts** are created on the command line by whoever runs the platform. There is no open registration, because every user can spend money on the model.
- **Limits.** Ten attempts to sign in per account in 15 minutes; per user 600 requests a minute, 30 tasks and 30 uploads an hour, five open tasks, and an amount of tokens per day. Redis counts them. While it is down, each process counts for itself.
- **Live progress.** Each event carries the whole task as it is now, not only the change. So after a lost connection the browser only has to connect again. The view is built from the same events as everything else about the task.
- **Errors** have one form and a fixed set of codes. The page translates the codes and does not compile while one has no text.

**The page** (Next.js, TypeScript, Tailwind) works in Russian, Kazakh and English. It is exported as plain files, and the API serves them, so there is one address, one cookie and no server that runs JavaScript. Its security policy allows scripts and data only from that address; its own small inline scripts are allowed one by one through their hashes. The types of the API are generated (`python -m scripts.api_types`), and a test fails when they are out of date.

What it shows: who works on the task and for how long, the articles found so far, how many statements passed the check, the text to approve, the report, and the complete record. In a report the evidence stands beside each statement: the article, the quote and, if something is not confirmed, the reason. A click opens the whole article with the quote marked. What the author of the report left out has its own section. So neither a careless model nor one that was tricked can hide a risk: only what the check rejected stays in the record alone.

## 12. Evaluation

| Metric | How it is measured |
|---|---|
| 1. Retrieval accuracy | Right article in the first 1, 5 and 10 results, per language |
| 2. Citation correctness | Share of final citations whose quote is in the cited article and edition |
| 3. Source freshness | Age of the last check; comparison of a sample with the live source |
| 4. Unsupported claims | How many deliberately altered claims the Fact Checker catches, and how many correct ones it wrongly stops |
| 5. Clause extraction | Number and text of every clause compared with invented contracts, each produced in up to five layouts. The same command counts how much personal data is hidden |
| 6. Risk consistency | Same contract, five runs: how often the risk level agrees |
| 7. Routing | Plan contains the expected agents for labelled requests |
| 8. Tool reliability | Success, retry and timeout rates from traces, plus injected failures |
| 9. Multilingual quality | The same question in three languages must rest on the same articles; people rate the text |
| 10. End-to-end success | The expected evidence is cited and nothing rejected is shown |

- **The golden set** holds questions with the articles that a correct answer must cite. The first one, 55 questions, is in `datasets/evaluation/retrieval.yaml`. `python -m app.evaluation` runs it.
- **Test data is labelled by origin:** real, altered real, synthetic, written by an engineer, or reviewed by a lawyer. Results are reported separately for each.
- **Adversarial cases** cover all seven types in the specification.
- **Comparison with one agent:** the same questions also go to a single agent with the same tools and budget. If nine agents are not better, the report will say so. This runs in Phase 6, while simplifying is still cheap.

## 13. Main decisions

| Decision | Why | Alternative, and when to reconsider |
|---|---|---|
| Our own orchestration engine | The harness you asked for already is a runtime with budgets, permissions and trace. We need a small acyclic plan and one bounded rework loop | LangGraph would add a second control layer and still lacks our permissions and budgets. Reconsider if plans must change while running |
| PostgreSQL with pgvector | One transaction switches an edition, and one query filters and ranks. 8,840 chunks do not need a special database | Qdrant, if the index grows past about 100,000 chunks and becomes slow |
| Own citation check | It also needs to check edition and date. The Claude citation feature cannot be combined with typed output | None planned |
| Hybrid search led by vectors | Measured on all acts: keywords help with numbers and rare words, equal weights hurt | A second model that re-ranks the first results, if real questions show that the right article is found but too low |
| Retrieval without a language model | Search is deterministic, faster, cheaper and testable | Add a model step if measured results need re-ranking |
| Fact Checker before risks, and a gate after the Writer | Risks should not be rated on wrong findings, and the Writer runs last, so its text needs a check too | None planned |
| Events as the only state | One record serves state, trace, live view, resume and audit | – |
| bge-m3 on our own CPU | Measured best for Kazakh, and embedding sends no text to anyone | A hosted model, if speed becomes a problem |
| Claude Opus 5.6 for every model agent at first | Quality first; one model makes problems easier to find | Cheaper models per agent, after measuring. Opus 5.5 if the 30-day retention is not acceptable |
| Direct Messages API | The harness must control every call and approval | Managed Agents would replace the harness |
| The page is a set of files that the API serves | One address, so no rules for other origins, and one process less to run and to protect | A server for Next.js, if pages must be found by search engines or be ready before scripts run |
| Own sessions in PostgreSQL | They can be ended at once. A signed token stays valid until it runs out | Sign-in through a company's own directory (OpenID Connect), if a company uses the platform |
| The queue is a lease on the task's row in PostgreSQL | One transaction stores a task and queues it, so none can get lost between two systems, and Redis may fail | The first plan was SAQ, a job queue on Redis. It could drop a job that was just being picked up. Reconsider a separate queue at hundreds of tasks per second |

## 14. Repository layout

This follows your suggested structure, with these changes:

- `app/ports.py` holds the interfaces to the outside world, so the core never imports a database or an HTTP client.
- `app/evaluation` holds the measurements, started with `python -m app.evaluation`. The data is outside the application, in `datasets/evaluation/`.
- `web/` holds the page. `backend/scripts` holds tools for developers that are not part of the image.
- `app/harness` contains the runtime and tool engine; `app/orchestration` contains planning, rework and the final gate. Folders appear when a phase fills them.

## 15. Known limits

- The index covers thirteen acts. Ministerial orders, court practice and Constitutional Court rulings are missing. The report says so.
- "In force" is not "applicable". Under art. 96 of the 2026 Constitution, older laws apply only as far as they do not contradict it.
- If search misses an article, no check notices it. Searching in two languages and listing open points reduces this but does not remove it.
- The wording of the Kazakh and Russian texts of an article is not compared. The importer compares only which articles exist and which conditions the publisher attaches.
- A law can apply to the past. Law 172-VIII of 15 March 2025, for example, changed five articles of the Civil Code from 1 January 2025. A question about February 2025 gets the text that was published at that time.
- Scanned contracts are recognised and refused with an explanation. There is no text recognition in the first version.
- No lawyer has reviewed this design or any test data.
