# Phase reports

One section per phase of the [roadmap](roadmap.md): what works, how it was checked, and what was not checked. Newest first.

Two terms used below:

- **Scripted model:** a stand-in that plays the language model from a prepared script. It also checks every request the way the real API would. It shows that the code around the model works. It says nothing about the quality of answers.
- **Broken on purpose:** one rule in the code is removed or reversed in a throwaway copy, and the tests must fail. If they still pass, a test is missing.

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

**Not checked:** a start from a fresh clone on another computer.

**Good to know:** everyday tests on this laptop use a PostgreSQL 16 without Docker and a stand-in for Redis inside the test process. CI uses the real PostgreSQL 18 and Redis from `docker-compose.test.yml`.
