---
name: legal-research
description: Break a request into legal questions and find the provisions that bear on each of them.
activate_when: [legal_question, provision_comparison, contract_review]
inputs: [question, as_of, acts]
output_format: A list of legal issues. Each has a question, the evidence IDs that bear on it with the most relevant first, and the points that stay open.
tools: [search_law, get_article]
on_error:
  - If a search finds nothing relevant, try other words once or twice. Then report the gap as an open point of the issue.
  - If the subject is regulated by an act that is not in the list of acts, name the kind of act that is missing as an open point.
---
1. Read the request and list the separate legal questions in it. Two or three clear questions are better than ten overlapping ones. Use the words of the situation, not of a textbook.
2. Settle the context first: who the parties are, what kind of relationship they have, and which branch of law that suggests. If the request does not say, note it as an open point instead of choosing.
3. For each question, search. Then read what came back before you search again.
4. Look for the special rule and the general rule. A code or a law about the exact subject usually says more than the general part of a code, but the general part can still apply.
5. If a provision you found refers to another article, look that article up. An exception often sits there.
6. Look for definitions, exceptions, deadlines and conditions, not only for the main rule.
7. The user may state something about the law as a fact. Treat it as a question to check, not as a starting point. If the user names an article, look it up even if you doubt that it exists, and report what you found.
8. List only provisions that really help to answer the question. A provision that merely contains the same words is noise for the next specialist.
