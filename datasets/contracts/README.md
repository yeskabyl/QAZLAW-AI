# Invented contracts

The contracts in this folder were written by an AI assistant for this project on 23 December 2026. **The people, companies, numbers and addresses do not exist.** The personal identification numbers contain a month that does not exist, and the bank accounts and phone numbers have impossible codes, so they cannot belong to anybody. No lawyer has checked the texts: they show how contracts are laid out, not how a good contract is written. Some contain mistakes on purpose.

They are used to measure how well the platform splits a contract into clauses and hides personal data (`python -m app.evaluation contracts`). For that, each text says what the right result is:

| Mark | Meaning |
|---|---|
| `[1.1] text` | a clause with this number starts here; lines without a mark belong to it |
| `[# 1] text` | a heading: it belongs to the clauses under it and is not a clause itself |
| `[part] text` | an annex with its own numbering starts here |
| `{{person:text}}` | personal data that must be hidden; the kinds are in `app/documents/masking.py` |

`print` says how the numbers look in the document, by depth. A program then makes Word and PDF files from the text in several layouts: with typed numbers, with numbers that Word adds itself, with page headers, and with two languages side by side.
