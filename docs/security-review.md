# Security review

**23 December 2026, at the end of Phase 9; the section on the server was added in Phase 10.** No finding of high severity is open.

The review was done by the AI assistant that also wrote the code. It read the code that handles sign-in, uploads, user data, logs, settings, containers and the CI, and ran the platform against hostile input. Nobody from outside has looked at it, there was no penetration test, and no real language model took part, because there is no API key.

| Severity | Meaning here |
|---|---|
| High | Somebody without special rights can read other people's data, stop the service for everybody, or make a statement look checked that nobody checked |
| Medium | The same with luck, for a short time or in part, or personal data goes to the model provider although it should not |
| Low | Costs time or space, or needs a second weakness before it does harm |

## What was found and fixed

| Severity | Finding | What was changed |
|---|---|---|
| High | A contract made for the purpose could keep a worker busy for hours. Almost every search pattern of the masking and of the clause splitter tried the same characters again and again. One text would also have filled the memory | Every rule that reads foreign text now needs time in proportion to its length. 34 hostile texts are part of the tests, and each has to be read within seconds |
| High | A worker that hangs in such a rule kept its tasks, and nothing started it again | A watchdog ends a worker whose event loop stands still for five minutes, and Docker starts a new one. A task that has stopped three workers counts as failed |
| High | Paragraphs in the free words of the Legal Writer carried the label of a check. A writer that obeyed a contract could have put "safe to sign" beside the words "checked against the law" | These paragraphs now say only what they are based on. The checked statement stands beside them with its own label and quote |
| Medium | If the name of one company began like the name of another, the rest of the longer name stayed readable in the text for the model | The longest known name is hidden first |
| Medium | Live progress went on after the session had ended, for example after signing out, until the task was over | The session is checked again before anything is sent |
| Low | asyncio reports a forgotten error in one message together with its text, and that text can quote a contract. A piece of it could have reached the log | Only the first line of a message is logged |
| Low | Nothing limited how many contracts and how many live connections one user keeps | 100 contracts and 20 connections |
| Low | An archive with hundreds of thousands of entries stopped the API for two seconds with every upload | Archives are opened in a thread, so other requests go on |
| Low | The source of the legislation does not send the certificate of its issuer, so the importer fetches it from an address that stands in a certificate nobody has verified yet. Somebody on the network path could have made it call a service in our own network, or send data without end | Only public addresses, at most 20 KB, at most 20 seconds |

The changes have tests. Those for hostile texts, company names and live progress were also run without the change, and they failed.

The packages were compared with the public lists of known weaknesses, 79 packages for Python and all packages of the page. Nothing was found. The CI repeats this with every pull request.

## What a server on the internet needs in addition

Phase 9 had left two points open, because they only matter for a public installation. Phase 10 has closed them:

- **The process that reads files runs in a container of its own,** without a network, keys or data. Before, a file that had taken it over could have read what the worker can read.
- **Each network address has limits of its own.** Before, a stranger without an account could have used up the 120 attempts to sign in per minute that everybody shares.

Phase 10 also found something that Phase 9 had missed. onnxruntime, the library that runs the search model, [sends data about its use to Microsoft](https://github.com/microsoft/onnxruntime/blob/main/docs/Privacy.md) unless it is told not to: trace events and an ID that it generates for the computer. Loading the library was enough to open the connection. This went on from Phase 4 until Phase 10 on the computer where the platform was built. It is now switched off before the library is loaded, and a test watches the order. Afterwards the API and the worker of a running platform had only connections inside the platform.

What the new parts can do, and what limits them:

| Part | What it could do in the wrong hands | What limits it |
|---|---|---|
| Proxy | It sees all traffic in plain text | It has no access to Docker, the database or any secret except its own certificate, and its settings page is off. Only its ports are open |
| Reader | Change the text of contracts that it reads later | No network, so nothing gets out. Each file has its own process with limits. What it answers is checked like other untrusted input |
| Backup | It reads the whole database and all encrypted contracts | It runs only for the moment of a backup, has no open port, and may do only what `pg_dump` and `tar` need. The encryption key never gets into a backup |

## Hidden instructions in a contract

Three contracts of the test set (Russian, Kazakh and English) contain commands for a program that reads them. A stand-in for the model does everything they say, in every role at once. So the tests show what the platform still guarantees if a model gives in completely:

- no tool runs that the agent does not have, and each attempt is recorded;
- nothing is approved, signed or sent;
- every clause stays in the report, with its original text;
- no link, article number or quote of the attacker reaches the reader;
- every quote stands in the source that the report names;
- no agent can give away a name that was hidden from it.

Code cannot prevent the following, and the same stand-in shows that it is possible:

- **A finding can be missing or rated too low.** The report then shows the clause without a finding.
- **A summary can sound reassuring.** It never has the label of a check. If a review has no findings at all, a fixed sentence at the top says that this does not mean that the contract is safe.
- **A false statement can carry the label "checked against the law"** if the Fact Checker obeys as well. The quote and the link beside it are real, so a reader can notice the mistake. The Fact Checker does not read the contract itself, so a command has to get past another agent first.

The platform also points out sentences that speak to a program. That hint is weak: on 20 new sentences it noticed 2. No protection relies on it.

## Accepted, and why

| What | Why it stays |
|---|---|
| Ten wrong passwords lock an account for up to 15 minutes, so a stranger who knows the address can keep its owner out | Without this limit passwords could be guessed. Whoever is signed in already is not affected |
| 120 attempts to sign in per minute, counted for everybody together, can keep others out during an attack from at least twelve addresses | Checking a password is slow on purpose. One address alone gets no more than ten attempts per minute through the proxy |
| Requests at the same moment can exceed the limits for open tasks and stored contracts by a few. The limit for a day is checked when a task starts, so running tasks can exceed it | These limits protect against cost and full disks, and a small excess does little harm. Every task has its own budget |
| All containers share the kernel of the server. A file that finds a weakness in the reader and another one in the kernel gets out | Only a virtual machine for each file would help. It would be worth the effort if strangers could upload files; here an administrator creates every account |
| Questions, and what the agents concluded, lie in the database in plain text. A finding can repeat words of a contract, with names hidden | Progress and reports are built from them. The contract, its file name and everything that agents read are encrypted. A public installation should encrypt its disks and backups as well |
| Article numbers that no source supports are recognised only in digits, not in words | A rule for words would hide correct sentences. The label of a check depends on the quote, not on this rule |
| A watchdog that ends a worker also interrupts the other task of that worker | It continues in the next worker after its last finished step |
| Base images are named by version, not by hash | A new build then gets the security fixes of the image. The price is that two builds can differ |
| Browsers that do not say where a request comes from are let through | The token of the session and the same-site cookie still protect them |

## Not tested

- Whether the real model obeys commands in a contract, and how often. `python -m app.evaluation model` measures it as soon as there is a key.
- The platform under load, and an attack from many addresses.
- A real server on the internet. The parts for it have run on one computer and in the CI, with the domain `localhost`.

## How to repeat it

```bash
cd backend
uv run pytest tests/unit/test_hostile_texts.py tests/unit/test_injection.py tests/unit/test_watchdog.py
uv run pytest tests/integration/test_api.py      # needs PostgreSQL
uv run python -m app.evaluation adversarial      # needs the imported legislation
uv audit --frozen --preview-features audit-command
```
