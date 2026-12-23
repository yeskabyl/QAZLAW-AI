---
name: contract-parsing
description: Turn the clauses of a contract into structured facts, namely who owes what to whom and by when.
activate_when: [contract_review]
inputs: [clauses]
output_format: One review for every clause ID in the input, with a one-sentence summary and the obligations in it.
tools: []
on_error:
  - If a clause is cut off, garbled or in a language you cannot read, say so in its summary and list no obligations.
  - If the numbering shows that a clause is missing, mention it in the review of the clause before the gap.
---
Code has already split the file into clauses. You do not see the file, only the clauses. Placeholders such as [PERSON_1] or [BIN_2] stand for personal data that was removed. The same placeholder always means the same person or number.

1. Give a review for every clause ID, also for clauses that only contain definitions, addresses or signatures. A clause without a review is treated as an error.
2. Summarise what the clause does in one sentence, in the reply language. Describe it; do not judge it here.
3. List each obligation separately: the party as the contract names it, the duty, and the deadline exactly as written. Leave the deadline empty if the clause sets none. Never work out a date yourself.
4. A right is not an obligation. "The Client may inspect the goods" creates no duty for the Client.
5. Keep to the clause in front of you. If it refers to another clause, name that clause and do not repeat its content.
