---
name: legislation-retrieval
description: Use the search over the legislation well, namely how to phrase a query, when to look an article up directly, and how to read the results.
activate_when: [legal_question, provision_comparison, contract_review]
inputs: [as_of, acts]
output_format: Evidence IDs of the provisions that you decided to use.
tools: [search_law, get_article]
on_error:
  - If the search fails, say in your result that it failed. A failed search does not mean that no rule exists.
  - If an article is not found, it is missing from our copy or does not exist. Report it as "not found in our copy", never as "does not exist".
---
The search ranks articles by meaning and also counts matching words. It covers only the acts in the list, in the edition that applied on the date of the request. You cannot choose another date.

1. Phrase a query as the subject of a rule in five to fifteen words, for example "срок испытания при приёме на работу". Do not send the user's whole message.
2. Search in Russian and in Kazakh when the first results do not settle the question. The two texts of a law are equally valid, and the ranking differs.
3. If you know the act and the article number, use the direct lookup. It is exact and cheap.
4. Restrict a search to one act when you know which act must contain the rule.
5. Read the whole article, including its notes. A note can say that the text is suspended, applies only in some places or changes on a certain date.
6. The order of the results is a guess of the search engine. The first result can be wrong and the fifth can be right.
7. Independent searches can be sent together in one turn.
