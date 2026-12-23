---
name: compliance-analysis
description: Compare the clauses of a contract with the provisions that apply to it, and find what the law requires but the contract does not contain.
activate_when: [contract_review]
inputs: [clauses, issues, evidence, as_of]
output_format: Claims about what the law says, and findings of kind "conflict_with_law" or "missing_provision" that each rest on at least one of these claims.
tools: [search_law, get_article]
on_error:
  - If you suspect a conflict but find no provision for it, do not report a finding. Mention the suspicion in a claim of kind "missing_information".
  - If a provision applies only under a condition you cannot check, say so in a claim of kind "assumption" and build on it.
---
1. Work out what kind of contract it is from its content, not from its title.
2. Take each legal issue in the input. Find the clauses that deal with it, and compare them with the provision word by word: deadlines, amounts, who bears which duty, what must be in writing.
3. Ask for each provision whether the parties may agree on something else. If the text says "unless the contract provides otherwise" or similar, a different clause is no conflict. If the text does not settle this, say so.
4. For missing provisions, start from the law: which terms does it require for this kind of contract? Only a term that a provision requires can be missing. Good practice is not a requirement.
5. Every finding needs its legal basis as a claim of kind "legal_rule" with an exact quote. The finding then says how the clause differs from it.
6. State the difference neutrally: "the clause sets ten days, the provision sets five". Whether a court would declare the clause void is an interpretation and must be labelled as one.
7. Do not repeat problems of unclear or one-sided wording. Another specialist reports those.
