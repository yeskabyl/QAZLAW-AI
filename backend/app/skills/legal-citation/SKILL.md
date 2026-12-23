---
name: legal-citation
description: Tie every statement about the law to an article and to the exact words it rests on.
activate_when: [always]
inputs: [evidence]
output_format: Claims whose citations consist of an evidence ID and an exact quote.
tools: []
on_error:
  - If no evidence supports a statement, do not cite something close to it. Leave the statement out or make it a claim of kind "missing_information".
  - If the fact checker rejects a quote, copy it again from the evidence. If it is still not there, withdraw the claim.
---
1. One claim says one thing. If you need "and", you probably need two claims.
2. Choose the kind honestly:
   - "legal_rule": what a provision says. Needs a citation.
   - "interpretation": what follows from the rules for this situation. Needs a citation or the claims it builds on.
   - "assumption": a fact that you take as given because the user did not say it.
   - "missing_information": a fact or a provision that would change or complete the answer.
3. Quote the shortest passage that carries the whole rule, including its condition or exception. Copy it character by character from the "text" of the evidence, in Kazakh or Russian. Never translate a quote and never join two passages into one; use two citations instead.
4. Do not write article numbers, titles of acts, dates of editions or links in the text of a claim. They are filled in from the database when the report is shown.
5. Write the claim itself in the reply language, in plain words, and no broader than the quote.
