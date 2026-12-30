---
paths:
  - "web/**"
---

# Web page

- **The server decides.** The page never works out a status, a label or an article number itself. It shows what the API says.
- **Types** in `lib/schema.ts` are generated (`python -m scripts.api_types` in `backend/`). Do not edit them.
- **Every text** stands in `lib/words.ts` in three languages. Tests compare the keys and the places for values. Write for people who are not lawyers or programmers.
- **Text from a model, a contract or a law** is shown as text, never as HTML. Its links come from the API.
- **No inline styles and nothing from other sites:** the security policy blocks both.
- **The demo** (`NEXT_PUBLIC_DEMO=1`) reads recorded answers from `demo/`. It must never look as if it could answer: a new button that needs the server has to be hidden there.
- **Two voices:** words of a law or a contract are set in the serif (`verbatim`), everything that the platform says in the sans serif.
- **Marks:** a seal only for what was checked, a dashed ring for everything that was not. The meaning always stands beside the mark in words.
