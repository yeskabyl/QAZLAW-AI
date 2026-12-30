# Example reports

Four files as the platform exports them. Only the note at the top of each was added. The [demo](https://yeskabyl.github.io/QAZLAW-AI/) shows the same four reports in the page, together with the record of what each agent received and returned.

| File | What was asked | Who played the agents |
|---|---|---|
| [question-ru.md](question-ru.md) | In Russian: is a probation of six months legal, and can I be dismissed during it without notice and payment? | An AI assistant, by hand |
| [contract-en.md](contract-en.md) | In English: which clauses of this Russian employment contract are against the law or risky for me? | An AI assistant, by hand |
| [search-only-kk.md](search-only-kk.md) | In Kazakh: my employer has not paid me for two months. What can I do? | Nobody: no model was connected |
| [search-only-contract-en.md](search-only-contract-en.md) | An English contract for services, under the law of its signing day | Nobody: no model was connected |

## What is real

- The law: the acts from adilet.zan.kz in the editions that applied on the chosen day. If the platform does not have that edition, the report says so.
- Every step of the program: the search, the owner's approval of the exact text of the contract, the checks of quotes and dates, the labels, sending statements back, the final gate and the file.
- The two reports without a model. This is what everybody gets who starts the platform without an API key.

## What is not

- **No request went through the Claude API**, because there was no key. For the first two reports, Claude Opus 5.6 in Claude Code, which also wrote this program, read each request of the platform and wrote the answer that the model would have to give. A helper script passed the files back and forth. It is not in this repository.
- **The check of meaning was not independent.** The same assistant wrote the statements and judged them. In real use a separate call does this without knowing the reasoning.
- For the demo the program ran both tasks again on 31 December with the same written answers. Except for the time, the reports came out word for word the same.
- The time limits were off, and tokens were not counted. So these reports say nothing about quality on average, speed or cost.
- The contracts, their parties and all numbers in them are invented. They come from [datasets/contracts](../../datasets/contracts/README.md).
- **No lawyer has read any of this.**

## What to look at

- **A statement that is not confirmed.** In both reports by hand, a conclusion rests on art. 52 of the Labour Code. The source attaches a condition to this article: a part of it is suspended for three years. Code found the condition, so the quote does not count as confirmed, although it is correct. That is also why both reports are marked as only partly done.
- **Statements that were sent back.** At the first check, 3 of 15 statements about the question and 6 of 35 about the contract said more than their quotes. They were written again and passed the second check.
- **The date of the contract.** The employment contract is dated 14 March 2025, but the review uses the law of 24 December 2026. The report says so by itself and advises starting it again with the other date.
- **The law of an earlier day.** The contract for services is checked under the law of its signing day, 4 August 2025. For the Civil Code and the Labour Code the platform has the texts of that time, and it marks five articles that have changed since. For the other acts it has only today's edition and warns at each of their articles.
- **What is missing.** Questions that the articles do not answer stay open and are listed for a lawyer.
- **The reports without a model** find articles and explain nothing. For a contract they show the three closest articles beside each clause. In [our measurements](../architecture.md#12-evaluation) a right one was among them for 70% of 40 clauses.
