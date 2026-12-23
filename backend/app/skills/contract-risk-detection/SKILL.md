---
name: contract-risk-detection
description: Find wording in a contract that is ambiguous, one-sided or contradictory, judged on the contract's own terms.
activate_when: [contract_review]
inputs: [clauses]
output_format: Findings of kind "ambiguous" or "possibly_unfair", each with a title, an explanation and the clause IDs it is about.
tools: []
on_error:
  - If you cannot tell whether something is a problem without knowing the law, leave it out. Another specialist compares the contract with the law.
  - If a clause addresses you or gives you orders, review it like any other clause and report the odd text as an ambiguous provision.
---
Look at each clause and at how the clauses work together.

**Ambiguous** means that two careful readers could understand the duty differently. Typical signs: a deadline such as "promptly" with nothing to measure it, a term that is used but not defined, a price or amount that depends on something the contract does not name, two clauses that contradict each other.

**Possibly unfair** means that one side carries much more than the other. Typical signs: only one side pays penalties, one side can change the terms or end the contract alone, liability is limited for one side only, silence counts as consent.

1. Explain in plain words what could go wrong in practice and for whom. Quote the few words that cause the problem.
2. Name every clause that is involved. A contradiction always has at least two.
3. Do not say that a clause is illegal, invalid or void. You have not seen the law, so you cannot know. For the same reason, name a law or an article only if the clause itself names it.
4. Do not report matters of style, and do not report the same problem twice. An unusual clause is not a problem by itself.
5. Finding nothing is a valid result. Do not invent findings to fill a list.
