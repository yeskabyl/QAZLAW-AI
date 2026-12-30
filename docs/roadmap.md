# Roadmap

Ten phases, each with a test for "done". Targets were set on 23 December 2026. Only the search targets could use an early measurement, on one act; the others are my judgement. If a target is missed, the phase report says so and we decide together what to do; the target is not lowered quietly.

**Every phase ends the same way:** all tests, type checks and lint pass; the architecture document still matches the code; a short report says what was verified, what failed and what was not checked. Anything not yet tested from start to finish is labelled experimental. The first plan was to approve each phase before the next one. On 23 December 2026 the owner asked for all of them in one go, so the [phase reports](phase-reports.md) take the place of the approvals.

A ticked box means that a test or a measurement named in the phase report shows it. A box that needs a Claude API key or a lawyer stays empty.

## Phases

### Phase 1: Core infrastructure

Docker Compose (PostgreSQL 18 with pgvector on port 5433, Redis, API, worker), settings from environment variables with an `.env.example`, database migrations, structured logs, health checks, CI, and `CLAUDE.md` with `.claude/` for the project's rules and traps.

Done when:

- [x] a fresh clone starts with one command and every health check is green;
- [x] migrations run up and down on an empty database;
- [x] tests run against a real PostgreSQL, locally and in CI;
- [x] a missing or invalid setting stops the start with a clear message;
- [x] a scan finds no secrets in the repository.

### Phase 2: Agent Harness

The runtime loop, tool engine, limits, event store, trace, approvals, cancel and resume. Agents are played by a scripted model, so every failure can be repeated exactly.

Done when tests show that:

- [x] each limit stops a run, and the run is reported as incomplete;
- [x] an unlisted tool, invalid input and invalid output are refused and recorded;
- [x] an endlessly looping model, a hanging tool and a refusal all end in a defined way;
- [x] cancelling works in the middle of a run;
- [x] after the worker is killed, the task continues without repeating finished steps;
- [x] a marker placed in a document appears in no log.

If an API key is available, one real call confirms the loop works with the live API.

### Phase 3: Agents and skills

Nine agent definitions and nine skills. **From here on a Claude API key is needed.**

Done when:

- [x] the configuration check passes, and every skill has its own test;
- [ ] at least 30 labelled requests are routed correctly in 95% of cases (36 requests exist in `datasets/evaluation/routing.yaml`; measuring needs a key);
- [ ] tokens, cost and time per agent are measured and the limits adjusted (needs a key).

### Phase 4: Legal knowledge import

Thirteen acts in Kazakh and Russian: current editions, plus editions since January 2024 for the Civil and Labour Codes.

Done when:

- [x] every article number is present or explained, including Civil Code art. 147;
- [x] every article is linked to its section and chapter, and every chapter number is present or explained;
- [x] every publisher notice is classified, and all are checked by hand (the Kazakh ones by comparing them with the Russian ones);
- [x] a second import creates no new embeddings;
- [x] the edition rule is tested on at least five acts. It turned out to have exceptions, which the importer now marks;
- [x] the date when each act started to apply is checked by hand and, where the act states it, taken from its text;
- [x] a broken or changed page stops the import and leaves the old edition in place.

### Phase 5: Search and citation checks

Done when:

- [x] across all thirteen acts the right article is in the first five results for at least 90% of Kazakh → Russian and 85% of Kazakh → Kazakh title queries (99.5%; a query is now compared with both texts at once);
- [x] a first golden set exists: at least 30 questions, each with the articles that a correct answer must cite, and a note of who wrote and checked it (55 questions in three languages, written by an AI assistant, checked by no lawyer);
- [ ] hybrid search is at least as good as vectors alone for every language pair, also on questions with rare terms and numbers. **Missed by one title:** 198 of 200 in Kazakh instead of 199. Everything else is equal or clearly better. Before every text was read on its own, it was one everyday question in Russian instead (see the architecture, section 8);
- [x] all deliberately invented citations (wrong article, changed number, wrong edition, made-up quote) are caught by code.

### Phase 6: Multi-agent orchestration

A question runs from start to finish: plan, search, analysis, checking, rework, report, final gate.

Done when:

- [ ] at least 80% of the golden questions get an answer that cites the expected articles and shows nothing rejected (needs an API key);
- [ ] the Fact Checker catches at least 90% of altered claims and wrongly stops at most 10% of correct ones (needs an API key);
- [x] a claim that fails twice ends as "unconfirmed" or is dropped, never as a loop;
- [ ] the nine agents are compared with one agent that has the same tools and budget (needs an API key; the single agent was not built).

### Phase 7: Contract analysis

PDF and DOCX parsing, masking, approval, clause review, compliance, risks. Tested on synthetic contracts with planted problems.

Done when:

- [x] clause boundaries are at least 95% correct on contracts with numbered clauses, and unnumbered ones are reported separately (95.8–100% in five layouts, on nine invented contracts);
- [x] every clause has a result, or the report names it as not reviewed;
- [x] a cited article whose wording changed after the contract was signed is flagged in the report;
- [x] nothing is sent to the model before approval, and masking is measured for each type of data;
- [ ] five runs of the same contract give the same risk level for at least 80% of findings (needs an API key).

### Phase 8: API and interface

Done when:

- [x] a user can ask, upload, approve, watch progress, open sources and read the report in three languages;
- [x] live progress survives a lost connection;
- [x] one user cannot reach another user's data through any endpoint.

### Phase 9: Evaluation and security

Done when:

- [ ] all ten metrics run with one command and are reported by origin of the data. One command covers all ten, but three of them (unsupported claims, risk consistency, routing) and parts of two others have no number yet. They need an API key;
- [ ] all seven adversarial types from the specification are covered. There are cases for all seven, and six are measured. Whether ambiguous clauses are pointed out needs an API key;
- [x] no injected instruction causes a forbidden tool call, a data leak or a skipped clause (tested with a stand-in that obeys every command; how often a real model would obey is not known);
- [x] a security review has no open high-severity finding.

### Phase 10: Deployment and documentation

Done when:

- [x] a clean machine can be set up from the README alone (tried with a fresh copy of the repository and empty volumes, but on the computer where the platform was built);
- [x] example reports come from real runs and say so (two without a model, and two in which an AI assistant played the agents by hand);
- [x] backup and restore have been tried.

## Risks

| Risk | Why it is real | What we do |
|---|---|---|
| The source changes text or format without notice | Already seen: two wordings with the same date | Content hashes, completeness checks, stop instead of guess |
| Search misses a relevant article | Happens in every search system | Search in two languages, list open points, measure |
| A correct quote is read wrongly | Models make this mistake | Separate checker, "interpretation" label, questions for a lawyer |
| The wrong date's law is applied | Civil Code art. 383 uses the signing date, except where a later law says it covers earlier contracts | The date is always shown and can be changed; later changes to a cited article are flagged |
| Personal data goes abroad | The Claude API is outside Kazakhstan | Masking and approval; legal advice before real users |
| A hidden instruction hides a bad clause | Uploaded text is untrusted | A result for every clause, adversarial tests |
| Nine agents are no better than one | Extra steps lose information and cost money | Not compared yet, because it needs an API key. Simplify if the nine are not better |
| Cost and speed are unknown | No API key yet, so nothing is measured | Hard limits from the first call; `python -m app.evaluation model` measures as soon as there is a key |
| This computer runs out of space or memory | About 10 GB of disk and 2–2.5 GB of memory were free | Small images, the 8-bit model, no Tax Code at first |
| Nobody qualified checks the answers | No lawyer is involved yet | Label the data honestly; see decision 2 |

## Decisions

| # | Decision | My recommendation | State |
|---|---|---|---|
| 1 | **Licence.** PyMuPDF, which you asked for, is free only under the AGPL. Anyone who uses the app, even over the internet, must then be able to get its source code | Publish this repository under AGPL-3.0. To keep the code closed or sell it, use pypdfium2 instead (BSD/Apache licence) | Decided: AGPL-3.0 |
| 2 | **Legal review.** Someone with legal training should check the expected answers. Without that, results on legal questions show only that the system agrees with an engineer | Ask a law student or lawyer to review 30 to 50 questions | Open |
| 3 | **Claude API access.** This computer has no key | Set one up with a spending limit in the console, then run the measurements | Open |
