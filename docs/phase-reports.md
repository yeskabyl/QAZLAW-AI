# Phase reports

One section per phase of the [roadmap](roadmap.md): what works, how it was checked, and what was not checked. Newest first.

Two terms used below:

- **Scripted model:** a stand-in that plays the language model from a prepared script. It also checks every request the way the real API would. It shows that the code around the model works. It says nothing about the quality of answers.
- **Broken on purpose:** one rule in the code is removed or reversed in a throwaway copy, and the tests must fail. If they still pass, a test is missing.

## Phase 4: Legal knowledge import

**Works:** thirteen acts in Russian and Kazakh are imported from adilet.zan.kz: 2,749 articles per language in the current editions, and 183 earlier editions of the Civil and Labour Codes since January 2024. Every article keeps its section, chapter, notices, edition date and link. One command imports everything or brings it up to date, and the worker does the same once a day. If anything about a page is unexpected, the import of that act stops and the old edition stays.

**Checked:**

- A full import of the real texts into an empty database: 209 editions, 6,515 different article texts, 113 MB.
- A second import with the real command and the live site on 23 December 2026: all 26 current texts "unchanged", no new vectors, one minute.
- The parser read 377 editions: the 26 current texts and 351 earlier ones. Every article and chapter number is there or has an explanation.
- All 78 Russian notices were read one by one, and every one is classified correctly. The Kazakh ones are compared with them by code.
- The rule "an edition applies from its date" was tested on every change in 71 pairs of editions. It is wrong for laws that start ten days after publication, so the importer marks those articles until the day comes. The numbers and the remaining gaps are in the [source audit](source-audit-adilet.md).
- 47 rules broken on purpose. The tests caught 43 at once; new tests catch the other four.

**Not checked:**

- Computing all 8,267 vectors took 57 minutes on this laptop while other work was running. Nobody has measured it on a quiet machine.
- Five acts do not say in their text when they started to apply. For two of them another act does. For the other three the importer uses the oldest amended edition, so their real start may be earlier. The reasons are written next to each date in [acts.py](../backend/app/knowledge/acts.py).
- Nobody has compared the imported texts with the officially published ones. Every report says that only the official publication counts.

## Phase 3: Agents and skills

**Works:** nine agents and nine skills, connected and checked at startup. Each agent turns a typed input into a typed result, and code checks the result before it is accepted. The Fact Checker checks quotes, editions and dates in code first and asks the model only whether a quote supports the claim. A claim sent back for correction keeps its history, and a verdict counts only for the wording that was checked.

**Checked:**

- The configuration check refuses missing agents, unknown tools, and skills whose inputs an agent does not have.
- Every agent runs with the scripted model, with good results, bad results and corrections.
- 27 rules broken on purpose. The tests caught 25 at once. The other two led to new tests, which now catch them.

**Not checked:**

- **Answer quality, routing accuracy, tokens, cost and time.** They need a Claude API key. The 36 labelled requests for the routing test are ready in [routing.yaml](../datasets/evaluation/routing.yaml).
- The labels in that file come from an engineer. No lawyer and no native speaker has reviewed them.

## Phase 2: Agent harness

**Works:** the loop that runs a model agent, tools with permissions, limits, an append-only event log, trace, approvals, cancelling, and recovery after a crash.

**Checked:**

- Every kind of limit ends a run as "incomplete", never as "finished". A call whose worst case could pass a limit is not made.
- A model that never finishes, a hanging tool, a refusal and a broken reply all end in a defined way.
- A worker process was really killed in the middle of a task. Another one continued it and did not repeat finished steps.
- Two workers never hold the same task, and a worker that lost its task writes nothing more.
- Everything still works without Redis, only with a delay.
- 26 rules broken on purpose. The tests caught 22 at once; new tests catch the other four.

**Not checked:**

- A call to the real Claude API (no key).
- The rule "nothing from a document appears in a log" is tested for questions and tool results. Documents exist only from Phase 7 on.

**Changed against the plan:** the task queue is a lease on the task's row in PostgreSQL. The plan was SAQ, a queue on Redis, but it could drop a job that was just being picked up.

## Phase 1: Core infrastructure

**Works:** Docker Compose with PostgreSQL 18 and pgvector, Redis, API and worker; settings and secrets; migrations; logs that cannot contain content; health checks.

**Checked** on a Windows laptop with Docker Desktop:

- `docker compose up -d --build --wait` from the project folder: every service healthy. The containers run as an unprivileged user on a read-only file system, and no generated secret appears in any log. The data was still there after stopping and starting again.
- Migrations run up, down and up again, and produce exactly the tables that the code expects.
- A missing or wrong setting stops the start and is named in the message.
- gitleaks found no secrets, and actionlint found no mistakes in the CI file.
- A start from a fresh clone on another computer: the job "stack" in CI does it for every pull request.

**Good to know:** everyday tests on this laptop use a PostgreSQL 16 without Docker and a stand-in for Redis inside the test process. CI uses the real PostgreSQL 18 and Redis from `docker-compose.test.yml`.
