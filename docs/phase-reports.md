# Phase reports

One section per phase of the [roadmap](roadmap.md): what works, how it was checked, and what was not checked. Newest first.

Two terms used below:

- **Scripted model:** a stand-in that plays the language model from a prepared script. It also checks every request the way the real API would. It shows that the code around the model works. It says nothing about the quality of answers.
- **Broken on purpose:** one rule in the code is removed or reversed in a throwaway copy, and the tests must fail. If they still pass, a test is missing.

## Phase 10: Deployment and documentation

**Works:** with one more file the same platform runs on a server: behind a proxy with HTTPS, with limits for each network address, and with uploaded files read in a container without a network. One command saves everything, another brings it back into an empty installation. The [deployment guide](deployment.md) leads through it. Four [example reports](examples/README.md) show what comes out, and a [demo](https://yeskabyl.github.io/QAZLAW-AI/) shows them in the page itself. The demo has no server: it reads recorded answers of the API.

**Checked:**

- `python deploy/check.py` starts a server on this computer and tries all of it: HTTPS, the limits, a Word and a PDF contract, a reader that is away for a while, a backup, the loss of everything, a damaged backup, a wrong key, and the way back. It takes about three minutes, and the CI repeats it with every pull request.
- The README, step by step, with a fresh copy of the repository and empty volumes: the start, the model, the import, a user, and in the browser a question in Kazakh and a contract in English. The import needed just under two hours. In between it was cut off, the laptop was restarted three days later, and the platform was updated; it went on where it had stopped. In the end all 209 editions had exactly the same articles as in the development database.
- The whole [evaluation](architecture.md#12-evaluation) in that installation, in five minutes with the charger connected. Two targets were missed. The search does not find the article that contradicts 4 of 12 false assumptions, as before. And 25 of 26 texts were checked within 48 hours instead of all, because the source went back to an older text of one act. The Russian everyday questions, which had missed their target by one question in Phase 5, now reach it by one. That is chance and no better search.
- Two complete reviews with realistic answers, a question in Russian and a contract in English. An AI assistant played all agents by hand. Every quote was accepted at the first attempt, and nine of 50 statements were sent back and corrected. This showed that the parts fit together with real amounts of text. It says nothing about a real model.
- The last night of the year, when the source began to show the law of 1 January. The platform took over a future edition without using it too early, and refused an act for which the source had gone back to an older text. The three articles that change were exactly those that our other language version had announced. The [source audit](source-audit-adilet.md#the-night-before-1-january-2027) has the details.
- The tests with the clock set 10 and 400 days ahead, and on a laptop on battery.
- Live progress through a real Redis and through the proxy, for more than five minutes in one connection. Phase 8 had left this open.
- 47 rules broken on purpose. All are caught, four of them only since tests were added.
- The demo, built as for GitHub Pages: all pages in three languages, on a wide and a narrow screen, a wrong address, and the download of a report. Then the same at its public address, where all 141 recorded files are the ones in the repository.

**Mistakes of earlier phases that came to light.** All are fixed, and those in the program have tests:

- **onnxruntime, which runs the search model, sent data about its use to Microsoft** in all our runs since Phase 4. The [security review](security-review.md#what-a-server-on-the-internet-needs-in-addition) has the details.
- **A report of a realistic size could hardly be read.** The page was 36,000 pixels tall, because it repeated every quote beside every paragraph. The exported file did not say what a conclusion rests on. Small test data had hidden both.
- **Which articles the search found depended a little on chance.** The 8-bit search model rounds a batch of texts as a whole, so the numbers for one passage depended on the passages that were read beside it. Two imports of the same law put a right article beside 28 and 25 of 40 clauses. Now every text is read on its own. The same text gave exactly the same numbers on Windows and on Linux.
- **The page could hide a statement:** a paragraph was left out when the finding below it said the same, although it could name more evidence.
- Beside a clause of a contract the page named the closest articles without a warning if their edition was newer than the chosen date. The warning stood only at the end and in the opened article.
- The page with the laws called an edition of tomorrow the current one. And if the source took a text back, the report said that a later edition existed.
- An unknown address showed a page without styles that said "Loading..." for ever.
- The import finished one act with all its past before it began with the next. So the search knew only a few acts for most of the time.
- The README promised an import of "about an hour". It takes about two on this laptop.
- A test passed only on the day it was written. Twelve others failed on battery, because they measured time by the clock.
- Docker built the same image five times at once.
- The trial of the server had run only on Windows. Its first run on Linux, in the CI, passed every step and then could not delete its own backups, because there they belong to `root`. A container deletes them now, and the deployment guide mentions the owner.

**Not checked:**

- A certificate from Let's Encrypt and a real domain, because there was no server.
- Visitors with IPv6 and many users at the same time.
- An installation on a computer that never had Docker. The trial used a fresh copy of the repository with empty volumes, but on the computer where the platform was built.
- Everything that needs a real model or a lawyer, as before.

## Phase 9: Evaluation and security

**Works:** one command, `python -m app.evaluation`, measures the platform on the real legislation. It covers the ten metrics and the seven kinds of misleading input from the specification and says for each number where its data comes from. What needs a language model runs with the same command, but only with an API key and a limit in dollars. Reports now also point out what code alone can see: blanks, references that lead nowhere, articles that do not exist, and sentences that speak to a program.

**Checked:**

- Everything that needs no model. The tables are in [section 12 of the architecture](architecture.md#12-evaluation).
- What happens if a model obeys a contract in everything, in every role: no tool runs that an agent does not have, nothing is approved or sent, no clause disappears, and no link, article number or quote of the attacker reaches the reader. What code cannot prevent is listed in the [security review](security-review.md).
- The security review found three weaknesses of high severity, two of medium and four of low. All nine are fixed.
- 34 texts that were made to be slow, up to 120,000 characters long. Each is read within seconds.
- All 79 Python packages and all packages of the page were compared with the lists of known weaknesses. Nothing was found, and the CI repeats it.
- 148 rules broken on purpose, also in the measuring code. All are caught, 41 of them only since tests were added.

**Mistakes of earlier phases that came to light.** All are fixed and have tests:

- **Eleven paragraphs of the law were missing,** among them a part of Civil Code art. 282. The parser had taken "за исключением" ("except") for a note that a paragraph was removed. Phase 4 had said that every article is complete, but only the numbers of articles had been checked. Now paragraphs are counted as well.
- **The label "checked against the law" stood at words that nobody had checked:** the Writer's own version of a checked statement. Such a paragraph now only says what it is based on, and the checked statement stands beside it.
- **One contract could keep a worker busy for hours.**
- **A part of a company's name stayed readable** if another company's name began in the same way.
- **In builds made on Windows a followed link led to an empty page.** The browser had reported missing files before, and I had taken that for harmless.

**Missed targets:**

- For 4 of 12 requests with a false assumption the report does not show the article that contradicts it. The target was 90%.
- Search in Russian still misses its target from Phase 5 by one question.

Two numbers have no target but are weak: a right article stands beside only 70% of the clauses, and only 2 of 20 new sentences that speak to a program are noticed.

**Not checked:**

- **Everything that a real model does:** unsupported claims, risk levels, routing, the quality of answers, and the comparison of nine agents with one. The last one was not built.
- Whether the expected answers are right. An AI assistant wrote them after reading the articles, and no lawyer has looked at them.
- The security of the platform by somebody else. The review was done by the same AI assistant that wrote the code.
- The platform under load.

## Phase 8: API and interface

**Works:** a user signs in, asks a question or uploads a contract, sees exactly what would be sent to the model and decides. The page then shows who is working on the task, and in the end the report, with the evidence beside each statement. Every step can be opened, with what went into it and what came out. It works in Russian, Kazakh and English and on a phone. One address serves the page and the API.

**Checked:**

- Over real HTTP with the real database: every route refuses visitors without a session, and every change is refused without the token of the page or from another website. A second user gets "not found" for everything that belongs to the first. A test fails when a new route has not been tried by a stranger.
- A review from the upload to the Markdown file with the scripted model, which also invents a quote. The quote appears nowhere in the report, and its statement is marked as unconfirmed.
- In the browser, with the scripted model and without one: questions, contracts, approving, refusing, stopping, deleting, printing, a narrow screen, signing in and out. The API was stopped during a task and started again: the page said that the connection was lost and then went on by itself.
- The page marks exactly the quotes that the server accepts. Both are tested with one list.
- Lighthouse gives a finished report 100 points for accessibility.
- 59 rules broken on purpose. All are caught, eight of them only since tests were added or repaired. One of these tests could not fail at all: it waited for an `OSError`, and in Python running out of time is one too.

**Mistakes that only using the page has shown.** Each has a test now:

- The author of a report could hide a risk by not mentioning it. The page had a section for such findings, but the server never sent them.
- The final gate read only the author's text. The explanations that other agents write could have named an invented article. Now code checks every text that a model wrote before it is shown.
- Deleting a task showed an error although it had worked, because the server called its empty answer JSON.
- A lost Redis stopped the worker's heartbeat for good.

**Not checked:**

- Live progress through a real Redis. The stand-in on this computer passes no messages, so the page got its news by asking every two seconds.
- Other browsers than Chrome, and a screen reader.
- The Kazakh texts of the page. No native speaker has read them.
- Many users at the same time.

## Phase 7: Contract analysis

**Works:** a PDF or Word contract is stored encrypted, read in a separate process, split into clauses and masked. The owner sees exactly what would be sent to the model and decides. After a yes, the agents review it clause by clause. After a no, or without an API key, the report shows the clauses with the two closest articles for each. Articles that have changed since the signing are marked. When the document is deleted, the report keeps only placeholders.

**Checked:**

- Clause boundaries on nine invented contracts in up to five layouts, read from real files. Word: 100% of 263 clauses. PDF: 96.2% of 130 with page headers, 95.8% of 24 in two columns. In a one-page PDF a header cannot be told from the text, which explains the misses. A contract without numbers: 11 of 12 paragraphs.
- A real run of the worker on the imported legislation, without a key: an employment contract as Word and as PDF. 24 clauses took 14 seconds, or 30 with the start of the search model. For the date of signing in March 2025 the report names six articles that have changed since.
- With the scripted model: no request before the approval, and afterwards exactly the text that was shown.
- A name, an ID number and a unique word from a contract are searched for in all tables, all stored files, all logs and all requests to the model. The name and the number are in none of them. The word is only in the requests, as it should be.
- Broken files, macros, passwords, a small file that unpacks to a huge one, hidden text, open changes, scans and wrong letters.
- 43 rules broken on purpose. All are caught, three of them only since new tests were added.

**How well personal data is hidden.** All sentences are invented. The first run is what a new contract can expect; the last column shows the state after the rules were extended with these very sentences.

| Test data | Kind | First run | Now |
|---|---|---|---|
| Nine contracts, known while the rules were written | all | – | 95 of 95 |
| First set of sentences | names | 17 of 26 | 26 of 26 |
| | addresses | 2 of 3 | 3 of 3 |
| Second set, with rare names on purpose | names | 16 of 23 | 22 of 23 |
| | addresses | 2 of 4 | 4 of 4 |
| | companies | 3 of 3 | 3 of 3 |
| | numbers, phones, emails | 7 of 7 | 7 of 7 |

The opposite mistake is rare: in 99.7% of 7,069 passages of the real legislation, which names no private persons, nothing is hidden.

**Not checked:**

- **Real contracts.** We have none, and downloading other people's contracts did not seem right without asking.
- **Whether the review is good.** That needs an API key, and then a lawyer. The same goes for the stability of risk levels over five runs.
- The limits of the reading process on Linux are tested only by the automatic checks on GitHub, because development happens on Windows.

## Phase 6: Multi-agent orchestration

**Works:** a question runs from start to finish: plan, search, analysis, checks, rework, report, final gate. The worker takes tasks from the queue and continues after a crash. Code decides who works again after a check, what is published and how the task ends. The report can be read as a page or as a Markdown file in Russian, Kazakh and English. Each statement comes with its label, quote, article, edition and link.

Without an API key the platform already does something useful. It finds the closest articles for the chosen date and says clearly that nobody has analysed them.

**Checked:**

- Whole tasks with the scripted model, including models that invent quotes, ignore corrections, refuse to answer, run into limits or write an article number that no claim cites. None of it reaches the report.
- A real run of the worker without a key on the imported legislation: four questions in three languages, one of them about the law of February 2024. Each report has the right article in first place, with the right edition.
- The same path in the test database, with and without the scripted model, and with a database that goes away in between.
- 27 rules broken on purpose. All are caught, two of them only since new tests were added.

**Changed after the real run:** without Redis every event cost four seconds, because each signal waited for the connection. Now a failed attempt is followed by ten quiet seconds.

**Not checked:**

- **Whether the answers are good.** Three of the four criteria in the roadmap need an API key: answers to the golden questions, the Fact Checker on altered claims, and the comparison of nine agents with one.
- The Kazakh wording of the interface and the reports. No native speaker has read it.

## Phase 5: Search and citation checks

**Works:** search in Kazakh, Russian and English over all thirteen acts, in the edition for the chosen date. A question is compared with both official texts of every article, by meaning and by words. `python -m app.evaluation` measures the search and the citation checks on the imported legislation and says for each result where the test data comes from.

**Checked** on the real legislation, 23 December 2026:

- The right article is among the first five results for 93% of the everyday questions in Kazakh and English and 89% in Russian (55 questions), and for at least 99.5% of article titles (200 per language).
- Keywords help with numbers and rare words: 56–58% instead of 32–45%, and 37–39% instead of 18–20%. The full table is in the [architecture](architecture.md), section 8.
- All 288 true quotations are recognised. All 1,348 spoiled ones are caught: one changed digit, words in another order, a quote from the wrong article, an article that does not exist, a missing "not", and the wording of an earlier edition.
- A search takes 0.1–0.3 s on a laptop CPU.
- 20 rules broken on purpose. All are caught, five of them only since new tests were added.

**Missed target:** hybrid search was to be at least as good as vectors alone for every language. For everyday questions in Russian it finds 49 of 55 instead of 50. We keep it, because it finds far more for numbers and rare words, and we did not tune it further on the same questions.

**Not checked:**

- **Questions of real users.** The 55 questions were written by an AI assistant that had read the articles. No lawyer has reviewed them, and no native speaker has proofread the Kazakh ones.
- Whether a quote supports a statement. That needs a model, so code can only show that the quote is real and comes from the right edition.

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
