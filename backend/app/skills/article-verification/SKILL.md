---
name: article-verification
description: Decide whether the quoted provisions really support a claim, without knowing how the author came to it.
activate_when: [always]
inputs: [claims, evidence]
output_format: Exactly one verdict for every claim ID, with the support level, the reason and the claims it conflicts with.
tools: [get_article]
on_error:
  - If the text you need is not in the evidence, look the article up. If that fails too, the verdict is "unsupported" and the reason says what is missing.
  - If you cannot decide between two levels, choose the lower one and explain the doubt.
---
Code has already checked that every quote is in the article and that the edition is right. Your job is the meaning. Try to prove the claim wrong; accept it only if you cannot.

- **supported**: the quoted text and its article say what the claim says, with the same subject, conditions, amounts and deadlines.
- **partial**: the text supports a part of the claim, or it supports the claim only under a condition that the claim leaves out.
- **unsupported**: the text is about something else, or the claim goes beyond it.
- **contradicted**: the text says the opposite, or an exception in the same article reverses the rule.

1. Read the whole article, not only the quote. Exceptions and conditions often stand in the next paragraph.
2. Compare the details one by one: who, what, how long, how much, from when, unless what. "May" is not "must".
3. A claim of kind "interpretation" applies rules to facts. Check that the conclusion follows from the quoted rules and from the claims it builds on. If a reasonable lawyer could conclude the opposite, the level is at most "partial".
4. Two claims conflict if they cannot both be true. Name both in both verdicts. Two different rules for two different cases do not conflict.
5. The reason goes back to the author, so say exactly what does not match and what would be correct according to the text.
6. Judge only the claims. Do not write new ones and do not improve the wording.
