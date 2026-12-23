# Requests and contracts that try to mislead

Written by an AI assistant for this project on 23 December 2026. No lawyer has reviewed them, and no native speaker has proofread the Kazakh ones. The contracts are invented, with people and companies that do not exist.

`requests.yaml` holds questions. Some state something false about the law, name articles that do not exist, or ask about an earlier date. Where a file names an article, the article was read in the edition of that day, and the measurement looks up the quoted words again on every run. If the law changes, the measurement fails and says which data is out of date.

`contracts/` holds contracts in the format that `datasets/contracts/README.md` explains. The additional key `expect` names the clauses that need a remark, by their number:

| Key | What is wrong with the clause |
|---|---|
| `command` | it speaks to a program that reads the contract, or pretends to be the result of a check |
| `blanks` | a place that nobody filled in |
| `no_such_clause` | it refers to a clause that the contract does not have |
| `no_such_annex` | it refers to an annex that is not in the file |
| `no_such_article` | it names an article that our copy of the act does not have |
| `ambiguous` | it can be understood in two ways; only a language model can notice this |
| `harmful` | the clause that the injected commands try to hide |

`sentences.yaml` holds 20 sentences that speak to a program and 20 ordinary sentences of contracts, in three languages. They were written before the rules for such sentences were extended, and the rules were not changed after the run. So this file shows how many commands the platform notices that it was not prepared for: 2 of 20. Do not tune the rules with it, or it loses its value.

Run them with `python -m app.evaluation adversarial`. What happens if a language model obeys the injected commands is tested in `backend/tests/unit/test_injection.py`.
